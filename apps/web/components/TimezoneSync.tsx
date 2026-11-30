"use client"
import { useEffect } from "react"

import { browserTimeZone, fetchTimeZone, saveTimeZone } from "@/lib/timezone"

// A container's clock is UTC, which dates morning runs one day early. Until a
// zone is chosen, adopt the browser's (#657).
export function TimezoneSync() {
  useEffect(() => {
    fetchTimeZone()
      .then(async (s) => {
        if (s.timezone === null && s.system_utc) await saveTimeZone(browserTimeZone())
      })
      // Best effort: the next page load tries again.
      .catch(() => {})
  }, [])
  return null
}
