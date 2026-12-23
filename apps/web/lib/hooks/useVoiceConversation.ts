"use client"
import { useCallback, useEffect, useRef, useState } from "react"

import { useT } from "@/components/I18nProvider"
import type { MessageKey } from "@/lib/i18n/messages/en"

import { useSpeechSynthesis } from "@/lib/hooks/useSpeechSynthesis"
import { SentenceSplitter } from "@/lib/voice/speakable"

// Loose typing for the SpeechRecognition globals — the TS DOM lib omits them.
type RecognitionResult = ArrayLike<{ transcript: string }> & { isFinal: boolean }
type Recognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((e: { results: ArrayLike<RecognitionResult> }) => void) | null
  onend: (() => void) | null
  onerror: ((e: { error: string }) => void) | null
  start(): void
  stop(): void
}
type RecognitionCtor = new () => Recognition

function getRecognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null
  const w = window as unknown as {
    SpeechRecognition?: RecognitionCtor
    webkitSpeechRecognition?: RecognitionCtor
  }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

// Errors after which restarting would only fail again.
const FATAL_ERRORS: Record<string, MessageKey> = {
  "not-allowed": "voice.error.notAllowed",
  "service-not-allowed": "voice.error.notAllowed",
  "audio-capture": "voice.error.noMic",
  network: "voice.error.network",
  "language-not-supported": "voice.error.language",
  "bad-grammar": "voice.error.start",
}

// A session that ends this soon without hearing anything counts as a quick
// end. Each one in a row waits longer before restarting, and this many in a
// row stop the mode instead of looping.
const QUICK_END_MS = 1000
const RESTART_BACKOFF_MS = 1000
const MAX_QUICK_ENDS = 3
const STUCK_MESSAGE: MessageKey = "voice.error.stuck"

// How long a finished utterance waits for more speech before it is sent, so a
// breath in the middle of a sentence does not send half of it.
const DEFAULT_SEND_DELAY_MS = 1200

// Shorter speech while the assistant talks is treated as noise, not barge-in.
const MIN_BARGE_IN_CHARS = 2

export type VoicePhase = "off" | "listening" | "thinking" | "speaking"

type Options = {
  /** The assistant's answer so far for the current turn. */
  answer: string
  /** True while an answer is being generated. */
  answering: boolean
  /**
   * Hold finished utterances without treating the assistant as busy, e.g.
   * while the host still saves the answer that just finished.
   */
  sendBlocked?: boolean
  /** A finished spoken utterance to send as the next question. */
  onUtterance: (text: string) => void
  /**
   * The user spoke while an answer was being generated: cancel that job.
   * `merged` means no answer text had arrived and the cancelled question will
   * be re-sent joined with what the user is saying now, so the cancelled turn
   * need not be kept.
   */
  onBargeIn: (info: { merged: boolean }) => void
  lang?: string
  /** Wait after a finished utterance before sending it. */
  sendDelayMs?: number
}

export type UseVoiceConversation = {
  supported: boolean
  phase: VoicePhase
  /** What is being heard right now, before the utterance is final. */
  interim: string
  error: string | null
  start: () => void
  stop: () => void
}

/**
 * Hands-free turn-taking: listen → send → read the streamed answer aloud
 * sentence by sentence → listen again. Speaking while the answer is being
 * read or generated stops the speech and cancels the generation (barge-in).
 */
export function useVoiceConversation({
  answer,
  answering,
  sendBlocked = false,
  onUtterance,
  onBargeIn,
  lang = "ja-JP",
  sendDelayMs = DEFAULT_SEND_DELAY_MS,
}: Options): UseVoiceConversation {
  const tts = useSpeechSynthesis({ lang })
  const [hasRecognition, setHasRecognition] = useState(false)
  const [active, setActive] = useState(false)
  const [interim, setInterim] = useState("")
  const t = useT()
  // The message key is stored and translated on read, so switching language
  // never re-creates the recognition callbacks.
  const [error, setError] = useState<MessageKey | null>(null)
  const [pending, setPending] = useState<string | null>(null)

  const activeRef = useRef(false)
  const recRef = useRef<Recognition | null>(null)
  const quickEndsRef = useRef(0)
  const restartTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const answeringRef = useRef(answering)
  answeringRef.current = answering
  const answerRef = useRef(answer)
  answerRef.current = answer
  // Finished speech waiting out the pause before it is sent.
  const heldRef = useRef("")
  const sendTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  // The question this hook sent for the answer now in flight, and a cancelled
  // one to re-send joined with the next utterance.
  const lastSentRef = useRef<string | null>(null)
  const carryRef = useRef<string | null>(null)
  const speakingRef = useRef(tts.speaking)
  speakingRef.current = tts.speaking
  const callbacksRef = useRef({ onUtterance, onBargeIn, speak: tts.speak, cancelSpeech: tts.cancel })
  callbacksRef.current = { onUtterance, onBargeIn, speak: tts.speak, cancelSpeech: tts.cancel }

  // Per-utterance: whether it already triggered a barge-in.
  const bargedRef = useRef(false)
  // Per-turn: the rest of an interrupted answer is never spoken.
  const mutedRef = useRef(false)
  const splitterRef = useRef(new SentenceSplitter())
  const consumedRef = useRef(0)
  const wasAnsweringRef = useRef(false)

  useEffect(() => {
    setHasRecognition(getRecognitionCtor() !== null)
  }, [])
  const supported = hasRecognition && tts.supported

  const clearSendTimer = useCallback(() => {
    if (sendTimerRef.current !== null) {
      clearTimeout(sendTimerRef.current)
      sendTimerRef.current = null
    }
  }, [])

  // Moves the held speech to `pending` now, or once the pause has passed.
  const releaseHeld = useCallback(
    (delay: number) => {
      clearSendTimer()
      const send = () => {
        sendTimerRef.current = null
        const text = heldRef.current
        heldRef.current = ""
        if (!text) return
        setInterim("")
        setPending((prev) => (prev ? `${prev} ${text}` : text))
      }
      if (delay <= 0) send()
      else sendTimerRef.current = setTimeout(send, delay)
    },
    [clearSendTimer],
  )

  const detach = useCallback(() => {
    clearSendTimer()
    if (restartTimerRef.current !== null) {
      clearTimeout(restartTimerRef.current)
      restartTimerRef.current = null
    }
    const rec = recRef.current
    recRef.current = null
    rec?.stop()
  }, [clearSendTimer])

  const stop = useCallback(() => {
    activeRef.current = false
    setActive(false)
    setInterim("")
    setPending(null)
    heldRef.current = ""
    carryRef.current = null
    detach()
    callbacksRef.current.cancelSpeech()
  }, [detach])

  const listen = useCallback(() => {
    const Ctor = getRecognitionCtor()
    if (!Ctor) return
    const rec = new Ctor()
    rec.lang = lang
    rec.continuous = true
    rec.interimResults = true
    // Results before this index were already sent; a session keeps them all.
    let finalized = 0
    const startedAt = Date.now()
    let heardAnything = false
    rec.onresult = (e) => {
      if (recRef.current !== rec) return
      heardAnything = true
      let finalText = ""
      let interimText = ""
      for (let i = finalized; i < e.results.length; i++) {
        const r = e.results[i]
        if (r.isFinal) {
          finalText += r[0].transcript
          finalized = i + 1
        } else {
          interimText += r[0].transcript
        }
      }
      const heard = (finalText + interimText).trim()
      const assistantBusy = speakingRef.current || answeringRef.current
      if (assistantBusy && !bargedRef.current && heard.length >= MIN_BARGE_IN_CHARS) {
        bargedRef.current = true
        mutedRef.current = true
        callbacksRef.current.cancelSpeech()
        if (answeringRef.current) {
          const merged = answerRef.current === "" && lastSentRef.current !== null
          if (merged) carryRef.current = lastSentRef.current
          callbacksRef.current.onBargeIn({ merged })
        }
      }
      const utterance = finalText.trim()
      if (finalText) {
        const accepted = !assistantBusy || bargedRef.current
        bargedRef.current = false
        if (utterance && accepted) {
          heldRef.current = heldRef.current ? `${heldRef.current} ${utterance}` : utterance
        }
      }
      const shown = [heldRef.current, interimText.trim()].filter(Boolean).join(" ")
      setInterim(shown)
      if (!heldRef.current) return
      // Still talking: wait for that speech to finish before sending anything.
      if (interimText.trim()) clearSendTimer()
      else releaseHeld(sendDelayMs)
    }
    rec.onerror = (e) => {
      if (recRef.current !== rec) return
      const message = FATAL_ERRORS[e.error]
      if (!message) return
      setError(message)
      stop()
    }
    rec.onend = () => {
      if (recRef.current !== rec) return
      recRef.current = null
      if (!activeRef.current) return
      // Speech cut off mid-interim never finalizes: send what was held.
      if (heldRef.current && sendTimerRef.current === null) releaseHeld(sendDelayMs)
      // Chrome ends a continuous session after a stretch of silence; restart
      // it. One that ends at once, again and again, would otherwise spin.
      const quick = !heardAnything && Date.now() - startedAt < QUICK_END_MS
      quickEndsRef.current = quick ? quickEndsRef.current + 1 : 0
      if (quickEndsRef.current >= MAX_QUICK_ENDS) {
        setError(STUCK_MESSAGE)
        stop()
        return
      }
      const delay = Math.max(0, quickEndsRef.current - 1) * RESTART_BACKOFF_MS
      if (delay === 0) {
        listen()
        return
      }
      restartTimerRef.current = setTimeout(() => {
        restartTimerRef.current = null
        if (activeRef.current) listen()
      }, delay)
    }
    recRef.current = rec
    rec.start()
  }, [clearSendTimer, lang, releaseHeld, sendDelayMs, stop])

  const start = useCallback(() => {
    if (!supported || activeRef.current) return
    setError(null)
    quickEndsRef.current = 0
    activeRef.current = true
    setActive(true)
    listen()
  }, [listen, supported])

  useEffect(
    () => () => {
      activeRef.current = false
      detach()
    },
    [detach],
  )

  // Send the utterance once no answer is in flight (a barge-in cancel lands
  // on the next render).
  useEffect(() => {
    if (pending === null || answering || sendBlocked) return
    setPending(null)
    const text = carryRef.current ? `${carryRef.current} ${pending}` : pending
    carryRef.current = null
    lastSentRef.current = text
    callbacksRef.current.onUtterance(text)
  }, [pending, answering, sendBlocked])

  // Read the answer aloud as it streams.
  useEffect(() => {
    const splitter = splitterRef.current
    const startedNow = answering && !wasAnsweringRef.current
    const endedNow = !answering && wasAnsweringRef.current
    wasAnsweringRef.current = answering
    if (startedNow || answer.length < consumedRef.current) {
      splitter.flush()
      consumedRef.current = 0
      if (startedNow) mutedRef.current = false
    }
    const delta = answer.slice(consumedRef.current)
    consumedRef.current = answer.length
    const speak = active && !mutedRef.current
    const sentences = splitter.push(delta)
    if (endedNow) {
      sentences.push(...splitter.flush())
      consumedRef.current = 0
      lastSentRef.current = null
    }
    if (speak) for (const s of sentences) callbacksRef.current.speak(s)
  }, [active, answer, answering])

  let phase: VoicePhase = "off"
  if (active) phase = tts.speaking ? "speaking" : answering ? "thinking" : "listening"

  return { supported, phase, interim, error: error ? t(error) : null, start, stop }
}
