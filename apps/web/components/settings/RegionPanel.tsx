"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { TimeZoneSelect } from "@/components/TimeZoneSelect"
import { fetchTimeZone, saveTimeZone } from "@/lib/timezone"

export function RegionPanel() {
  const t = useT()
  const [zone, setZone] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetchTimeZone()
      .then((s) => setZone(s.timezone ?? ""))
      .catch((e: Error) => setError(e.message))
  }, [])

  const change = async (next: string) => {
    setBusy(true)
    setError(null)
    try {
      await saveTimeZone(next)
      setZone(next)
    } catch (e) {
      setError(e instanceof Error ? e.message : t("common.networkError"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="max-w-md space-y-3">
      <p className="text-sm text-muted-foreground">
        {t("region.description")}
      </p>
      {zone !== null && <TimeZoneSelect value={zone} onChange={change} disabled={busy} />}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
