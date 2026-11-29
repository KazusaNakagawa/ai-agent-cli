import { describe, expect, it } from "vitest"

import { entryHeading } from "@/lib/journalTime"

describe("entryHeading (#634)", () => {
  const id = "2026-11-28_141321"

  it("labels the time when the server runs in UTC", () => {
    expect(entryHeading(id, { date: "2026-11-28", utc: true })).toBe("2026-11-28 14:13:21 (UTC)")
  })

  it("is unchanged for a server in another time zone", () => {
    expect(entryHeading(id, { date: "2026-11-28", utc: false })).toBe("2026-11-28 14:13:21")
    expect(entryHeading(id, { date: "2026-11-28" })).toBe("2026-11-28 14:13:21")
  })

  it("has no time or label for a legacy day id or before the list loads", () => {
    expect(entryHeading("2026-11-28", { date: "2026-11-28", utc: true })).toBe("2026-11-28")
    expect(entryHeading(id, undefined)).toBe(`${id} 14:13:21`)
  })
})
