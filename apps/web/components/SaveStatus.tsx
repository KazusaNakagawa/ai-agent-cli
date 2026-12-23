"use client"
import { useT } from "@/components/I18nProvider"

type Status = "idle" | "saving" | "saved" | "error"

export function SaveStatus({ status }: { status: Status }) {
  const t = useT()
  if (status === "idle") return null
  if (status === "saving")
    return (
      <span className="text-sm text-muted-foreground" data-testid="save-status">
        {t("save.saving")}
      </span>
    )
  if (status === "saved")
    return (
      <span
        className="text-sm text-green-600 dark:text-green-400"
        data-testid="save-status"
      >
        {t("save.saved")}
      </span>
    )
  return (
    <span className="text-sm text-destructive" data-testid="save-status">
      {t("save.failed")}
    </span>
  )
}

export type { Status as SaveStatusValue }
