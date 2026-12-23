"use client"
import { useCallback, useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { rich } from "@/lib/i18n/rich"
import { markOnboarded } from "./onboardingApi"
import { WizardData } from "./Wizard"
import { WizardShell } from "./wizard-shell"

type Props = {
  data: WizardData
  setData: (updater: (prev: WizardData) => WizardData) => void
  onBack: () => void
  step: 1 | 2 | 3 | 4
  onBusyChange?: (busy: boolean) => void
}

type JobStatus = "idle" | "pending" | "running" | "done" | "failed"

const POLL_INTERVAL_MS = 1000
const POLL_TIMEOUT_MS = 30_000

export function Step4TestRun({ onBack, step, onBusyChange }: Props) {
  const t = useT()
  const [status, setStatus] = useState<JobStatus>("idle")
  const [jobId, setJobId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [completing, setCompleting] = useState(false)

  const finishOnboarding = useCallback(async () => {
    setCompleting(true)
    try {
      await markOnboarded()
    } catch (e) {
      setError(e instanceof Error ? e.message : t("common.networkError"))
      setCompleting(false)
    }
  }, [t])

  const runTest = useCallback(async () => {
    setError(null)
    setStatus("pending")
    setJobId(null)
    try {
      const res = await fetch("/api/run?dry_run=true", {
        method: "POST",
        cache: "no-store",
      })
      if (!res.ok) {
        const text = await res.text()
        setError(`POST /api/run failed (HTTP ${res.status}): ${text}`)
        setStatus("failed")
        return
      }
      const body = (await res.json()) as { job_id: string; status: JobStatus }
      setJobId(body.job_id)
      // Poll until the job leaves pending/running. The 30s ceiling is the
      // only stop condition; we don't track a cancelled flag because the
      // user can't navigate away mid-poll (Back is disabled while busy, and
      // so is the wizard's "Skip setup", via onBusyChange), and StrictMode
      // double-invoke of an effect-based flag was the source of an earlier
      // "loop never starts" bug.
      const startedAt = Date.now()
      while (true) {
        await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS))
        if (Date.now() - startedAt > POLL_TIMEOUT_MS) {
          setError(t("step4.timeout"))
          setStatus("failed")
          return
        }
        const pollRes = await fetch(`/api/run/${body.job_id}`, {
          cache: "no-store",
        })
        if (!pollRes.ok) {
          setError(`GET /api/run/${body.job_id} failed (HTTP ${pollRes.status})`)
          setStatus("failed")
          return
        }
        const detail = (await pollRes.json()) as {
          status: JobStatus
          error?: string | null
        }
        setStatus(detail.status)
        if (detail.status === "done") return
        if (detail.status === "failed") {
          setError(detail.error ?? t("step4.failedNoMessage"))
          return
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : t("common.networkError"))
      setStatus("failed")
    }
  }, [t])

  const isDone = status === "done"
  const isFailed = status === "failed"
  const busy = status === "pending" || status === "running" || completing

  // Lets the wizard hold back "Skip setup" while the test run is in flight.
  useEffect(() => {
    onBusyChange?.(busy)
  }, [busy, onBusyChange])

  let primaryLabel: string
  let primaryHandler: () => void
  if (isDone) {
    primaryLabel = t("step4.finish")
    primaryHandler = finishOnboarding
  } else if (busy) {
    primaryLabel = "..."
    primaryHandler = () => undefined
  } else if (isFailed) {
    primaryLabel = t("step4.retry")
    primaryHandler = () => void runTest()
  } else {
    primaryLabel = t("step4.runTest")
    primaryHandler = () => void runTest()
  }

  return (
    <WizardShell
      step={step}
      title={t("step4.title")}
      description={t("step4.description")}
      busy={busy}
      error={error}
      primaryLabel={primaryLabel}
      onPrimary={primaryHandler}
      onBack={isDone || completing ? undefined : onBack}
    >
      <div className="space-y-2 text-sm">
        <p>
          <span className="font-medium">{t("step4.status")}</span>{" "}
          <span data-testid="job-status">{status}</span>
        </p>
        {jobId && (
          <p className="text-xs text-muted-foreground">
            {t("step4.jobId")} <code className="font-mono">{jobId}</code>
          </p>
        )}
        {isDone && (
          <p className="text-sm">
            {rich(t("step4.allGood"), { finish: <strong>{t("step4.finish")}</strong> })}
          </p>
        )}
      </div>
    </WizardShell>
  )
}
