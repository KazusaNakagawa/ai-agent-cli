"use client"
import { AudioLines } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { VoicePhase } from "@/lib/hooks/useVoiceConversation"

const PHASE_LABEL: Record<VoicePhase, string> = {
  off: "",
  listening: "聞き取り中…",
  thinking: "考え中…",
  speaking: "話し中… (話しかけると止まります)",
}

export function VoiceModeButton({ active, onToggle }: { active: boolean; onToggle: () => void }) {
  return (
    <Button
      type="button"
      variant={active ? "destructive" : "ghost"}
      size="icon"
      className="rounded-full"
      onClick={onToggle}
      data-testid="voice-mode-button"
      aria-label={active ? "会話モード終了" : "会話モード開始"}
      aria-pressed={active}
      data-tip={active ? "会話モード終了" : "会話モード: 声で質問し、回答を読み上げ (イヤホン推奨)"}
    >
      <AudioLines aria-hidden className="h-4 w-4" />
    </Button>
  )
}

export function VoiceStatus({
  phase,
  interim,
  error,
}: {
  phase: VoicePhase
  interim: string
  error: string | null
}) {
  return (
    <div
      className="mx-auto w-full max-w-3xl px-3 text-xs text-muted-foreground"
      role="status"
      aria-live="polite"
      data-testid="voice-status"
    >
      {error ? (
        <span className="text-destructive">{error}</span>
      ) : (
        <>
          <span className="font-medium text-foreground">{PHASE_LABEL[phase]}</span>
          {interim && <span className="ml-2">「{interim}」</span>}
          <span className="ml-2">スピーカーの音を拾うことがあるため、イヤホン推奨です。</span>
        </>
      )}
    </div>
  )
}
