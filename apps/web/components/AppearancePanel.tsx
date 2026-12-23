"use client"
import { useT } from "@/components/I18nProvider"
import { LanguageSwitch } from "@/components/LanguageSwitch"
import { useTheme } from "@/components/ThemeProvider"
import type { MessageKey } from "@/lib/i18n/messages/en"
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

// Renders only the Theme, Background and Language controls. The "Appearance" label and
// any surrounding disclosure live in the Sidebar so this panel can be reused
// from a future /appearance route without duplicating the heading.
export function AppearancePanel() {
  const { theme, background, setTheme, setBackground } = useTheme()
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
        <LanguageSwitch />
      </div>
    </div>
  )
}
