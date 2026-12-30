"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { TimeZoneSelect } from "@/components/TimeZoneSelect"
import type { MessageKey } from "@/lib/i18n/messages/en"
import { rich } from "@/lib/i18n/rich"
import { saveTimeZone } from "@/lib/timezone"
import { AuthMode, WizardData } from "./Wizard"
import { WizardShell } from "./wizard-shell"

type Props = {
  data: WizardData
  setData: (updater: (prev: WizardData) => WizardData) => void
  onNext: () => void
  step: 1 | 2 | 3 | 4
  onBusyChange?: (busy: boolean) => void
  rerun: boolean
  onSaveStart: () => void
}

const OPTIONS: { value: AuthMode; label: MessageKey; hint: MessageKey }[] = [
  {
    value: "cli",
    label: "authMode.cli.label",
    hint: "authMode.cli.hint",
  },
  {
    value: "api",
    label: "authMode.api.label",
    hint: "authMode.api.hintWizard",
  },
]

export function Step1AuthMode({
  data,
  setData,
  onNext,
  step,
  onBusyChange,
  rerun,
  onSaveStart,
}: Props) {
  const t = useT()
  const [busy, setBusy] = useState(false)

  // Lets the wizard hold back "Skip setup" while this step is saving.
  useEffect(() => {
    onBusyChange?.(busy)
  }, [busy, onBusyChange])
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    setBusy(true)
    setError(null)
    onSaveStart()
    try {
      const res = await fetch("/api/auth/mode", {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ auth_mode: data.authMode }),
      })
      if (!res.ok) {
        setError(t("step1.saveFailed", { status: res.status }))
        return
      }
      if (!rerun || data.timezonePicked) await saveTimeZone(data.timezone)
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
      title={t("step1.title")}
      description={t("step1.description")}
      busy={busy}
      error={error}
      primaryLabel={t("common.next")}
      onPrimary={submit}
    >
      <fieldset className="space-y-3">
        <legend className="sr-only">{t("authMode.legend")}</legend>
        {OPTIONS.map((opt) => (
          <label
            key={opt.value}
            className="flex cursor-pointer items-start gap-3 rounded-md border p-3 hover:bg-accent"
          >
            <input
              type="radio"
              name="auth-mode"
              value={opt.value}
              checked={data.authMode === opt.value}
              onChange={() =>
                setData((prev) => ({ ...prev, authMode: opt.value }))
              }
              className="mt-1"
            />
            <span className="flex flex-col">
              <span className="font-medium">{t(opt.label)}</span>
              <span className="text-xs text-muted-foreground">{t(opt.hint)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {data.authMode === "cli" && (
        <p className="text-xs text-muted-foreground">
          {rich(t("step1.loginFirst"), {
            command: <code className="font-mono">claude login</code>,
          })}
        </p>
      )}
      <TimeZoneSelect
        value={data.timezone}
        onChange={(timezone) => setData((prev) => ({ ...prev, timezone, timezonePicked: true }))}
      />
    </WizardShell>
  )
}
