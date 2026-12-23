"use client"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { CloseIcon } from "@/components/briefing/icons"
import { ChatComposer } from "@/components/chat/ChatComposer"
import { VoiceModeButton, VoiceStatus } from "@/components/chat/VoiceMode"
import { JournalTurn } from "@/components/journal/JournalTurn"
import { MarkdownView } from "@/components/ui/MarkdownView"
import { useJournalChatJobState } from "@/lib/journalChatJobStore"
import { useJournalChatState } from "@/lib/journalChatStore"
import { useJournalNav } from "@/lib/journalNavStore"
import { entryHeading } from "@/lib/journalTime"
import { parseQaTranscript } from "@/lib/journalQa"
import { useFollowTail } from "@/lib/hooks/useFollowTail"
import { useSpeechRecognition } from "@/lib/hooks/useSpeechRecognition"
import { useVoiceConversation } from "@/lib/hooks/useVoiceConversation"

const HEADER_BTN =
  "rounded p-1 text-muted-foreground hover:bg-accent hover:text-accent-foreground"

/** Drop the leading `# Journal YYYY-MM-DD` heading — the panel header already shows the date. */
function stripTitleHeading(md: string): string {
  return md.replace(/^\s*# [^\n]*\n+/, "")
}

/** A saved entry: chat bubbles when it holds role-labelled Q&A, plain Markdown otherwise. */
function EntryBody({ md }: { md: string }) {
  const body = stripTitleHeading(md)
  const transcript = parseQaTranscript(body)
  if (!transcript) return <MarkdownView content={body} breaks />
  return (
    <div className="flex flex-col gap-6">
      {transcript.preamble && <MarkdownView content={transcript.preamble} breaks />}
      {transcript.turns.map((turn, i) => (
        <JournalTurn key={i} question={turn.question} answer={turn.answer} />
      ))}
    </div>
  )
}

export function JournalScreen() {
  const {
    selected,
    composing,
    trashPreview,
    content,
    trashContent,
    panelOpen,
    selectedMeta,
    trashMeta,
    viewEpoch,
    sortedEntries,
    entriesLoaded,
    loadDates,
    loadEntry,
    closePanel,
    restoreEntry,
    purgeEntry,
  } = useJournalNav()

  const t = useT()
  const [question, setQuestion] = useState("")
  const { supportsMic, listening, toggle: toggleMic, stop: stopMic } = useSpeechRecognition({
    onTranscript: setQuestion,
  })
  const journalChat = useJournalChatState()
  const job = useJournalChatJobState()
  const brainstorming = job.status === "pending" || job.status === "running"
  const chatError = job.error
  const brainstormEpoch = useRef(0)

  // The in-flight job only renders as a pending bubble while the view it
  // was started from is still current — matches the pre-refactor behavior
  // where switching entries/composing/trash cleared the visible transcript
  // even though the backend job kept running in the background.
  const showPendingTurn = job.jobId !== null && brainstormEpoch.current === viewEpoch.current
  const displayTurns = useMemo(
    () =>
      showPendingTurn
        ? [...journalChat.turns, { question: job.question, answer: job.assistantContent }]
        : journalChat.turns,
    [showPendingTurn, journalChat.turns, job.question, job.assistantContent],
  )

  const tailMessages = useMemo(
    () =>
      displayTurns.flatMap((turn) => [
        { role: "user", content: turn.question },
        { role: "assistant", content: turn.answer },
      ]),
    [displayTurns],
  )
  // Starts only when a brainstorm is sent, so opening an entry reads from the
  // top. The user-message trigger is off because committing a turn briefly
  // shows it next to its pending copy, which would look like a new question.
  const {
    ref: scrollRef,
    onScroll: onScrollPanel,
    follow: followTail,
    stopFollowing,
  } = useFollowTail(tailMessages, { followFromStart: false, followOnNewUserMessage: false })

  // A different entry, a new draft, or a trash preview is a fresh read from
  // the top; following restarts only with the next brainstorm.
  useEffect(() => {
    stopFollowing()
  }, [selected, composing, trashPreview, stopFollowing])

  // Called by ChatComposer, which holds the images and the send guards (empty
  // input, uploads still in flight).
  const startBrainstorm = useCallback(
    async (q: string, imagePaths: string[], voice = false) => {
      brainstormEpoch.current = viewEpoch.current
      followTail()
      await job.startJob({
        question: q,
        // The composer clears its images on send, including when the job is later
        // cancelled or fails — re-attaching images to a retyped question is a
        // minor inconvenience compared to threading the outcome back.
        imagePaths,
        targetEntryId: journalChat.entryId,
        ...(voice ? { voice: true } : {}),
      })
    },
    // viewEpoch is a ref with a stable identity; listing it costs nothing.
    [job, journalChat.entryId, followTail, viewEpoch],
  )

  const brainstorm = useCallback(async (imagePaths: string[]) => {
    const q = question.trim()
    if (!q || brainstorming) return
    stopMic()
    setQuestion("")
    await startBrainstorm(q, imagePaths)
  }, [question, brainstorming, startBrainstorm, stopMic])

  // Save the typed text as a plain entry, without calling Claude: a new entry
  // from + New, or an append to the entry that is open. This is also the only
  // way to start a journal, since a brainstorm needs recent entries to read.
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const saveEntry = useCallback(async () => {
    const text = question.trim()
    if (!text || saving || brainstorming) return
    setSaving(true)
    setSaveError(null)
    const target = journalChat.entryId
    try {
      const res = target
        ? await fetch(`/api/journal/${target}`, {
            method: "PATCH",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ content: text }),
          })
        : await fetch("/api/journal", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ content: text }),
          })
      if (!res.ok) {
        setSaveError(t("journal.saveFailedStatus", { status: res.status }))
        return
      }
      const entryId = target ?? ((await res.json()) as { id: string }).id
      stopMic()
      setQuestion("")
      await loadDates()
      await loadEntry(entryId)
    } catch (e) {
      setSaveError(t("journal.saveFailedError", { error: e instanceof Error ? e.message : String(e) }))
    } finally {
      setSaving(false)
    }
  }, [question, saving, brainstorming, journalChat.entryId, stopMic, loadDates, loadEntry, t])

  // A brainstorm reads recent entries, so with none it can only fail; point
  // the user at Save instead of letting them hit that error. Only after the
  // list has loaded, so the composer doesn't flicker into this state on mount.
  const journalEmpty = entriesLoaded && sortedEntries.length === 0

  // Abort the in-flight brainstorm and terminate the backend job — works
  // whether or not the backend job_id has arrived yet (journalChatJobStore
  // queues the cancel and fires the DELETE once it does).
  const cancelBrainstorm = useCallback(() => {
    if (job.status === "idle") return
    const q = job.question
    job.cancelJob()
    setQuestion(q)
  }, [job])

  // Hands-free conversation (#719), shared with Q&A. A finished turn is saved
  // to the entry like a typed one; the next spoken question waits until that
  // save is done ("done" lasts until JournalChatBridge resets the job), or the
  // bridge's reset would wipe the new job. A barge-in cancels without putting
  // the question back in the box; a cancelled brainstorm is never saved.
  const voice = useVoiceConversation({
    answer: job.assistantContent,
    answering: brainstorming,
    sendBlocked: job.status === "done",
    onUtterance: (text) => {
      if (!brainstorming) void startBrainstorm(text, [], true)
    },
    onBargeIn: () => job.cancelJob(),
  })
  const voiceOn = voice.phase !== "off"
  const toggleVoice = () => {
    if (voiceOn) {
      voice.stop()
      return
    }
    stopMic()
    voice.start()
  }
  const toggleDictation = (prefix: string) => {
    voice.stop()
    toggleMic(prefix)
  }
  // The composer is gone with the panel or in a trash preview; stop listening
  // rather than send speech from a hidden box.
  const composerHidden = !panelOpen || Boolean(trashPreview)
  const stopVoice = voice.stop
  useEffect(() => {
    if (composerHidden) stopVoice()
  }, [composerHidden, stopVoice])

  // Esc cancels the in-flight brainstorm (matches Q&A ChatForm behavior).
  useEffect(() => {
    if (!brainstorming) return
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault()
        cancelBrainstorm()
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [brainstorming, cancelBrainstorm])


  if (!panelOpen) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        {t("journal.selectEntry")}
      </div>
    )
  }

  const title = trashPreview
    ? trashMeta?.item || trashPreview
    : composing && !selected
      ? null
      : selectedMeta?.item || selected

  return (
    <div className="flex h-full min-w-0 flex-col overflow-hidden rounded-lg border bg-background">
      {/* Panel header */}
      <div className="flex items-center justify-between border-b px-4 py-2">
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          {!trashPreview && !(composing && !selected) && <span>{t("nav.journal")}</span>}
          {trashPreview ? (
            <>
              <span className="font-medium text-destructive">{t("journal.trash")}</span>
              <span>
                {entryHeading(trashPreview, trashMeta)}
              </span>
              {trashMeta && (
                <span>{(trashMeta.size / 1024).toFixed(1)} KB</span>
              )}
            </>
          ) : composing && !selected ? (
            <span className="font-medium">{t("journal.newEntry")}</span>
          ) : (
            <>
              <span>
                {selected && entryHeading(selected, selectedMeta)}
              </span>
              {selectedMeta && (
                <span>{(selectedMeta.size / 1024).toFixed(1)} KB</span>
              )}
              {selectedMeta?.notion_url ? (
                <a
                  href={selectedMeta.notion_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-blue-600 hover:underline dark:text-blue-400"
                >
                  {t("journal.synced")}
                </a>
              ) : (
                selectedMeta && (
                  <span data-tip={t("journal.syncTip")}>
                    {t("journal.notSynced")}
                  </span>
                )
              )}
            </>
          )}
        </div>
        <div className="flex items-center gap-2">
          {trashPreview && (
            <>
              <button
                type="button"
                onClick={() => void restoreEntry(trashPreview)}
                className="rounded-md border px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground"
              >
                {t("journal.restore")}
              </button>
              <button
                type="button"
                onClick={() => void purgeEntry(trashPreview)}
                className="rounded-md border px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-destructive"
              >
                {t("common.delete")}
              </button>
            </>
          )}
          <button
            onClick={closePanel}
            aria-label={t("briefing.closePanel")}
            className={HEADER_BTN}
          >
            <CloseIcon />
          </button>
        </div>
      </div>

      {/* Panel title */}
      {title && (
        <div className="border-b px-4 py-3">
          <h2 className="truncate text-sm font-semibold" data-testid="journal-panel-title">
            {title}
          </h2>
        </div>
      )}

      {/* Panel body: the entry and the brainstorm turns scroll; the composer
          below stays pinned to the bottom of the panel. */}
      <div
        ref={scrollRef}
        onScroll={onScrollPanel}
        className="scrollbar-slim flex-1 overflow-y-auto px-4 py-4 pr-6"
        data-testid="journal-scroll"
      >
        {trashPreview ? (
          /* Read-only preview of a trashed entry — no brainstorm here. */
          trashContent ? (
            <EntryBody md={trashContent} />
          ) : (
            <p className="text-sm text-muted-foreground">{t("common.loading")}</p>
          )
        ) : (
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
            {/* Entry content (read view; hidden while composing a new entry) */}
            {selected && content && (
              <div data-testid="journal-content">
                <EntryBody md={content} />
              </div>
            )}

            {displayTurns.length > 0 && (
              <div className="flex flex-col gap-6">
                {displayTurns.map((turn, i) => (
                  <JournalTurn key={i} question={turn.question} answer={turn.answer || null} />
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Brainstorm with Claude */}
      {!trashPreview && (
        <div className="border-t px-4 pb-4 pt-3">
          {(voiceOn || voice.error) && (
            <div className="pb-2">
              <VoiceStatus phase={voice.phase} interim={voice.interim} error={voice.error} />
            </div>
          )}
          <ChatComposer
            input={question}
            setInput={setQuestion}
            busy={brainstorming}
            supportsMic={supportsMic}
            listening={listening}
            onToggleMic={toggleDictation}
            onSend={(imagePaths) => void brainstorm(imagePaths)}
            onCancel={cancelBrainstorm}
            placeholder={
              journalEmpty
                ? t("journal.placeholderEmpty")
                : t("journal.placeholder")
            }
            sendLabel={t("journal.brainstorm")}
            cancelLabel={t("journal.stop")}
            sendDisabled={journalEmpty}
            extraControls={
              // A brainstorm needs recent entries, so there is nothing to talk over yet.
              voice.supported && !journalEmpty ? (
                <VoiceModeButton active={voiceOn} onToggle={toggleVoice} />
              ) : null
            }
            secondaryAction={{
              label: saving ? t("save.saving") : t("common.save"),
              onClick: () => void saveEntry(),
              disabled: saving,
            }}
          />
          {journalEmpty && (
            <p
              className="mx-auto max-w-3xl px-3 pt-2 text-xs text-muted-foreground"
              data-testid="journal-empty-hint"
            >
              {t("journal.emptyHint")}
            </p>
          )}
          {saveError && (
            <p className="mx-auto max-w-3xl px-3 pt-2 text-sm text-destructive" role="alert">
              {saveError}
            </p>
          )}
          {chatError && (
            <p className="mx-auto max-w-3xl px-3 pt-2 text-sm text-destructive">{chatError}</p>
          )}
        </div>
      )}
    </div>
  )
}
