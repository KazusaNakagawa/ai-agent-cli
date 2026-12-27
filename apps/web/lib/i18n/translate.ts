import type { Locale } from "./locale"
import { en, type MessageKey } from "./messages/en"
import { ja } from "./messages/ja"

export type { MessageKey }
export type TranslateParams = Record<string, string | number>
export type Translate = (key: MessageKey, params?: TranslateParams) => string

const DICTIONARIES: Record<Locale, Partial<Record<MessageKey, string>>> = { en, ja }

// Replace {name} placeholders. An unknown placeholder is left as-is so a
// missing param is visible on screen instead of silently disappearing.
export function interpolate(template: string, params?: TranslateParams): string {
  if (!params) return template
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in params ? String(params[name]) : match,
  )
}

// English is the source of truth: a key missing from another dictionary
// falls back to English so a partly translated screen still renders.
export function createTranslator(
  locale: Locale,
  dictionaries: Record<Locale, Partial<Record<MessageKey, string>>> = DICTIONARIES,
): Translate {
  const dict = dictionaries[locale]
  return (key, params) => interpolate(dict[key] ?? en[key], params)
}
