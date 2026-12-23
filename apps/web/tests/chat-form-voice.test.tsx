import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { I18nProvider } from "@/components/I18nProvider"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ChatForm } from "@/components/screens/ChatForm"
import { ChatJobStateProvider } from "@/lib/chatJobStore"
import { ChatStateProvider } from "@/lib/chatStore"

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
  say(text: string, isFinal: boolean) {
    if (this.results.at(-1)?.isFinal === false) this.results.pop()
    this.results.push({ 0: { transcript: text }, isFinal, length: 1 })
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

function renderChatForm() {
  return render(
    <I18nProvider initialLocale="ja">
    <ChatStateProvider>
      <ChatJobStateProvider>
        <ChatForm />
      </ChatJobStateProvider>
    </ChatStateProvider>
    </I18nProvider>,
  )
}

// Spoken questions wait out a pause (1.2s) before they are sent.
const AFTER_PAUSE = { timeout: 4000 }

// A stream that sends one chunk (or none) and stays open until the request aborts.
function openStream(chunk: string | null) {
  const encoder = new TextEncoder()
  return (init?: RequestInit) =>
    new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          if (chunk !== null) controller.enqueue(encoder.encode(`data: ${chunk}\n\n`))
          init?.signal?.addEventListener("abort", () => {
            try {
              controller.close()
            } catch {
              // already closed
            }
          })
        },
      }),
      { status: 200 },
    )
}

describe("ChatForm conversation mode", () => {
  const fetchMock = vi.fn()
  // Per test: Notion credentials present, and whether the answer stream ends.
  let notionReady = false
  let streamEnds = false
  // No answer text at all yet (the model is still thinking).
  let streamSilent = false
  const spoken: string[] = []
  const synth = {
    speak: vi.fn((u: FakeUtterance) => spoken.push(u.text)),
    cancel: vi.fn(),
    getVoices: () => [],
  }

  beforeEach(() => {
    FakeRecognition.instances = []
    notionReady = false
    streamEnds = false
    streamSilent = false
    spoken.length = 0
    synth.cancel.mockClear()
    window.sessionStorage.clear()
    fetchMock.mockReset()
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === "/api/credentials") {
        const creds = notionReady ? { NOTION_API_KEY: true, NOTION_DATABASE_ID: true } : {}
        return new Response(JSON.stringify(creds), { status: 200 })
      }
      if (url === "/api/chat/notion-import") {
        return new Response(JSON.stringify({ url: "https://www.notion.so/x", summary: "ok" }), { status: 200 })
      }
      if (url === "/api/chat") {
        return new Response(JSON.stringify({ job_id: "job-1", status: "pending" }), { status: 202 })
      }
      if (url === "/api/chat/job-1/stream") {
        if (streamSilent) return openStream(null)(init)
        if (!streamEnds) return openStream("最初の文。続き")(init)
        return new Response(`data: 答えです。\n\nevent: done\ndata: {}\n\n`, { status: 200 })
      }
      if (url === "/api/chat/job-1" && init?.method === "DELETE") {
        return new Response(null, { status: 204 })
      }
      throw new Error(`Unmocked fetch: ${url}`)
    })
    vi.stubGlobal("fetch", fetchMock)
    vi.stubGlobal("SpeechRecognition", FakeRecognition)
    vi.stubGlobal("speechSynthesis", synth)
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance)
  })
  afterEach(() => vi.unstubAllGlobals())

  it("hides the toggle without speech synthesis", () => {
    vi.stubGlobal("speechSynthesis", undefined)
    renderChatForm()
    expect(screen.queryByTestId("voice-mode-button")).toBeNull()
  })

  it("sends a spoken question, reads the answer aloud, and barges in on new speech", async () => {
    renderChatForm()
    const input = screen.getByTestId("chat-input") as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: "下書き" } })
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    expect(screen.getByTestId("voice-mode-button")).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByTestId("voice-status")).toHaveTextContent("聞き取り中")

    const rec = FakeRecognition.instances.at(-1)!
    act(() => rec.say("今日の相場は", true))

    await waitFor(() => expect(spoken).toEqual(["最初の文。"]), AFTER_PAUSE)
    const post = fetchMock.mock.calls.find(([u]) => u === "/api/chat") as [string, RequestInit]
    expect(JSON.parse(post[1].body as string)).toMatchObject({ question: "今日の相場は", voice: true })
    // The typed draft is left alone.
    expect(input.value).toBe("下書き")

    act(() => rec.say("ちょっと待って", false))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/chat/job-1", expect.objectContaining({ method: "DELETE" })),
    )
    expect(synth.cancel).toHaveBeenCalled()
    await waitFor(() => expect(screen.getByTestId("chat-cancelled")).toBeInTheDocument())
    // A barge-in does not put the interrupted question back in the box.
    expect(input.value).toBe("下書き")
  })

  it("re-sends a question cut off by a pause joined with the rest, without a cancelled turn", async () => {
    streamSilent = true
    renderChatForm()
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    const rec = FakeRecognition.instances.at(-1)!
    const posts = () =>
      fetchMock.mock.calls
        .filter(([u]) => u === "/api/chat")
        .map(([, init]) => JSON.parse((init as RequestInit).body as string).question)

    act(() => rec.say("届いていたので", true))
    await waitFor(() => expect(posts()).toEqual(["届いていたので"]), AFTER_PAUSE)
    await waitFor(() => expect(screen.getByTestId("cancel-button")).toBeInTheDocument())

    act(() => rec.say("問題ない", false))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/chat/job-1", expect.objectContaining({ method: "DELETE" })),
    )
    act(() => rec.say("問題ないと思います", true))
    await waitFor(() => expect(posts()).toEqual(["届いていたので", "届いていたので 問題ないと思います"]), AFTER_PAUSE)
    expect(screen.queryByTestId("chat-cancelled")).toBeNull()
    expect(screen.getAllByTestId("chat-msg-user").map((el) => el.textContent)).toEqual([
      "届いていたので 問題ないと思います",
    ])
  })

  it("does not auto-save spoken turns to Notion, but keeps the manual button", async () => {
    notionReady = true
    streamEnds = true
    renderChatForm()
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/credentials", expect.anything()))
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    act(() => FakeRecognition.instances.at(-1)!.say("質問です", true))

    await waitFor(() => expect(screen.getByTestId("chat-msg-assistant")).toHaveTextContent("答えです。"), AFTER_PAUSE)
    await waitFor(() => expect(screen.getByTestId("notion-save-button")).not.toBeDisabled())
    expect(fetchMock.mock.calls.some(([u]) => u === "/api/chat/notion-import")).toBe(false)

    fireEvent.click(screen.getByTestId("notion-save-button"))
    await waitFor(() => expect(screen.getByTestId("notion-save-link")).toBeInTheDocument())
  })

  it("does not mark a typed question as voice", async () => {
    streamEnds = true
    renderChatForm()
    fireEvent.change(screen.getByTestId("chat-input"), { target: { value: "typed" } })
    fireEvent.click(screen.getByTestId("send-button"))
    await waitFor(() => expect(screen.getByTestId("chat-msg-assistant")).toHaveTextContent("答えです。"))
    const post = fetchMock.mock.calls.find(([u]) => u === "/api/chat") as [string, RequestInit]
    expect(JSON.parse(post[1].body as string)).not.toHaveProperty("voice")
  })

  it("turns the dictation mic off when conversation mode starts, and vice versa", () => {
    renderChatForm()
    fireEvent.click(screen.getByTestId("mic-button"))
    const dictation = FakeRecognition.instances.at(-1)!
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    expect(dictation.stopped).toBe(true)
    expect(screen.getByTestId("mic-button")).toHaveAttribute("aria-pressed", "false")

    const conversation = FakeRecognition.instances.at(-1)!
    fireEvent.click(screen.getByTestId("mic-button"))
    expect(conversation.stopped).toBe(true)
    expect(screen.getByTestId("voice-mode-button")).toHaveAttribute("aria-pressed", "false")
    expect(screen.queryByTestId("voice-status")).toBeNull()
  })
})
