"use client"
import { useRouter } from "next/navigation"
import { useState } from "react"

import { useT } from "@/components/I18nProvider"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { SaveStatus, SaveStatusValue } from "@/components/SaveStatus"
import {
  ALLOCATION_KEYS,
  FX_LEVEL_KEYS,
  InvestmentPolicy,
} from "@/lib/investment-policy-types"
import type { MessageKey } from "@/lib/i18n/messages/en"
import {
  ValidationErrorMap,
  parseValidationErrors,
} from "@/lib/validation-errors"

type Props = {
  initial: InvestmentPolicy | null
  // Set when the file exists but GET refused it; saving replaces the file.
  loadError: string | null
  portfolioTickers: string[]
  // ISO date (YYYY-MM-DD); injectable so tests do not depend on the clock.
  today?: string
}

type HoldingRow = { ticker: string; thesis: string; sellWhen: string; reviewBy: string }
type FxKey = (typeof FX_LEVEL_KEYS)[number]
type AllocKey = (typeof ALLOCATION_KEYS)[number]

const ENDPOINT = "/api/investment-policy"

const FX_LABELS: Record<FxKey, MessageKey> = {
  intervention_watch: "policy.fx.intervention_watch",
  usd_add_on_below: "policy.fx.usd_add_on_below",
  target_usd_share_max: "policy.fx.target_usd_share_max",
}
const ALLOC_LABELS: Record<AllocKey, MessageKey> = {
  high_risk_bucket_max: "policy.alloc.high_risk_bucket_max",
  single_high_risk_max: "policy.alloc.single_high_risk_max",
}

const normTicker = (s: string) => s.trim().toUpperCase()
const numText = (v: number | null | undefined) => (v == null ? "" : String(v))
// Blank means "unset"; anything non-numeric is sent as-is so the server names the field.
const numValue = (s: string): number | string | null => {
  const t = s.trim()
  if (t === "") return null
  const n = Number(t)
  return Number.isFinite(n) ? n : t
}
const localToday = () => {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function toRows(policy: InvestmentPolicy | null): HoldingRow[] {
  return (policy?.holdings ?? []).map((h) => ({
    ticker: h.ticker,
    thesis: h.thesis,
    sellWhen: h.sell_when.join("\n"),
    reviewBy: h.review_by ?? "",
  }))
}

function toTexts<K extends string>(
  keys: readonly K[],
  source: Partial<Record<K, number | null>> | null | undefined,
): Record<K, string> {
  return Object.fromEntries(keys.map((k) => [k, numText(source?.[k])])) as Record<K, string>
}

function ErrorText({ msg, testid }: { msg?: string; testid: string }) {
  if (!msg) return null
  return (
    <p className="text-xs text-destructive" data-testid={testid}>
      {msg}
    </p>
  )
}

export function InvestmentPolicyForm({ initial, loadError, portfolioTickers, today }: Props) {
  const t = useT()
  const router = useRouter()
  const [rows, setRows] = useState<HoldingRow[]>(() => toRows(initial))
  const [fxSymbol, setFxSymbol] = useState(initial?.fx?.symbol ?? "")
  const [fx, setFx] = useState(() => toTexts(FX_LEVEL_KEYS, initial?.fx))
  const [alloc, setAlloc] = useState(() => toTexts(ALLOCATION_KEYS, initial?.allocation))
  const [status, setStatus] = useState<SaveStatusValue>("idle")
  const [errors, setErrors] = useState<ValidationErrorMap>(new Map())
  const [genericError, setGenericError] = useState<string | null>(null)
  const [staleLoadError, setStaleLoadError] = useState(loadError)
  const [confirmClear, setConfirmClear] = useState(false)

  const held = new Set(portfolioTickers.map(normTicker))
  const todayIso = today ?? localToday()

  const updateRow = (idx: number, patch: Partial<HoldingRow>) =>
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)))

  const buildPayload = () => {
    const fxLevels = Object.fromEntries(
      FX_LEVEL_KEYS.map((k) => [k, numValue(fx[k])]).filter(([, v]) => v !== null),
    )
    const allocLevels = Object.fromEntries(
      ALLOCATION_KEYS.map((k) => [k, numValue(alloc[k])]).filter(([, v]) => v !== null),
    )
    const fxEmpty = fxSymbol.trim() === "" && Object.keys(fxLevels).length === 0
    return {
      holdings: rows.map((r) => ({
        ticker: normTicker(r.ticker),
        thesis: r.thesis,
        sell_when: r.sellWhen.split("\n").map((s) => s.trim()).filter(Boolean),
        review_by: r.reviewBy === "" ? null : r.reviewBy,
      })),
      fx: fxEmpty ? null : { symbol: fxSymbol, ...fxLevels },
      allocation: Object.keys(allocLevels).length === 0 ? null : allocLevels,
    }
  }

  const begin = () => {
    setStatus("saving")
    setErrors(new Map())
    setGenericError(null)
  }

  const send = async (init: RequestInit): Promise<Response | null> => {
    try {
      return await fetch(ENDPOINT, init)
    } catch (e) {
      setGenericError(e instanceof Error ? e.message : t("common.networkError"))
      setStatus("error")
      return null
    }
  }

  const onSave = async () => {
    setConfirmClear(false)
    begin()
    const res = await send({
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(buildPayload()),
    })
    if (!res) return
    if (res.ok) {
      setStatus("saved")
      setStaleLoadError(null)
      router.refresh()
      return
    }
    if (res.status === 422) setErrors(await parseValidationErrors(res))
    else setGenericError(`PUT ${ENDPOINT} failed (HTTP ${res.status})`)
    setStatus("error")
  }

  const onClear = async () => {
    if (!confirmClear) {
      setConfirmClear(true)
      return
    }
    setConfirmClear(false)
    begin()
    const res = await send({ method: "DELETE" })
    if (!res) return
    if (!res.ok) {
      setGenericError(`DELETE ${ENDPOINT} failed (HTTP ${res.status})`)
      setStatus("error")
      return
    }
    setRows([])
    setFxSymbol("")
    setFx(toTexts(FX_LEVEL_KEYS, null))
    setAlloc(toTexts(ALLOCATION_KEYS, null))
    setStaleLoadError(null)
    setStatus("saved")
    router.refresh()
  }

  const sellWhenError = (idx: number) => {
    const prefix = `holdings/${idx}/sell_when`
    for (const [k, v] of errors) if (k === prefix || k.startsWith(`${prefix}/`)) return v
    return undefined
  }

  return (
    <div className="space-y-4">
      {staleLoadError && (
        <p className="rounded-md border border-destructive/40 p-3 text-sm text-destructive" data-testid="policy-load-error">
          {t("policy.staleLoad", { error: staleLoadError })}
        </p>
      )}

      <section className="space-y-3">
        <h3 className="text-sm font-semibold">{t("policy.holdings")}</h3>
        <ErrorText msg={errors.get("holdings")} testid="policy-holdings-error" />
        {rows.map((row, idx) => {
          const notHeld = row.ticker.trim() !== "" && !held.has(normTicker(row.ticker))
          const overdue = row.reviewBy !== "" && row.reviewBy < todayIso
          return (
            <Card key={idx}>
              <CardContent className="space-y-3 pt-6">
                <div className="grid gap-3 sm:grid-cols-[10rem_1fr_11rem]">
                  <div className="space-y-1">
                    <label className="text-sm font-medium">{t("policy.ticker")}</label>
                    <Input
                      value={row.ticker}
                      onChange={(e) => updateRow(idx, { ticker: e.target.value.toUpperCase() })}
                      onBlur={(e) => updateRow(idx, { ticker: normTicker(e.target.value) })}
                      aria-label={t("policy.tickerN", { n: idx + 1 })}
                      data-testid={`policy-ticker-${idx}`}
                    />
                    <ErrorText msg={errors.get(`holdings/${idx}/ticker`)} testid={`policy-ticker-error-${idx}`} />
                  </div>
                  <div className="space-y-1">
                    <label className="text-sm font-medium">{t("policy.thesis")}</label>
                    <Input
                      value={row.thesis}
                      onChange={(e) => updateRow(idx, { thesis: e.target.value })}
                      aria-label={t("policy.thesisN", { n: idx + 1 })}
                      data-testid={`policy-thesis-${idx}`}
                    />
                    <ErrorText msg={errors.get(`holdings/${idx}/thesis`)} testid={`policy-thesis-error-${idx}`} />
                  </div>
                  <div className="space-y-1">
                    <label className="text-sm font-medium">{t("policy.reviewBy")}</label>
                    <Input
                      type="date"
                      value={row.reviewBy}
                      onChange={(e) => updateRow(idx, { reviewBy: e.target.value })}
                      aria-label={t("policy.reviewByN", { n: idx + 1 })}
                      data-testid={`policy-review-by-${idx}`}
                    />
                    <ErrorText msg={errors.get(`holdings/${idx}/review_by`)} testid={`policy-review-by-error-${idx}`} />
                  </div>
                </div>
                <div className="space-y-1">
                  <label className="text-sm font-medium">{t("policy.sellWhen")}</label>
                  <textarea
                    className="min-h-20 w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm"
                    value={row.sellWhen}
                    onChange={(e) => updateRow(idx, { sellWhen: e.target.value })}
                    aria-label={t("policy.sellWhenN", { n: idx + 1 })}
                    data-testid={`policy-sell-when-${idx}`}
                  />
                  <ErrorText msg={sellWhenError(idx)} testid={`policy-sell-when-error-${idx}`} />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {notHeld && (
                    <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300" data-testid={`policy-not-held-${idx}`}>
                      {t("policy.notHeld")}
                    </span>
                  )}
                  {overdue && (
                    <span className="rounded bg-destructive/15 px-2 py-0.5 text-xs text-destructive" data-testid={`policy-overdue-${idx}`}>
                      {t("policy.overdue")}
                    </span>
                  )}
                  <Button
                    variant="ghost"
                    className="ml-auto"
                    onClick={() => setRows((prev) => prev.filter((_, i) => i !== idx))}
                    data-testid={`policy-remove-${idx}`}
                  >
                    {t("common.delete")}
                  </Button>
                </div>
              </CardContent>
            </Card>
          )
        })}
        <Button
          variant="outline"
          onClick={() => setRows((prev) => [...prev, { ticker: "", thesis: "", sellWhen: "", reviewBy: "" }])}
          data-testid="policy-add-holding"
        >
          {t("policy.addHolding")}
        </Button>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">{t("policy.fxLevels")}</h3>
        <ErrorText msg={errors.get("fx")} testid="policy-fx-error" />
        <div className="grid gap-3 sm:grid-cols-4">
          <div className="space-y-1">
            <label className="text-sm font-medium">{t("policy.symbol")}</label>
            <Input value={fxSymbol} onChange={(e) => setFxSymbol(e.target.value)} placeholder="JPY=X" aria-label={t("policy.fxSymbol")} data-testid="policy-fx-symbol" />
            <ErrorText msg={errors.get("fx/symbol")} testid="policy-fx-symbol-error" />
          </div>
          {FX_LEVEL_KEYS.map((k) => (
            <div className="space-y-1" key={k}>
              <label className="text-sm font-medium">{t(FX_LABELS[k])}</label>
              <Input inputMode="decimal" value={fx[k]} onChange={(e) => setFx((p) => ({ ...p, [k]: e.target.value }))} aria-label={t(FX_LABELS[k])} data-testid={`policy-fx-${k}`} />
              <ErrorText msg={errors.get(`fx/${k}`)} testid={`policy-fx-${k}-error`} />
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">{t("policy.allocation")}</h3>
        <ErrorText msg={errors.get("allocation")} testid="policy-alloc-error" />
        <div className="grid gap-3 sm:grid-cols-2">
          {ALLOCATION_KEYS.map((k) => (
            <div className="space-y-1" key={k}>
              <label className="text-sm font-medium">{t(ALLOC_LABELS[k])}</label>
              <Input inputMode="decimal" value={alloc[k]} onChange={(e) => setAlloc((p) => ({ ...p, [k]: e.target.value }))} placeholder={t("policy.builtInDefault")} aria-label={t(ALLOC_LABELS[k])} data-testid={`policy-alloc-${k}`} />
              <ErrorText msg={errors.get(`allocation/${k}`)} testid={`policy-alloc-${k}-error`} />
            </div>
          ))}
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void onSave()} disabled={status === "saving"} data-testid="policy-save">
          {t("policy.save")}
        </Button>
        <Button variant="ghost" onClick={() => void onClear()} disabled={status === "saving"} data-testid="policy-clear">
          {confirmClear ? t("policy.confirmClear") : t("policy.clear")}
        </Button>
        <SaveStatus status={status} />
      </div>
      {genericError && (
        <p className="text-sm text-destructive" data-testid="policy-generic-error">
          {genericError}
        </p>
      )}
    </div>
  )
}
