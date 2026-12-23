import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { I18nProvider } from "@/components/I18nProvider"
import { useVoiceConversation } from "@/lib/hooks/useVoiceConversation"

type Result = { 0: { transcript: string }; isFinal: boolean; length: 1 }

class FakeRecognition {
  static instances: FakeRecognition[] = []
  lang = ""
  continuous = false
  interimResults = false
  onresult: ((e: { results: ArrayLike<Result> }) => void) | null = null
  onend: (() => void) | null = null
  onerror: ((e: { error: string }) => void) | null = null
  stopped = false
  private results: Result[] = []
  start() {
    FakeRecognition.instances.push(this)
  }
  stop() {
    this.stopped = true
  }
  // Replaces the trailing interim result, like Chrome's continuous mode.
  interim(text: string) {
    if (this.results.at(-1)?.isFinal === false) this.results.pop()
    this.results.push({ 0: { transcript: text }, isFinal: false, length: 1 })
    this.onresult?.({ results: [...this.results] })
  }
  final(text: string) {
    if (this.results.at(-1)?.isFinal === false) this.results.pop()
    this.results.push({ 0: { transcript: text }, isFinal: true, length: 1 })
    this.onresult?.({ results: [...this.results] })
  }
}

class FakeUtterance {
  lang = ""
  voice: unknown = null
  onend: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public text: string) {}
}

function makeSynth() {
  const queue: FakeUtterance[] = []
  const spoken: string[] = []
  return {
    queue,
    spoken,
    speak: vi.fn((u: FakeUtterance) => {
      queue.push(u)
      spoken.push(u.text)
    }),
    cancel: vi.fn(() => {
      for (const u of queue.splice(0)) u.onerror?.()
    }),
    getVoices: () => [],
    finishAll() {
      for (const u of queue.splice(0)) u.onend?.()
    },
  }
}

type Props = { answer: string; answering: boolean; sendBlocked?: boolean }

// Most tests send at once; the pause-merging tests pass a real delay.
function setup(initial: Props = { answer: "", answering: false }, sendDelayMs = 0) {
  const onUtterance = vi.fn()
  const onBargeIn = vi.fn()
  const hook = renderHook(
    (p: Props) => useVoiceConversation({ ...p, onUtterance, onBargeIn, sendDelayMs }),
    {
      initialProps: initial,
      // The error assertions read the Japanese wording.
      wrapper: ({ children }) => <I18nProvider initialLocale="ja">{children}</I18nProvider>,
    },
  )
  return { hook, onUtterance, onBargeIn }
}

const rec = () => FakeRecognition.instances.at(-1)!

describe("useVoiceConversation", () => {
  let synth: ReturnType<typeof makeSynth>
  beforeEach(() => {
    FakeRecognition.instances = []
    synth = makeSynth()
    vi.stubGlobal("SpeechRecognition", FakeRecognition)
    vi.stubGlobal("speechSynthesis", synth)
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance)
  })
  afterEach(() => vi.unstubAllGlobals())

  it("starts continuous recognition and sends a finished utterance", () => {
    const { hook, onUtterance } = setup()
    expect(hook.result.current.supported).toBe(true)
    expect(hook.result.current.phase).toBe("off")
    act(() => hook.result.current.start())
    expect(rec().continuous).toBe(true)
    expect(rec().interimResults).toBe(true)
    expect(hook.result.current.phase).toBe("listening")

    act(() => rec().interim("今日の"))
    expect(hook.result.current.interim).toBe("今日の")
    expect(onUtterance).not.toHaveBeenCalled()
    act(() => rec().final("今日の相場は？"))
    expect(onUtterance).toHaveBeenCalledWith("今日の相場は？")
    expect(hook.result.current.interim).toBe("")
  })

  it("speaks each sentence while the answer streams, then the rest at the end", () => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    hook.rerender({ answer: "", answering: true })
    expect(hook.result.current.phase).toBe("thinking")
    hook.rerender({ answer: "一文目。二文", answering: true })
    expect(synth.spoken).toEqual(["一文目。"])
    expect(hook.result.current.phase).toBe("speaking")
    hook.rerender({ answer: "一文目。二文目", answering: false })
    expect(synth.spoken).toEqual(["一文目。", "二文目"])
    act(() => synth.finishAll())
    expect(hook.result.current.phase).toBe("listening")
  })

  it("barges in: stops speech, cancels the job, drops the rest, then sends the new utterance", () => {
    const { hook, onUtterance, onBargeIn } = setup()
    act(() => hook.result.current.start())
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "長い答え。", answering: true })
    expect(synth.spoken).toEqual(["長い答え。"])

    act(() => rec().interim("ちょっと"))
    expect(synth.cancel).toHaveBeenCalled()
    expect(onBargeIn).toHaveBeenCalledTimes(1)
    // The answer had started, so the interrupted turn is kept, not merged.
    expect(onBargeIn).toHaveBeenCalledWith({ merged: false })
    act(() => rec().interim("ちょっと待って"))
    expect(onBargeIn).toHaveBeenCalledTimes(1)

    // A late delta of the cancelled answer must not be spoken.
    hook.rerender({ answer: "長い答え。続き。", answering: true })
    act(() => rec().final("ちょっと待って"))
    expect(onUtterance).not.toHaveBeenCalled()
    hook.rerender({ answer: "", answering: false })
    expect(synth.spoken).toEqual(["長い答え。"])
    expect(onUtterance).toHaveBeenCalledWith("ちょっと待って")
  })

  it("merges a barge-in before any answer text into the question it cancelled", () => {
    const { hook, onUtterance, onBargeIn } = setup()
    act(() => hook.result.current.start())
    act(() => rec().final("届いていたので"))
    expect(onUtterance).toHaveBeenLastCalledWith("届いていたので")
    hook.rerender({ answer: "", answering: true })

    act(() => rec().interim("問題ない"))
    expect(onBargeIn).toHaveBeenCalledWith({ merged: true })
    act(() => rec().final("問題ないと思います"))
    hook.rerender({ answer: "", answering: false })
    expect(onUtterance).toHaveBeenLastCalledWith("届いていたので 問題ないと思います")
  })

  it("does not merge into a typed question", () => {
    const { hook, onUtterance, onBargeIn } = setup()
    act(() => hook.result.current.start())
    // An answer to a question typed into the box (not sent by this hook).
    hook.rerender({ answer: "", answering: true })
    act(() => rec().final("やっぱり別の質問"))
    expect(onBargeIn).toHaveBeenCalledWith({ merged: false })
    hook.rerender({ answer: "", answering: false })
    expect(onUtterance).toHaveBeenLastCalledWith("やっぱり別の質問")
  })

  it("does not carry a merged question past the next turn", () => {
    const { hook, onUtterance } = setup()
    act(() => hook.result.current.start())
    act(() => rec().final("一つ目"))
    hook.rerender({ answer: "", answering: true })
    act(() => rec().final("二つ目"))
    hook.rerender({ answer: "", answering: false })
    expect(onUtterance).toHaveBeenLastCalledWith("一つ目 二つ目")
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: false })
    act(() => synth.finishAll())
    act(() => rec().final("三つ目"))
    expect(onUtterance).toHaveBeenLastCalledWith("三つ目")
  })

  describe("a pause inside one utterance", () => {
    beforeEach(() => vi.useFakeTimers())
    afterEach(() => vi.useRealTimers())

    it("waits for the pause to pass before sending", () => {
      const { hook, onUtterance } = setup(undefined, 1200)
      act(() => hook.result.current.start())
      act(() => rec().final("今日の相場は"))
      expect(onUtterance).not.toHaveBeenCalled()
      // The held text stays visible while waiting.
      expect(hook.result.current.interim).toBe("今日の相場は")
      act(() => vi.advanceTimersByTime(1199))
      expect(onUtterance).not.toHaveBeenCalled()
      act(() => vi.advanceTimersByTime(1))
      expect(onUtterance).toHaveBeenCalledWith("今日の相場は")
      expect(hook.result.current.interim).toBe("")
    })

    it("joins speech that resumes during the wait into one question", () => {
      const { hook, onUtterance } = setup(undefined, 1200)
      act(() => hook.result.current.start())
      act(() => rec().final("届いていたので"))
      act(() => vi.advanceTimersByTime(800))
      act(() => rec().interim("問題"))
      expect(hook.result.current.interim).toBe("届いていたので 問題")
      // Still talking: no send however long the interim lasts.
      act(() => vi.advanceTimersByTime(5000))
      expect(onUtterance).not.toHaveBeenCalled()
      act(() => rec().final("問題ないと思います"))
      act(() => vi.advanceTimersByTime(1200))
      expect(onUtterance).toHaveBeenCalledTimes(1)
      expect(onUtterance).toHaveBeenCalledWith("届いていたので 問題ないと思います")
    })

    it("still sends held text if recognition ends mid-interim", () => {
      const { hook, onUtterance } = setup(undefined, 1200)
      act(() => hook.result.current.start())
      act(() => rec().final("質問です"))
      act(() => rec().interim("え"))
      act(() => vi.advanceTimersByTime(5000))
      act(() => rec().onend?.())
      act(() => vi.advanceTimersByTime(1200))
      expect(onUtterance).toHaveBeenCalledWith("質問です")
    })

    it("drops held text on stop()", () => {
      const { hook, onUtterance } = setup(undefined, 1200)
      act(() => hook.result.current.start())
      act(() => rec().final("質問です"))
      act(() => hook.result.current.stop())
      act(() => vi.advanceTimersByTime(5000))
      expect(onUtterance).not.toHaveBeenCalled()
    })
  })

  it("barges in on speech alone (answer already done) without cancelling a job", () => {
    const { hook, onUtterance, onBargeIn } = setup()
    act(() => hook.result.current.start())
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: false })
    expect(hook.result.current.phase).toBe("speaking")
    act(() => rec().final("次の質問"))
    expect(synth.cancel).toHaveBeenCalled()
    expect(onBargeIn).not.toHaveBeenCalled()
    expect(onUtterance).toHaveBeenCalledWith("次の質問")
  })

  it("ignores a one-character blip while speaking", () => {
    const { hook, onUtterance, onBargeIn } = setup()
    act(() => hook.result.current.start())
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: true })
    act(() => rec().final("あ"))
    expect(synth.cancel).not.toHaveBeenCalled()
    expect(onBargeIn).not.toHaveBeenCalled()
    hook.rerender({ answer: "答え。", answering: false })
    expect(onUtterance).not.toHaveBeenCalled()
  })

  it("holds a finished utterance while sending is blocked, then sends it", () => {
    const { hook, onUtterance } = setup()
    act(() => hook.result.current.start())
    // The answer is done but the host is still saving it.
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: false, sendBlocked: true })
    act(() => rec().final("次の質問"))
    expect(onUtterance).not.toHaveBeenCalled()
    hook.rerender({ answer: "", answering: false, sendBlocked: false })
    expect(onUtterance).toHaveBeenCalledWith("次の質問")
  })

  it("does not send a blank final result", () => {
    const { hook, onUtterance } = setup()
    act(() => hook.result.current.start())
    act(() => rec().final("  "))
    expect(onUtterance).not.toHaveBeenCalled()
  })

  it("restarts recognition when the browser ends it, but not after stop()", () => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    const first = rec()
    act(() => first.onend?.())
    expect(FakeRecognition.instances).toHaveLength(2)

    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: true })
    act(() => hook.result.current.stop())
    expect(rec().stopped).toBe(true)
    expect(synth.cancel).toHaveBeenCalled()
    expect(hook.result.current.phase).toBe("off")
    act(() => rec().onend?.())
    expect(FakeRecognition.instances).toHaveLength(2)
  })

  it("does not speak answers while off", () => {
    const { hook } = setup()
    hook.rerender({ answer: "", answering: true })
    hook.rerender({ answer: "答え。", answering: false })
    expect(synth.spoken).toEqual([])
  })

  it("turns off with an error when the mic is not allowed", () => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    act(() => rec().onerror?.({ error: "not-allowed" }))
    act(() => rec().onend?.())
    expect(hook.result.current.phase).toBe("off")
    expect(hook.result.current.error).toMatch(/マイク/)
    expect(FakeRecognition.instances).toHaveLength(1)
  })

  it("keeps going after a no-speech timeout", () => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    act(() => rec().onerror?.({ error: "no-speech" }))
    act(() => rec().onend?.())
    expect(hook.result.current.phase).toBe("listening")
    expect(FakeRecognition.instances).toHaveLength(2)
  })

  it.each(["language-not-supported", "bad-grammar"])("turns off on %s instead of restarting", (code) => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    act(() => rec().onerror?.({ error: code }))
    act(() => rec().onend?.())
    expect(hook.result.current.phase).toBe("off")
    expect(hook.result.current.error).not.toBeNull()
    expect(FakeRecognition.instances).toHaveLength(1)
  })

  describe("sessions that end right after starting", () => {
    beforeEach(() => vi.useFakeTimers())
    afterEach(() => vi.useRealTimers())

    it("backs off, then gives up with an error instead of looping", () => {
      const { hook } = setup()
      act(() => hook.result.current.start())
      // 1st quick end: restart at once.
      act(() => rec().onend?.())
      expect(FakeRecognition.instances).toHaveLength(2)
      // 2nd: restart only after a delay.
      act(() => rec().onend?.())
      expect(FakeRecognition.instances).toHaveLength(2)
      act(() => vi.advanceTimersByTime(1000))
      expect(FakeRecognition.instances).toHaveLength(3)
      // 3rd in a row: stop for good.
      act(() => rec().onend?.())
      act(() => vi.advanceTimersByTime(10_000))
      expect(FakeRecognition.instances).toHaveLength(3)
      expect(hook.result.current.phase).toBe("off")
      expect(hook.result.current.error).toMatch(/音声認識/)
    })

    it("resets the count after a session that heard something or ran a while", () => {
      const { hook } = setup()
      act(() => hook.result.current.start())
      act(() => rec().onend?.())
      act(() => rec().onend?.())
      act(() => vi.advanceTimersByTime(1000))
      // This one hears speech before ending.
      act(() => rec().interim("もしもし"))
      act(() => rec().onend?.())
      expect(FakeRecognition.instances).toHaveLength(4)
      // This one runs for a while before ending.
      act(() => vi.advanceTimersByTime(5000))
      act(() => rec().onend?.())
      expect(FakeRecognition.instances).toHaveLength(5)
      expect(hook.result.current.phase).toBe("listening")
    })

    it("cancels a pending restart on stop()", () => {
      const { hook } = setup()
      act(() => hook.result.current.start())
      act(() => rec().onend?.())
      act(() => rec().onend?.())
      act(() => hook.result.current.stop())
      act(() => vi.advanceTimersByTime(10_000))
      expect(FakeRecognition.instances).toHaveLength(2)
    })
  })

  it("is unsupported without speech synthesis", () => {
    vi.stubGlobal("speechSynthesis", undefined)
    const { hook } = setup()
    expect(hook.result.current.supported).toBe(false)
    act(() => hook.result.current.start())
    expect(FakeRecognition.instances).toHaveLength(0)
  })

  it("stops recognition on unmount", () => {
    const { hook } = setup()
    act(() => hook.result.current.start())
    hook.unmount()
    expect(rec().stopped).toBe(true)
  })
})
