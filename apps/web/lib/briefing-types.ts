import type { MessageKey } from "@/lib/i18n/messages/en"
import { createTranslator, type Translate } from "@/lib/i18n/translate"

export type BriefingFile = {
  name: string
  type: string
  date: string // YYYY-MM-DD
  size: number // bytes
}

export type BriefingListResponse = {
  files: BriefingFile[]
}

export type BriefingFileResponse = {
  name: string
  content: string
}

const KNOWN_TYPE_LABELS: Record<string, MessageKey> = {
  briefing: "briefing.type.briefing",
  local: "briefing.type.local",
  "weekly-summary": "briefing.type.weekly",
}

/** Map a type prefix to a display label: known → mapped, unknown → capitalized. */
export function briefingTypeLabel(type: string, t: Translate = createTranslator("en")): string {
  const key = KNOWN_TYPE_LABELS[type]
  if (key) return t(key)
  return type ? type[0].toUpperCase() + type.slice(1) : type
}
