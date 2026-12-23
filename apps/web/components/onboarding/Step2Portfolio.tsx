"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { Input } from "@/components/ui/input"
import { BriefingConfig, WatchSector } from "@/lib/config-types"
import { WizardData } from "./Wizard"
import { WizardShell } from "./wizard-shell"

type Props = {
  data: WizardData
  setData: (updater: (prev: WizardData) => WizardData) => void
  onNext: () => void
  onBack: () => void
  step: 1 | 2 | 3 | 4
  onBusyChange?: (busy: boolean) => void
  // Current briefing.json when re-running setup; null on a first run.
  existing?: BriefingConfig | null
}

const splitCsv = (raw: string): string[] =>
  raw
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean)

// Backend writes tickers verbatim and downstream metrics sum over the array,
// so dedupe + uppercase here to avoid double-counting (PLTR vs pltr) and
// repeat fetches.
const normalizeTickers = (raw: string): string[] =>
  Array.from(new Set(splitCsv(raw).map((t) => t.toUpperCase())))

// The first run's synthesised "Default" sector mirrors the portfolio. While it
// still does, a re-run keeps it in step; once the user has edited it, leave it.
const isMirroredDefault = (s: WatchSector, portfolioTickers: string[]): boolean =>
  s.sector === "Default" &&
  s.tickers.length === portfolioTickers.length &&
  s.tickers.every((t) => portfolioTickers.includes(t))

export function Step2Portfolio({
  data,
  setData,
  onNext,
  onBack,
  step,
  existing = null,
  onBusyChange,
}: Props) {
  const [tickersRaw, setTickersRaw] = useState<string>(data.tickers.join(", "))
  const [themesRaw, setThemesRaw] = useState<string>(data.themes.join(", "))
  const t = useT()
  const [busy, setBusy] = useState(false)

  // Lets the wizard hold back "Skip setup" while this step is saving.
  useEffect(() => {
    onBusyChange?.(busy)
  }, [busy, onBusyChange])
  const [error, setError] = useState<string | null>(null)

  const tickers = normalizeTickers(tickersRaw)
  const themes = splitCsv(themesRaw)
  const canSubmit = tickers.length > 0

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      // PUT /api/config replaces the whole file, so a re-run keeps every
      // section this step does not edit. On a first run the backend schema
      // requires >=1 watch_sector: we synthesise a default sector wrapping
      // the same tickers, and the user refines it later from the sidebar.
      const payload: BriefingConfig = existing
        ? {
            ...existing,
            portfolio: { ...existing.portfolio, tickers, themes },
            watch_sectors: existing.watch_sectors.map((s) =>
              isMirroredDefault(s, existing.portfolio.tickers) ? { ...s, tickers } : s,
            ),
          }
        : {
            portfolio: { tickers, themes },
            watch_sectors: [
              { sector: "Default", tickers, notes: null },
            ],
            geopolitical: { conflicts: [] },
            watch_events: [],
          }
      const res = await fetch("/api/config", {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      })
      if (!res.ok) {
        const text = await res.text()
        setError(`PUT /api/config failed (HTTP ${res.status}): ${text}`)
        return
      }
      setData((prev) => ({ ...prev, tickers, themes }))
      onNext()
    } catch (e) {
      setError(e instanceof Error ? e.message : t("common.networkError"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <WizardShell
      step={step}
      title={t("step2.title")}
      description={t("step2.description")}
      busy={busy}
      error={error}
      primaryLabel={t("common.next")}
      primaryDisabled={!canSubmit}
      onPrimary={submit}
      onBack={onBack}
    >
      <label className="block space-y-1">
        <span className="text-sm font-medium">{t("step2.tickers")}</span>
        <Input
          value={tickersRaw}
          onChange={(e) => setTickersRaw(e.target.value)}
          placeholder="PLTR, NVDA, GOOGL"
          data-testid="tickers-input"
        />
        <span className="text-xs text-muted-foreground">
          {t("step2.tickersRequired")}
        </span>
      </label>
      <label className="block space-y-1">
        <span className="text-sm font-medium">{t("step2.themes")}</span>
        <Input
          value={themesRaw}
          onChange={(e) => setThemesRaw(e.target.value)}
          placeholder="AI規制, 半導体, 関税"
          data-testid="themes-input"
        />
      </label>
    </WizardShell>
  )
}
