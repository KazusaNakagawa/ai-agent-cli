"use client"
import { useEffect, useMemo, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { MonitorStackedChart } from "@/components/MonitorStackedChart"
import {
  buildModelColorMap,
  MonitorMetric,
  MonitorRange,
  MonitorResponse,
  sinceForRange,
} from "@/lib/monitor-types"

function formatCost(value: number): string {
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function formatTokens(value: number): string {
  return value.toLocaleString("en-US")
}

// All-traffic token usage monitor (Claude Code transcripts). Fetches through
// the Next /api proxy, which injects the Bearer token server-side.
export function MonitorDashboard() {
  const t = useT()
  const [data, setData] = useState<MonitorResponse | null>(null)
  const [metric, setMetric] = useState<MonitorMetric>("cost_usd")
  const [range, setRange] = useState<MonitorRange>("7d")
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    const since = sinceForRange(range)
    const query = since ? `?since=${encodeURIComponent(since)}` : ""
    fetch(`/api/usage/monitor${query}`, { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json() as Promise<MonitorResponse>
      })
      .then((body) => !cancelled && setData(body))
      .catch((e) => !cancelled && setError(String(e)))
    return () => {
      cancelled = true
    }
  }, [range])

  const colorMap = useMemo(
    () => buildModelColorMap(data?.by_model.map((m) => m.key) ?? []),
    [data],
  )

  if (error) {
    return (
      <p data-testid="monitor-error" className="text-sm text-destructive">
        {t("monitor.loadFailed", { error })}
      </p>
    )
  }

  if (data === null) {
    return (
      <p data-testid="monitor-loading" className="text-sm text-muted-foreground">
        {t("monitor.loading")}
      </p>
    )
  }

  const formatValue = metric === "cost_usd" ? formatCost : formatTokens
  const totalValue =
    metric === "cost_usd" ? formatCost(data.total_cost_usd) : formatTokens(data.total_tokens)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          {t("chart.metric")}
          <select
            data-testid="monitor-metric-select"
            value={metric}
            onChange={(e) => setMetric(e.target.value as MonitorMetric)}
            className="rounded-md border bg-background px-2 py-1 text-sm"
          >
            {(["cost_usd", "tokens"] as MonitorMetric[]).map((m) => (
              <option key={m} value={m}>
                {t(`monitor.metric.${m}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          {t("chart.range")}
          <select
            data-testid="monitor-range-select"
            value={range}
            onChange={(e) => setRange(e.target.value as MonitorRange)}
            className="rounded-md border bg-background px-2 py-1 text-sm"
          >
            {(["7d", "30d", "all"] as MonitorRange[]).map((r) => (
              <option key={r} value={r}>
                {t(`chart.range.${r}`)}
              </option>
            ))}
          </select>
        </label>
        <span data-testid="monitor-total" className="ml-auto text-sm font-medium">
          {t("monitor.total", { value: totalValue })}
        </span>
      </div>

      {/* The figures are good enough to see scale and spot a spike, and not
          good enough to reconcile against anything. Say which, rather than
          leaving "estimate" to carry that on its own. */}
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>
          {t("monitor.disclaimer")}
        </p>
        <p data-testid="monitor-rates-as-of">
          {data.rates_as_of
            ? t("monitor.ratesAsOf", { date: data.rates_as_of })
            : t("monitor.rates")}
        </p>
        <details data-testid="monitor-accuracy-note">
          <summary className="cursor-pointer underline-offset-2 hover:underline">
            {t("monitor.why")}
          </summary>
          <ul className="ml-1 mt-1 list-disc space-y-0.5 pl-4">
            <li>
              {t("monitor.why.length")}
            </li>
            <li>
              {t("monitor.why.tools")}
            </li>
            <li>
              {t("monitor.why.cache")}
            </li>
          </ul>
        </details>
      </div>

      {data.by_date.length === 0 ? (
        <p data-testid="monitor-empty" className="text-sm text-muted-foreground">
          {t("monitor.empty")}
        </p>
      ) : (
        <>
          <section className="space-y-2">
            <h3 className="text-sm font-medium text-muted-foreground">
              {t("monitor.dailyByModel", {
                range: t(`chart.range.${range}`),
                metric: t(`monitor.metric.${metric}`),
              })}
            </h3>
            <MonitorStackedChart byDate={data.by_date} metric={metric} colorMap={colorMap} />
            <ul data-testid="monitor-legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
              {data.by_model.map((m) => (
                <li key={m.key} className="flex items-center gap-1.5">
                  <span
                    data-testid="monitor-legend-swatch"
                    aria-hidden
                    className="inline-block h-2.5 w-2.5 rounded-sm opacity-75"
                    style={{ backgroundColor: colorMap[m.key] }}
                  />
                  <span>{m.key}</span>
                </li>
              ))}
            </ul>
          </section>

          <div className="grid gap-6 sm:grid-cols-2">
            <section className="space-y-1">
              <h3 className="text-sm font-medium text-muted-foreground">{t("monitor.byModel")}</h3>
              <ul data-testid="monitor-by-model" className="space-y-1 text-sm">
                {data.by_model.map((m) => (
                  <li key={m.key} className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 truncate">
                      <span
                        aria-hidden
                        className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm opacity-75"
                        style={{ backgroundColor: colorMap[m.key] }}
                      />
                      {m.key}
                      {m.key === "<synthetic>" && (
                        <span className="text-muted-foreground">
                          {" "}
                          {t("monitor.synthetic")}
                        </span>
                      )}
                    </span>
                    <span className="tabular-nums">
                      {formatValue(metric === "cost_usd" ? m.cost_usd : m.tokens)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>

            <section className="space-y-1">
              <h3 className="text-sm font-medium text-muted-foreground">{t("monitor.byProject")}</h3>
              <ul data-testid="monitor-by-project" className="space-y-1 text-sm">
                {data.by_project.map((p) => (
                  <li key={p.key} className="flex items-center justify-between gap-2">
                    <span className="truncate" data-tip={p.path ?? p.key}>
                      {p.label ?? p.key}
                    </span>
                    <span className="tabular-nums">
                      {formatValue(metric === "cost_usd" ? p.cost_usd : p.tokens)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </>
      )}

      {data.unpriced_models.length > 0 && (
        <p
          data-testid="monitor-unpriced"
          // amber-500 fails contrast on the light surface; darken for light,
          // keep the lighter step for dark (theme-aware, not a flat hex).
          className="text-xs text-amber-700 dark:text-amber-400"
        >
          {t("monitor.unpriced", { models: data.unpriced_models.join(", ") })}
        </p>
      )}
    </div>
  )
}
