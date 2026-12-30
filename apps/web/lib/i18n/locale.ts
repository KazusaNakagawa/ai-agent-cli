// Locale model shared by the server (root layout) and the client provider.
// Kept free of React and Next imports so both sides and tests can use it.

export type Locale = "en" | "ja"

export const LOCALES: Locale[] = ["en", "ja"]
export const DEFAULT_LOCALE: Locale = "en"

// A cookie rather than localStorage so the server renders the chosen language
// on the first byte: no flash of English and no hydration mismatch.
export const LOCALE_COOKIE = "ai-agent-locale"
const ONE_YEAR_SECONDS = 60 * 60 * 24 * 365

export function isLocale(v: unknown): v is Locale {
  return v === "en" || v === "ja"
}

// Pick the first supported language in an Accept-Language header, honouring
// q-values. Returns null when nothing matches so the caller picks the default.
export function localeFromAcceptLanguage(header: string | null | undefined): Locale | null {
  if (!header) return null
  const ranked = header
    .split(",")
    .map((part, index) => {
      const [tag, ...params] = part.trim().split(";")
      const q = params
        .map((p) => p.trim())
        .find((p) => p.startsWith("q="))
      const quality = q ? Number(q.slice(2)) : 1
      return { tag: tag.trim().toLowerCase(), quality: Number.isFinite(quality) ? quality : 0, index }
    })
    .filter((entry) => entry.tag && entry.quality > 0)
    .sort((a, b) => b.quality - a.quality || a.index - b.index)
  for (const { tag } of ranked) {
    const primary = tag.split("-")[0]
    if (isLocale(primary)) return primary
  }
  return null
}

// The saved choice wins; otherwise follow the browser; otherwise English.
export function resolveLocale(
  cookieValue: string | null | undefined,
  acceptLanguage: string | null | undefined,
): Locale {
  if (isLocale(cookieValue)) return cookieValue
  return localeFromAcceptLanguage(acceptLanguage) ?? DEFAULT_LOCALE
}

export function localeCookie(locale: Locale): string {
  return `${LOCALE_COOKIE}=${locale}; Path=/; Max-Age=${ONE_YEAR_SECONDS}; SameSite=Lax`
}
