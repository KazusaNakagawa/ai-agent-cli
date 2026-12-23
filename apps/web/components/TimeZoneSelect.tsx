"use client"
import { useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { timeZoneOptions } from "@/lib/timezone"

type Props = { value: string; onChange: (value: string) => void; disabled?: boolean }

export function TimeZoneSelect({ value, onChange, disabled }: Props) {
  // The list depends on the browser, so it is filled in after hydration.
  const t = useT()
  const [options, setOptions] = useState<string[]>([])
  useEffect(() => setOptions(timeZoneOptions(value)), [value])

  return (
    <label className="block space-y-1">
      <span className="text-sm font-medium">{t("timezone.label")}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
      >
        <option value="">{t("timezone.system")}</option>
        {options.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </label>
  )
}
