"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { CredentialsForm } from "@/components/screens/CredentialsForm"
import { fetchCredentials } from "@/lib/credentials"

export function CredentialsPanel() {
  const t = useT()
  const [status, setStatus] = useState<Record<string, boolean> | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetchCredentials()
      .then(setStatus)
      .catch(() => setError(t("credPanel.loadFailed")))
  }, [t])

  if (error) return <p className="text-sm text-destructive">{error}</p>
  if (!status) return <p className="text-sm text-muted-foreground">{t("common.loading")}</p>
  return (
    <div className="space-y-4">
      <header>
        <h2 className="text-xl font-semibold">{t("settings.credentials")}</h2>
      </header>
      <CredentialsForm initial={status} />
    </div>
  )
}
