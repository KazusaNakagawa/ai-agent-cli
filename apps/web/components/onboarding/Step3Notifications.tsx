"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { SecretInput } from "@/components/ui/secret-input"
import { credentialError } from "@/lib/credentials"
import type { MessageKey } from "@/lib/i18n/messages/en"
import { WizardData } from "./Wizard"
import { WizardShell } from "./wizard-shell"

type Props = {
  data: WizardData
  setData: (updater: (prev: WizardData) => WizardData) => void
  onNext: () => void
  onBack: () => void
  step: 1 | 2 | 3 | 4
  onBusyChange?: (busy: boolean) => void
}

type Field = {
  name: string
  label: MessageKey
  hint?: MessageKey
}

const FIELDS: Field[] = [
  { name: "DISCORD_TOKEN", label: "cred.DISCORD_TOKEN" },
  { name: "CHANNEL_ID", label: "cred.CHANNEL_ID" },
  { name: "NOTION_API_KEY", label: "cred.NOTION_API_KEY" },
  { name: "NOTION_DATABASE_ID", label: "cred.NOTION_DATABASE_ID" },
]

export function Step3Notifications({
  data,
  onNext,
  onBack,
  step,
  onBusyChange,
}: Props) {
  const t = useT()
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(FIELDS.map((f) => [f.name, ""])),
  )
  // ANTHROPIC_API_KEY only shown when API auth mode is selected in Step 1.
  const showAnthropicKey = data.authMode === "api"
  const allFields: Field[] = showAnthropicKey
    ? [
        ...FIELDS,
        {
          name: "ANTHROPIC_API_KEY",
          label: "cred.ANTHROPIC_API_KEY",
          hint: "step3.anthropicHint",
        },
      ]
    : FIELDS

  const [busy, setBusy] = useState(false)

  // Lets the wizard hold back "Skip setup" while this step is saving.
  useEffect(() => {
    onBusyChange?.(busy)
  }, [busy, onBusyChange])
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      const writes = allFields
        .map((f) => [f.name, (values[f.name] ?? "").trim()] as const)
        .filter(([, v]) => v.length > 0)
      for (const [name, value] of writes) {
        const res = await fetch(
          `/api/credentials/${encodeURIComponent(name)}`,
          {
            method: "PUT",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ value }),
          },
        )
        if (!res.ok) {
          setError(await credentialError(res, `PUT /api/credentials/${name}`))
          return
        }
      }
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
      title={t("step3.title")}
      description={t("step3.description")}
      busy={busy}
      error={error}
      primaryLabel={t("common.next")}
      onPrimary={submit}
      onBack={onBack}
    >
      {allFields.map((f) => (
        <div key={f.name} className="space-y-1">
          <label htmlFor={`cred-${f.name}`} className="block text-sm font-medium">
            {t(f.label)}
          </label>
          <SecretInput
            id={`cred-${f.name}`}
            value={values[f.name] ?? ""}
            onChange={(e) =>
              setValues((prev) => ({ ...prev, [f.name]: e.target.value }))
            }
            data-testid={`cred-${f.name}`}
          />
          {f.hint && (
            <span className="text-xs text-muted-foreground">{t(f.hint)}</span>
          )}
        </div>
      ))}
    </WizardShell>
  )
}
