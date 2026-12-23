"use client"
import { AudioLines } from "lucide-react"

import { useT } from "@/components/I18nProvider"
import { Button } from "@/components/ui/button"
import type { VoicePhase } from "@/lib/hooks/useVoiceConversation"
import type { MessageKey } from "@/lib/i18n/messages/en"

const PHASE_LABEL: Record<VoicePhase, MessageKey | null> = {
  off: null,
  listening: "voice.listening",
  thinking: "voice.thinking",
  speaking: "voice.speaking",
}

export function VoiceModeButton({ active, onToggle }: { active: boolean; onToggle: () => void }) {
  const t = useT()
  return (
    <Button
      type="button"
      variant={active ? "destructive" : "ghost"}
      size="icon"
      className="rounded-full"
      onClick={onToggle}
      data-testid="voice-mode-button"
      aria-label={active ? t("voice.end") : t("voice.start")}
      aria-pressed={active}
      data-tip={active ? t("voice.end") : t("voice.startTip")}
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
  const t = useT()
  const label = PHASE_LABEL[phase]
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
          <span className="font-medium text-foreground">{label ? t(label) : ""}</span>
          {interim && <span className="ml-2">「{interim}」</span>}
          <span className="ml-2">{t("voice.earphones")}</span>
        </>
      )}
    </div>
  )
}
