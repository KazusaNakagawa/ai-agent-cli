"use client"
import { useLocale, useT } from "@/components/I18nProvider"
import { useTheme } from "@/components/ThemeProvider"
import type { MessageKey } from "@/lib/i18n/messages/en"
import { type Locale, LOCALES } from "@/lib/i18n/locale"
import { cn } from "@/lib/utils"
import {
  Background,
  BACKGROUNDS,
  Theme,
  THEMES,
} from "@/lib/theme"

const THEME_LABEL: Record<Theme, MessageKey> = {
  light: "appearance.theme.light",
  dark: "appearance.theme.dark",
}
const BG_LABEL: Record<Background, MessageKey> = {
  default: "appearance.bg.default",
  soft: "appearance.bg.soft",
}
// Each language is named in itself so it can be found from either side.
const LOCALE_LABEL: Record<Locale, string> = {
  en: "English",
  ja: "日本語",
}

// Renders only the Theme, Background and Language controls. The "Appearance" label and
// any surrounding disclosure live in the Sidebar so this panel can be reused
// from a future /appearance route without duplicating the heading.
export function AppearancePanel() {
  const { theme, background, setTheme, setBackground } = useTheme()
  const { locale, setLocale } = useLocale()
  const t = useT()
  return (
    <div className="space-y-2" data-testid="appearance-panel">
      <div className="space-y-1">
        <p className="text-[10px] uppercase text-muted-foreground">
          {t("appearance.theme")}
        </p>
        <div className="flex gap-1">
          {THEMES.map((th) => (
            <button
              key={th}
              type="button"
              onClick={() => setTheme(th)}
              aria-pressed={theme === th}
              data-testid={`theme-${th}`}
              className={cn(
                "flex-1 rounded-md border px-2 py-1 text-xs transition-colors",
                theme === th
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-input hover:bg-accent",
              )}
            >
              {t(THEME_LABEL[th])}
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-1">
        <p className="text-[10px] uppercase text-muted-foreground">
          {t("appearance.background")}
        </p>
        <div className="flex gap-1">
          {BACKGROUNDS.map((b) => (
            <button
              key={b}
              type="button"
              onClick={() => setBackground(b)}
              aria-pressed={background === b}
              data-testid={`bg-${b}`}
              className={cn(
                "flex-1 rounded-md border px-2 py-1 text-xs transition-colors",
                background === b
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-input hover:bg-accent",
              )}
            >
              {t(BG_LABEL[b])}
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-1">
        <p className="text-[10px] uppercase text-muted-foreground">
          {t("appearance.language")}
        </p>
        <div className="flex gap-1">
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
      </div>
    </div>
  )
}
