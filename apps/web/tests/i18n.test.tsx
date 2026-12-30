import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { AppearancePanel } from "@/components/AppearancePanel"
import { I18nProvider, useT } from "@/components/I18nProvider"
import { Wizard } from "@/components/onboarding/Wizard"
import { ServiceTabs } from "@/components/ServiceTabs"
import { ThemeProvider } from "@/components/ThemeProvider"
import {
  LOCALE_COOKIE,
  localeFromAcceptLanguage,
  resolveLocale,
} from "@/lib/i18n/locale"
import { en } from "@/lib/i18n/messages/en"
import { ja } from "@/lib/i18n/messages/ja"
import { rich } from "@/lib/i18n/rich"
import { createTranslator, interpolate } from "@/lib/i18n/translate"

vi.mock("next/navigation", () => ({ usePathname: () => "/portfolio" }))

function clearLocaleCookie() {
  document.cookie = `${LOCALE_COOKIE}=; Path=/; Max-Age=0`
}

describe("locale resolution", () => {
  it("prefers a valid cookie over the browser language", () => {
    expect(resolveLocale("ja", "en-US,en;q=0.9")).toBe("ja")
    expect(resolveLocale("en", "ja-JP")).toBe("en")
  })

  it("ignores an unknown cookie value and follows Accept-Language", () => {
    expect(resolveLocale("fr", "ja-JP,ja;q=0.9,en;q=0.8")).toBe("ja")
  })

  it("defaults to English when nothing matches", () => {
    expect(resolveLocale(undefined, undefined)).toBe("en")
    expect(resolveLocale(undefined, "fr-FR,de;q=0.8")).toBe("en")
  })

  it("ranks Accept-Language by q-value and skips q=0", () => {
    expect(localeFromAcceptLanguage("en;q=0.5,ja;q=0.9")).toBe("ja")
    expect(localeFromAcceptLanguage("ja;q=0,en")).toBe("en")
    expect(localeFromAcceptLanguage("fr,ja-JP;q=0.7")).toBe("ja")
  })
})

describe("translator", () => {
  it("translates a key Japanese defines", () => {
    expect(createTranslator("ja")("nav.portfolio")).toBe("ポートフォリオ")
    expect(createTranslator("en")("nav.portfolio")).toBe("Portfolio")
  })

  it("falls back to English for a key Japanese lacks", () => {
    const t = createTranslator("ja", { en, ja: { "nav.run": "実行" } })
    expect(t("nav.run")).toBe("実行")
    expect(t("nav.portfolio")).toBe("Portfolio")
  })

  it("fills {placeholders} and leaves unknown ones visible", () => {
    expect(interpolate("{n} of {total}", { n: 2, total: 5 })).toBe("2 of 5")
    expect(interpolate("Hi {name}", {})).toBe("Hi {name}")
    expect(interpolate("plain")).toBe("plain")
  })

  it("has a Japanese entry only for keys English defines", () => {
    for (const key of Object.keys(ja)) expect(en).toHaveProperty(key)
  })
})

describe("I18nProvider", () => {
  afterEach(() => {
    clearLocaleCookie()
    document.documentElement.lang = ""
  })

  it("renders English outside a provider", () => {
    function Probe() {
      return <span>{useT()("nav.portfolio")}</span>
    }
    render(<Probe />)
    expect(screen.getByText("Portfolio")).toBeInTheDocument()
  })

  it("switches the chrome to Japanese, sets <html lang> and saves the cookie", async () => {
    const user = userEvent.setup()
    render(
      <I18nProvider initialLocale="en">
        <ThemeProvider>
          <ServiceTabs />
          <AppearancePanel />
        </ThemeProvider>
      </I18nProvider>,
    )
    expect(screen.getByText("Briefing")).toBeInTheDocument()
    expect(screen.getByTestId("locale-en")).toHaveAttribute("aria-pressed", "true")

    await user.click(screen.getByTestId("locale-ja"))

    expect(screen.getByText("ブリーフィング")).toBeInTheDocument()
    expect(screen.getByText("テーマ")).toBeInTheDocument()
    expect(screen.getByTestId("locale-ja")).toHaveAttribute("aria-pressed", "true")
    expect(document.documentElement.lang).toBe("ja")
    expect(document.cookie).toContain(`${LOCALE_COOKIE}=ja`)
  })

  it("starts in the locale the server resolved", () => {
    render(
      <I18nProvider initialLocale="ja">
        <ServiceTabs />
      </I18nProvider>,
    )
    expect(screen.getByText("ジャーナル")).toBeInTheDocument()
    expect(document.documentElement.lang).toBe("ja")
  })
})

describe("rich", () => {
  it("puts React nodes into placeholders and keeps the text around them", () => {
    render(<p data-testid="r">{rich("Run {cmd} first, then {x}.", { cmd: <code>login</code> })}</p>)
    const p = screen.getByTestId("r")
    expect(p.textContent).toBe("Run login first, then {x}.")
    expect(p.querySelector("code")?.textContent).toBe("login")
  })
})

describe("onboarding wizard in Japanese", () => {
  afterEach(() => {
    clearLocaleCookie()
    vi.unstubAllGlobals()
  })

  it("renders Step 1 in Japanese and can switch to English without a sidebar", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })))
    const user = userEvent.setup()
    render(
      <I18nProvider initialLocale="ja">
        <Wizard />
      </I18nProvider>,
    )
    expect(screen.getByText("ステップ 1 / 4")).toBeInTheDocument()
    expect(screen.getByText("Claude の呼び出し方を選ぶ")).toBeInTheDocument()
    expect(screen.getByText("claude login", { selector: "code" })).toBeInTheDocument()

    await user.click(screen.getByTestId("locale-en"))

    expect(screen.getByText("Choose how to call Claude")).toBeInTheDocument()
    expect(screen.getByTestId("wizard-primary")).toHaveTextContent("Next")
  })
})
