"use client"

import { useT } from "@/components/I18nProvider"
import {
  fillDateGaps,
  MonitorDateEntry,
  MonitorMetric,
  monitorMetricValue,
} from "@/lib/monitor-types"
import { niceScale } from "@/lib/usage-types"

type Props = {
  byDate: MonitorDateEntry[]
  metric: MonitorMetric
  colorMap: Record<string, string>
}

const CHART_HEIGHT = 220
const Y_AXIS_WIDTH = 56

// Compact notation (1.5M, 20M) keeps large token counts inside the narrow
// y-axis gutter instead of truncating to ",000,000".
function formatTick(value: number): string {
  if (Math.abs(value) >= 10_000) {
    return new Intl.NumberFormat("en-US", {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value)
  }
  return Number(value.toFixed(4)).toLocaleString("en-US")
}

// Short, locale-agnostic tick label for the x-axis (e.g. "Jul 10").
function formatDateTick(isoDate: string): string {
  const d = new Date(`${isoDate}T00:00:00`)
  if (Number.isNaN(d.getTime())) return isoDate
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" })
}

// One tooltip per bar, listing every model that ran that day. Per-row dates
// would be redundant — the x-axis already carries the date — so the date is a
// single header line. Rows read top-of-stack first so the tooltip and the bar
// can be scanned in the same direction.
export function buildBarTooltip(
  day: MonitorDateEntry,
  metric: MonitorMetric,
  totalLabel = "Total",
): string {
  const rows = day.models
    .map((m) => ({ key: m.key, value: monitorMetricValue(m, metric) }))
    .filter((r) => r.value > 0)
    .reverse()
  const lines = [formatDateTick(day.date)]
  for (const row of rows) lines.push(`${row.key}: ${formatTick(row.value)}`)
  if (rows.length > 1) {
    const total = rows.reduce((sum, r) => sum + r.value, 0)
    lines.push(`${totalLabel}: ${formatTick(total)}`)
  }
  return lines.join("\n")
}

// Dependency-free stacked bar chart: one bar per day, one colored segment per
// model. Mirrors the axis/gridline styling of UsageBarChart, plus an x-axis
// date row so each bar can be identified at a glance.
export function MonitorStackedChart({ byDate, metric, colorMap }: Props) {
  const t = useT()
  if (byDate.length === 0) return null

  // Days with no activity are absent from the response; re-insert them as
  // empty bars so bar position tracks elapsed time rather than rank.
  const days = fillDateGaps(byDate)
  const dayTotals = days.map((d) =>
    d.models.reduce((sum, m) => sum + monitorMetricValue(m, metric), 0),
  )
  const { niceMax, ticks } = niceScale(Math.max(...dayTotals, 0))

  return (
    <div data-testid="monitor-stacked-chart" role="group" aria-label={t("monitor.dailyByModelLabel")} className="flex pt-6">
      <div
        aria-hidden
        className="relative shrink-0"
        style={{ height: CHART_HEIGHT, width: Y_AXIS_WIDTH }}
      >
        {ticks.map((t) => (
          <span
            key={t}
            className="absolute right-2 -translate-y-1/2 text-[11px] tabular-nums text-muted-foreground"
            style={{ bottom: `${(t / niceMax) * 100}%` }}
          >
            {formatTick(t)}
          </span>
        ))}
      </div>

      <div className="min-w-0 flex-1">
        <div className="relative border-b border-l border-border" style={{ height: CHART_HEIGHT }}>
          {ticks.map((t) =>
            t === 0 ? null : (
              <div
                key={t}
                aria-hidden
                className="pointer-events-none absolute inset-x-0 border-t border-muted-foreground/40"
                style={{ bottom: `${(t / niceMax) * 100}%` }}
              />
            ),
          )}

          <div className="absolute inset-0 flex items-end gap-1 px-1">
            {days.map((day, i) => (
              <div
                key={day.date}
                data-testid="monitor-stack-bar"
                // 2px row gap separates stacked segments so adjacent hues stay
                // distinguishable under color-vision deficiency.
                className="flex min-w-0 flex-1 flex-col-reverse gap-y-0.5 overflow-hidden rounded-t"
                style={{ height: `${(dayTotals[i] / niceMax) * 100}%` }}
                data-tip={buildBarTooltip(day, metric, t("chart.total"))}
              >
                {day.models.map((m) => {
                  const value = monitorMetricValue(m, metric)
                  const share = dayTotals[i] > 0 ? value / dayTotals[i] : 0
                  return (
                    <div
                      key={m.key}
                      data-testid="monitor-stack-segment"
                      data-model={m.key}
                      // Fills sit at 75% opacity so large blocks read softly on
                      // both themes; hover restores full strength as affordance.
                      className="opacity-75 transition-opacity hover:opacity-100"
                      style={{
                        height: `${share * 100}%`,
                        backgroundColor: colorMap[m.key],
                      }}
                    />
                  )
                })}
              </div>
            ))}
          </div>
        </div>

        {/* X-axis date labels, one per bar. Rotated 45° so labels don't
            collide when many bars are packed into a narrow chart (e.g. the
            "All time" range). Anchored top-right so the rotation reads back
            toward its bar instead of drifting into the next one. */}
        <div className="flex gap-1 px-1 pb-6 pt-2" aria-hidden>
          {days.map((day) => (
            <div key={day.date} className="min-w-0 flex-1">
              <span
                data-testid="monitor-stack-date-label"
                className="block origin-top-right -rotate-45 whitespace-nowrap text-right text-[10px] tabular-nums text-muted-foreground"
                data-tip={day.date}
              >
                {formatDateTick(day.date)}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
