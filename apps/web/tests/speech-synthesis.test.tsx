import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { useSpeechSynthesis } from "@/lib/hooks/useSpeechSynthesis"

class FakeUtterance {
  lang = ""
  voice: unknown = null
  onend: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public text: string) {}
}

// Like Chrome: cancel() fires onerror ("interrupted") on every queued utterance.
function makeSynth() {
  const queue: FakeUtterance[] = []
  return {
    queue,
    speak: vi.fn((u: FakeUtterance) => queue.push(u)),
    cancel: vi.fn(() => {
      for (const u of queue.splice(0)) u.onerror?.()
    }),
    getVoices: () => [
      { lang: "en-US", name: "en" },
      { lang: "ja-JP", name: "ja" },
    ],
    finishNext() {
      queue.shift()?.onend?.()
    },
  }
}

describe("useSpeechSynthesis", () => {
  let synth: ReturnType<typeof makeSynth>
  beforeEach(() => {
    synth = makeSynth()
    vi.stubGlobal("speechSynthesis", synth)
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance)
  })
  afterEach(() => vi.unstubAllGlobals())

  it("speaks queued sentences with a Japanese voice and tracks speaking", () => {
    const onIdle = vi.fn()
    const { result } = renderHook(() => useSpeechSynthesis({ onIdle }))
    expect(result.current.supported).toBe(true)
    act(() => {
      result.current.speak("一。")
      result.current.speak("二。")
    })
    expect(result.current.speaking).toBe(true)
    expect(synth.queue.map((u) => [u.text, u.lang, (u.voice as { name: string }).name])).toEqual([
      ["一。", "ja-JP", "ja"],
      ["二。", "ja-JP", "ja"],
    ])
    act(() => synth.finishNext())
    expect(result.current.speaking).toBe(true)
    expect(onIdle).not.toHaveBeenCalled()
    act(() => synth.finishNext())
    expect(result.current.speaking).toBe(false)
    expect(onIdle).toHaveBeenCalledTimes(1)
  })

  it("cancel() stops at once and does not report the interrupted utterances as idle", () => {
    const onIdle = vi.fn()
    const { result } = renderHook(() => useSpeechSynthesis({ onIdle }))
    act(() => {
      result.current.speak("一。")
      result.current.speak("二。")
    })
    act(() => result.current.cancel())
    expect(synth.cancel).toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
    expect(onIdle).not.toHaveBeenCalled()
  })

  it("ignores empty text", () => {
    const { result } = renderHook(() => useSpeechSynthesis())
    act(() => result.current.speak("  "))
    expect(synth.speak).not.toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
  })

  it("reports unsupported and no-ops when speechSynthesis is missing", () => {
    vi.unstubAllGlobals()
    vi.stubGlobal("speechSynthesis", undefined)
    const { result } = renderHook(() => useSpeechSynthesis())
    expect(result.current.supported).toBe(false)
    act(() => result.current.speak("一。"))
    expect(result.current.speaking).toBe(false)
  })

  it("cancels speech on unmount", () => {
    const { result, unmount } = renderHook(() => useSpeechSynthesis())
    act(() => result.current.speak("一。"))
    unmount()
    expect(synth.cancel).toHaveBeenCalled()
  })
})
