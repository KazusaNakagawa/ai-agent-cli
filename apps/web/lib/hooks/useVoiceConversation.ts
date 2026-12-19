"use client"
import { useCallback, useEffect, useRef, useState } from "react"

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
const FATAL_ERRORS: Record<string, string> = {
  "not-allowed": "マイクの使用が許可されていません。ブラウザの設定で許可してください。",
  "service-not-allowed": "マイクの使用が許可されていません。ブラウザの設定で許可してください。",
  "audio-capture": "マイクが見つかりません。",
  network: "音声認識サービスに接続できません。",
  "language-not-supported": "このブラウザは日本語の音声認識に対応していません。",
  "bad-grammar": "音声認識を開始できません。",
}

// A session that ends this soon without hearing anything counts as a quick
// end. Each one in a row waits longer before restarting, and this many in a
// row stop the mode instead of looping.
const QUICK_END_MS = 1000
const RESTART_BACKOFF_MS = 1000
const MAX_QUICK_ENDS = 3
const STUCK_MESSAGE = "音声認識がすぐに終了してしまうため、会話モードを停止しました。"

// Shorter speech while the assistant talks is treated as noise, not barge-in.
const MIN_BARGE_IN_CHARS = 2

export type VoicePhase = "off" | "listening" | "thinking" | "speaking"

type Options = {
  /** The assistant's answer so far for the current turn. */
  answer: string
  /** True while an answer is being generated. */
  answering: boolean
  /** A finished spoken utterance to send as the next question. */
  onUtterance: (text: string) => void
  /** The user spoke while an answer was being generated: cancel that job. */
  onBargeIn: () => void
  lang?: string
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
  onUtterance,
  onBargeIn,
  lang = "ja-JP",
}: Options): UseVoiceConversation {
  const tts = useSpeechSynthesis({ lang })
  const [hasRecognition, setHasRecognition] = useState(false)
  const [active, setActive] = useState(false)
  const [interim, setInterim] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<string | null>(null)

  const activeRef = useRef(false)
  const recRef = useRef<Recognition | null>(null)
  const quickEndsRef = useRef(0)
  const restartTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const answeringRef = useRef(answering)
  answeringRef.current = answering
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

  const detach = useCallback(() => {
    if (restartTimerRef.current !== null) {
      clearTimeout(restartTimerRef.current)
      restartTimerRef.current = null
    }
    const rec = recRef.current
    recRef.current = null
    rec?.stop()
  }, [])

  const stop = useCallback(() => {
    activeRef.current = false
    setActive(false)
    setInterim("")
    setPending(null)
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
        if (answeringRef.current) callbacksRef.current.onBargeIn()
      }
      setInterim(interimText)
      const utterance = finalText.trim()
      if (finalText) {
        const accepted = !assistantBusy || bargedRef.current
        bargedRef.current = false
        if (utterance && accepted) {
          setPending((prev) => (prev ? `${prev} ${utterance}` : utterance))
        }
      }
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
  }, [lang, stop])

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
    if (pending === null || answering) return
    setPending(null)
    callbacksRef.current.onUtterance(pending)
  }, [pending, answering])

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
    }
    if (speak) for (const s of sentences) callbacksRef.current.speak(s)
  }, [active, answer, answering])

  let phase: VoicePhase = "off"
  if (active) phase = tts.speaking ? "speaking" : answering ? "thinking" : "listening"

  return { supported, phase, interim, error, start, stop }
}
