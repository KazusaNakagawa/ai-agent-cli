import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { I18nProvider } from "@/components/I18nProvider"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { JournalChatBridge } from "@/components/journal/JournalChatBridge"
import { JournalSidebarList } from "@/components/journal/JournalSidebarList"
import { JournalScreen } from "@/components/screens/JournalScreen"
import { JournalChatJobStateProvider } from "@/lib/journalChatJobStore"
import { JournalChatStateProvider } from "@/lib/journalChatStore"
import { JournalNavProvider } from "@/lib/journalNavStore"

vi.mock("next/navigation", () => ({ usePathname: () => "/journal" }))

const EARLIER_ENTRY = { id: "2026-11-01_080000", date: "2026-11-01", size: 40, item: "Earlier note", notion_url: "" }
// Spoken questions wait out a pause (1.2s) before they are sent.
const AFTER_PAUSE = { timeout: 4000 }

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

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
}

function renderJournal() {
  return render(
    <I18nProvider initialLocale="ja">
    <JournalChatStateProvider>
      <JournalChatJobStateProvider>
        <JournalNavProvider>
          <JournalChatBridge />
          <JournalSidebarList />
          <JournalScreen />
        </JournalNavProvider>
      </JournalChatJobStateProvider>
    </JournalChatStateProvider>
    </I18nProvider>,
  )
}

describe("JournalScreen conversation mode", () => {
  const fetchMock = vi.fn()
  const spoken: string[] = []
  const synth = { speak: vi.fn((u: FakeUtterance) => spoken.push(u.text)), cancel: vi.fn(), getVoices: () => [] }
  let entries = [EARLIER_ENTRY]
  // How the answer stream behaves, and a gate holding the entry auto-save.
  let streamEnds = true
  let releaseSave: (() => void) | null = null
  let holdSave = false
  let jobCount = 0

  const chatPosts = () =>
    fetchMock.mock.calls
      .filter(([u]) => String(u) === "/api/journal/chat")
      .map(([, init]) => JSON.parse((init as RequestInit).body as string))

  beforeEach(() => {
    FakeRecognition.instances = []
    spoken.length = 0
    synth.cancel.mockClear()
    entries = [EARLIER_ENTRY]
    streamEnds = true
    holdSave = false
    releaseSave = null
    jobCount = 0
    window.sessionStorage.clear()
    fetchMock.mockReset()
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? "GET"
      if (url === "/api/journal" && method === "GET") return json({ entries })
      if (url === "/api/journal/chat") return json({ job_id: `job-${++jobCount}`, status: "pending" }, 202)
      const stream = url.match(/^\/api\/chat\/(job-\d+)\/stream$/)
      if (stream) {
        if (streamEnds) return new Response("data: 答えです。\n\n", { status: 200 })
        const encoder = new TextEncoder()
        return new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(encoder.encode("data: 長い答え。\n\n"))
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
      if (/^\/api\/chat\/job-\d+$/.test(url) && method === "DELETE") return new Response(null, { status: 204 })
      if (url === "/api/journal" && method === "POST") {
        if (holdSave) await new Promise<void>((resolve) => (releaseSave = resolve))
        return json({ id: "2026-12-20_080000" })
      }
      if (url.startsWith("/api/journal/")) return json({ id: "2026-12-20_080000", content: "" })
      return json({}, 404)
    })
    vi.stubGlobal("fetch", fetchMock)
    vi.stubGlobal("SpeechRecognition", FakeRecognition)
    vi.stubGlobal("speechSynthesis", synth)
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance)
  })
  afterEach(() => vi.unstubAllGlobals())

  async function openComposer() {
    renderJournal()
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/journal", expect.objectContaining({ cache: "no-store" })))
    fireEvent.click(screen.getByRole("button", { name: /new/i }))
  }

  it("hides the toggle without speech synthesis", async () => {
    vi.stubGlobal("speechSynthesis", undefined)
    await openComposer()
    expect(screen.queryByTestId("voice-mode-button")).toBeNull()
  })

  it("hides the toggle while the journal is empty, since a brainstorm cannot run", async () => {
    entries = []
    await openComposer()
    await waitFor(() => expect(screen.getByTestId("journal-empty-hint")).toBeInTheDocument())
    expect(screen.queryByTestId("voice-mode-button")).toBeNull()
  })

  it("sends a spoken question, reads the answer aloud, and saves the turn to the journal", async () => {
    await openComposer()
    const input = screen.getByPlaceholderText(/what should i focus on/i) as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: "下書き" } })
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    expect(screen.getByTestId("voice-status")).toHaveTextContent("聞き取り中")

    act(() => FakeRecognition.instances.at(-1)!.say("今週の振り返り", true))

    await waitFor(() => expect(chatPosts()).toEqual([{ question: "今週の振り返り", voice: true }]), AFTER_PAUSE)
    await waitFor(() => expect(spoken).toEqual(["答えです。"]))
    // Spoken turns are saved like typed ones (#719 decision).
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/journal", expect.objectContaining({ method: "POST" })),
    )
    expect(input.value).toBe("下書き")
  })

  it("does not send the next utterance until the finished turn is saved", async () => {
    holdSave = true
    await openComposer()
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    const rec = FakeRecognition.instances.at(-1)!
    act(() => rec.say("一つ目", true))
    await waitFor(() => expect(releaseSave).not.toBeNull(), AFTER_PAUSE)

    act(() => rec.say("二つ目の質問", true))
    await new Promise((r) => setTimeout(r, 1500))
    expect(chatPosts()).toHaveLength(1)

    await act(async () => releaseSave!())
    await waitFor(() => expect(chatPosts().map((b) => b.question)).toEqual(["一つ目", "二つ目の質問"]), AFTER_PAUSE)
  })

  it("barges in: cancels the job without restoring the question into the box", async () => {
    streamEnds = false
    await openComposer()
    const input = screen.getByPlaceholderText(/what should i focus on/i) as HTMLTextAreaElement
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    const rec = FakeRecognition.instances.at(-1)!
    act(() => rec.say("長い質問", true))
    await waitFor(() => expect(spoken).toEqual(["長い答え。"]), AFTER_PAUSE)

    act(() => rec.say("ちょっと待って", false))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/chat/job-1", expect.objectContaining({ method: "DELETE" })),
    )
    expect(synth.cancel).toHaveBeenCalled()
    expect(input.value).toBe("")
    // A cancelled brainstorm is never written to the journal.
    expect(fetchMock).not.toHaveBeenCalledWith("/api/journal", expect.objectContaining({ method: "POST" }))
  })

  it("stops listening when the panel closes, so speech is not sent from a hidden composer", async () => {
    await openComposer()
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    const rec = FakeRecognition.instances.at(-1)!
    fireEvent.click(screen.getByRole("button", { name: "Close panel" }))
    expect(rec.stopped).toBe(true)
    act(() => rec.say("聞こえてる？", true))
    await new Promise((r) => setTimeout(r, 1500))
    expect(chatPosts()).toEqual([])
  })

  it("turns the dictation mic off when conversation mode starts, and vice versa", async () => {
    await openComposer()
    fireEvent.click(screen.getByTestId("mic-button"))
    const dictation = FakeRecognition.instances.at(-1)!
    fireEvent.click(screen.getByTestId("voice-mode-button"))
    expect(dictation.stopped).toBe(true)
    expect(screen.getByTestId("mic-button")).toHaveAttribute("aria-pressed", "false")

    const conversation = FakeRecognition.instances.at(-1)!
    fireEvent.click(screen.getByTestId("mic-button"))
    expect(conversation.stopped).toBe(true)
    expect(screen.getByTestId("voice-mode-button")).toHaveAttribute("aria-pressed", "false")
  })
})
