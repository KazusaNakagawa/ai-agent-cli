"use client"
import { CircleCheck, TriangleAlert } from "lucide-react"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { SessionExpiredCard } from "@/components/SessionExpiredCard"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { LoadingDots } from "@/components/ui/loading-dots"
import { useJobState } from "@/lib/jobStore"

function fmtTs(ts: string | null | undefined): string | null {
  if (!ts) return null
  try {
    return new Date(ts).toLocaleString()
  } catch {
    return ts
  }
}

export function RunForm() {
  const t = useT()
  const [dryRunChoice, setDryRunChoice] = useState(false)
  const {
    jobId,
    status,
    dryRun,
    startedAt,
    finishedAt,
    error,
    sessionExpired,
    isBackgrounded,
    startJob,
  } = useJobState()

  // Mirror the persisted job's dryRun into the checkbox after hydration so the
  // control reflects the restored job's mode. User toggles still flow through
  // setDryRunChoice and override the restored value.
  useEffect(() => {
    if (jobId) setDryRunChoice(Boolean(dryRun))
  }, [jobId, dryRun])

  const busy = isBackgrounded

  if (sessionExpired) {
    return <SessionExpiredCard />
  }

  const started = fmtTs(startedAt)
  const finished = fmtTs(finishedAt)

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-4 pt-6">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={dryRunChoice}
              onChange={(e) => setDryRunChoice(e.target.checked)}
              disabled={busy}
              data-testid="dry-run-checkbox"
            />
            <span>
              {t("run.dryRun")}
              <span className="ml-2 text-xs text-muted-foreground">
                {t("run.dryRunHint")}
              </span>
            </span>
          </label>
          <Button
            size="lg"
            onClick={() => void startJob({ dryRun: dryRunChoice })}
            disabled={busy}
            data-testid="run-button"
          >
            {busy ? t("run.running") : t("run.run")}
          </Button>
        </CardContent>
      </Card>

      {jobId && (
        <Card>
          <CardContent className="space-y-2 pt-6 text-sm">
            <p className="flex items-center gap-2">
              <span className="font-medium">{t("step4.status")}</span>
              <span data-testid="job-status">{status}</span>
              {(status === "pending" || status === "running") && (
                <LoadingDots label="" data-testid="job-running" />
              )}
              {status === "done" && <CircleCheck aria-hidden className="h-4 w-4 text-primary" />}
              {status === "failed" && (
                <TriangleAlert aria-hidden className="h-4 w-4 text-destructive" />
              )}
            </p>
            <p className="text-xs text-muted-foreground">
              {t("step4.jobId")} <code className="font-mono">{jobId}</code>
              {dryRun && (
                <span className="ml-2 rounded bg-muted px-1 py-0.5 text-[10px]">
                  dry_run
                </span>
              )}
            </p>
            {started && (
              <p>
                <span className="font-medium">{t("run.started")}</span> {started}
              </p>
            )}
            {finished && (
              <p data-testid="finished-at">
                <span className="font-medium">{t("run.finished")}</span> {finished}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {error && (
        <Card>
          <CardContent
            className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive"
            data-testid="run-error"
            role="alert"
          >
            {error}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
