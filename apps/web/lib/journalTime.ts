/** Extract HH:MM:SS from an entry id (YYYY-MM-DD_HHMMSS), or null for legacy day ids. */
function entryTime(id: string): string | null {
  const m = id.match(/^\d{4}-\d{2}-\d{2}_(\d{2})(\d{2})(\d{2})/)
  return m ? `${m[1]}:${m[2]}:${m[3]}` : null
}

/**
 * Date and time shown above an entry. Ids carry the server's local time with no
 * zone, so a UTC server (the Docker setup) is labelled; otherwise the time
 * would read as the reader's own (#634).
 */
export function entryHeading(id: string, meta: { date: string; utc?: boolean } | undefined): string {
  const date = meta?.date ?? id
  const time = entryTime(id)
  if (!time) return date
  return `${date} ${time}${meta?.utc ? " (UTC)" : ""}`
}
