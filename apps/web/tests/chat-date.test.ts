import { describe, expect, it } from "vitest"

import { chatTargetDate } from "@/lib/chatDate"

const file = (name: string, type: string, date: string) => ({ name, type, date, size: 1 })
const weekly = file("weekly-summary_2026-08-02.md", "weekly-summary", "2026-08-02")
const newest = file("briefing_2026-08-01.md", "briefing", "2026-08-01")
const older = file("briefing_2026-07-31.md", "briefing", "2026-07-31")
const numbered = file("briefing_2026-08-03-001.md", "briefing", "2026-08-03")

describe("chatTargetDate (#635)", () => {
  it("uses the selected daily briefing", () => {
    expect(chatTargetDate(older, [newest, older])).toBe("2026-07-31")
  })

  it("falls back to the newest daily briefing for another document", () => {
    expect(chatTargetDate(weekly, [weekly, newest, older])).toBe("2026-08-01")
    // The chat API only reads briefing_<date>.md.
    expect(chatTargetDate(numbered, [numbered, newest])).toBe("2026-08-01")
    expect(chatTargetDate(null, [newest])).toBe("2026-08-01")
  })

  it("is undefined while the list is loading or has no daily briefing", () => {
    expect(chatTargetDate(null, null)).toBeUndefined()
    expect(chatTargetDate(weekly, [weekly])).toBeUndefined()
  })
})
