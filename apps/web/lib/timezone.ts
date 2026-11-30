export type TimeZoneState = {
  // null: never chosen. "": follow the server's clock. Otherwise an IANA name.
  timezone: string | null
  system_utc: boolean
}

export const browserTimeZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone

// supportedValuesOf leaves out "UTC" and may not list a saved or legacy name.
export function timeZoneOptions(...extra: string[]): string[] {
  const names = new Set([...Intl.supportedValuesOf("timeZone"), "UTC", ...extra.filter(Boolean)])
  return [...names].sort()
}

export async function fetchTimeZone(): Promise<TimeZoneState> {
  const res = await fetch("/api/state", { cache: "no-store" })
  if (!res.ok) throw new Error(`GET /api/state failed (HTTP ${res.status})`)
  return (await res.json()) as TimeZoneState
}

export async function saveTimeZone(timezone: string | null): Promise<void> {
  const res = await fetch("/api/state", {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ timezone }),
  })
  if (!res.ok) throw new Error(`PUT /api/state failed (HTTP ${res.status})`)
}
