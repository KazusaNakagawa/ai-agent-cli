import { act, fireEvent, render, screen } from "@testing-library/react"
import { I18nProvider } from "@/components/I18nProvider"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

// A brainstorm needs at least one recent entry to read (#589), so these
// tests start from a journal that already has one.
const EARLIER_ENTRY = { id: "2026-11-01_080000", date: "2026-11-01", size: 40, item: "Earlier note", notion_url: "" }

import { JournalScreen } from "@/components/screens/JournalScreen"
import { JournalSidebarList } from "@/components/journal/JournalSidebarList"
import { JournalChatJobStateProvider } from "@/lib/journalChatJobStore"
import { JournalChatStateProvider } from "@/lib/journalChatStore"
import { JournalNavProvider } from "@/lib/journalNavStore"

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  })
}

function renderJournalScreen() {
  return render(
    <I18nProvider initialLocale="ja">
    <JournalChatStateProvider>
      <JournalChatJobStateProvider>
        <JournalNavProvider>
          <JournalSidebarList />
          <JournalScreen />
        </JournalNavProvider>
      </JournalChatJobStateProvider>
    </JournalChatStateProvider>
    </I18nProvider>,
  )
}

describe("JournalScreen voice input", () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.sessionStorage.clear()
    vi.stubGlobal("fetch", fetchMock)
    fetchMock.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url === "/api/journal" && (!init || !init.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse({ entries: [EARLIER_ENTRY] }))
      }
      return Promise.resolve(jsonResponse({}, 404))
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
    window.sessionStorage.clear()
  })

  it("shows the fallback message when SpeechRecognition is unsupported", () => {
    renderJournalScreen()
    fireEvent.click(screen.getByRole("button", { name: /new/i }))

    expect(screen.queryByTestId("mic-button")).toBeNull()
    expect(screen.getByTestId("mic-unsupported")).toBeInTheDocument()
  })

  it("inserts recognized speech into the brainstorm textarea", () => {
    class FakeRecognition {
      lang = ""
      continuous = false
      interimResults = false
      onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null = null
      onend: (() => void) | null = null
      onerror: ((e: { error: string }) => void) | null = null
      start() {
        this.onresult?.({ results: [[{ transcript: "hello from voice" }]] })
      }
      stop() {
        this.onend?.()
      }
    }
    vi.stubGlobal("SpeechRecognition", FakeRecognition)

    renderJournalScreen()
    fireEvent.click(screen.getByRole("button", { name: /new/i }))

    const micButton = screen.getByTestId("mic-button")

    // Initial state: not listening.
    expect(micButton).toHaveAttribute("aria-pressed", "false")
    expect(micButton).toHaveAttribute("aria-label", "音声入力開始")
    expect(micButton.querySelector("svg.lucide-mic")).toBeInTheDocument()

    fireEvent.click(micButton)

    // FakeRecognition.start() emits synchronously, so the transcript lands
    // before we assert the toggled-on state below.
    expect(micButton).toHaveAttribute("aria-pressed", "true")
    expect(micButton).toHaveAttribute("aria-label", "音声入力停止")
    expect(micButton.querySelector("svg.lucide-square")).toBeInTheDocument()

    const textarea = screen.getByPlaceholderText(
      /what should i focus on/i,
    ) as HTMLTextAreaElement
    expect(textarea.value).toBe("hello from voice")

    // Toggle off again and confirm the state resets.
    fireEvent.click(micButton)

    expect(micButton).toHaveAttribute("aria-pressed", "false")
    expect(micButton).toHaveAttribute("aria-label", "音声入力開始")
    expect(micButton.querySelector("svg.lucide-mic")).toBeInTheDocument()
  })

  it("turns the mic off on Brainstorm so a late result can't refill the box", () => {
    let live: { onresult: ((e: unknown) => void) | null } | null = null
    class FakeRecognition {
      lang = ""
      continuous = false
      interimResults = false
      onresult: ((e: unknown) => void) | null = null
      onend: (() => void) | null = null
      onerror: ((e: unknown) => void) | null = null
      start() {
        live = this
      }
      stop() {}
    }
    vi.stubGlobal("SpeechRecognition", FakeRecognition)
    renderJournalScreen()
    fireEvent.click(screen.getByRole("button", { name: /new/i }))
    const textarea = screen.getByPlaceholderText(/what should i focus on/i) as HTMLTextAreaElement
    const mic = screen.getByTestId("mic-button")
    const dictate = () =>
      act(() => live!.onresult!({ results: [[{ transcript: "dictated idea" }]] }))

    fireEvent.click(mic)
    dictate()
    expect(textarea.value).toBe("dictated idea")
    fireEvent.click(screen.getByRole("button", { name: "Brainstorm" }))

    expect(mic).toHaveAttribute("aria-pressed", "false")
    dictate()
    expect(textarea.value).toBe("")
  })
})
