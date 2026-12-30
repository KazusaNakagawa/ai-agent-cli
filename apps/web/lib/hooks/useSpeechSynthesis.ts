"use client"
import { useCallback, useEffect, useRef, useState } from "react"

type Synth = Pick<SpeechSynthesis, "speak" | "cancel" | "getVoices">

function getSynth(): Synth | null {
  if (typeof window === "undefined") return null
  const w = window as unknown as {
    speechSynthesis?: Synth
    SpeechSynthesisUtterance?: unknown
  }
  return w.speechSynthesis && w.SpeechSynthesisUtterance ? w.speechSynthesis : null
}

type Options = {
  lang?: string
  /** Called when the last queued sentence finishes on its own (not on cancel). */
  onIdle?: () => void
}

export type UseSpeechSynthesis = {
  supported: boolean
  speaking: boolean
  /** Queues one sentence; the browser plays queued utterances in order. */
  speak: (text: string) => void
  /** Stops now and drops everything queued. */
  cancel: () => void
}

export function useSpeechSynthesis({ lang = "ja-JP", onIdle }: Options = {}): UseSpeechSynthesis {
  const [supported, setSupported] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const pendingRef = useRef(0)
  // Bumped on cancel so the interrupted utterances' callbacks are ignored.
  const generationRef = useRef(0)
  const onIdleRef = useRef(onIdle)
  onIdleRef.current = onIdle

  useEffect(() => {
    setSupported(getSynth() !== null)
    const generation = generationRef
    return () => {
      generation.current++
      getSynth()?.cancel()
    }
  }, [])

  const speak = useCallback(
    (text: string) => {
      const synth = getSynth()
      if (!synth || !text.trim()) return
      const u = new SpeechSynthesisUtterance(text)
      u.lang = lang
      const voice = synth.getVoices().find((v) => v.lang.replace("_", "-").startsWith(lang.slice(0, 2)))
      if (voice) u.voice = voice
      const generation = generationRef.current
      const done = () => {
        if (generation !== generationRef.current) return
        pendingRef.current = Math.max(0, pendingRef.current - 1)
        if (pendingRef.current === 0) {
          setSpeaking(false)
          onIdleRef.current?.()
        }
      }
      u.onend = done
      u.onerror = done
      pendingRef.current++
      setSpeaking(true)
      synth.speak(u)
    },
    [lang],
  )

  const cancel = useCallback(() => {
    generationRef.current++
    pendingRef.current = 0
    setSpeaking(false)
    getSynth()?.cancel()
  }, [])

  return { supported, speaking, speak, cancel }
}
