"use client"
import { useLocale } from "@/components/I18nProvider"
import { type Locale, LOCALES } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"

// Each language is named in itself so it can be found from either side.
const LOCALE_LABEL: Record<Locale, string> = {
  en: "English",
  ja: "日本語",
}

// English / 日本語 toggle. Used by Config → Appearance and by the onboarding
// wizard, which has no sidebar.
export function LanguageSwitch({ className }: { className?: string }) {
  const { locale, setLocale } = useLocale()
  return (
    <div className={cn("flex gap-1", className)} role="group" aria-label="Language / 言語">
      {LOCALES.map((l) => (
        <button
          key={l}
          type="button"
          lang={l}
          onClick={() => setLocale(l)}
          aria-pressed={locale === l}
          data-testid={`locale-${l}`}
          className={cn(
            "flex-1 rounded-md border px-2 py-1 text-xs transition-colors",
            locale === l
              ? "border-primary bg-primary text-primary-foreground"
              : "border-input hover:bg-accent",
          )}
        >
          {LOCALE_LABEL[l]}
        </button>
      ))}
    </div>
  )
}
