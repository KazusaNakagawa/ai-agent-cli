import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { Wizard } from "@/components/onboarding/Wizard"
import { RegionPanel } from "@/components/settings/RegionPanel"
import { TimezoneSync } from "@/components/TimezoneSync"
import { browserTimeZone } from "@/lib/timezone"

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }))

describe("time zone", () => {
  const fetchMock = vi.fn()
  let state: { timezone: string | null; system_utc: boolean }

  const puts = () =>
    fetchMock.mock.calls
      .filter(([u, init]) => u === "/api/state" && init?.method === "PUT")
      .map(([, init]) => JSON.parse(init.body as string))

  beforeEach(() => {
    state = { timezone: null, system_utc: true }
    fetchMock.mockReset()
    fetchMock.mockImplementation(async () => Response.json(state))
    vi.stubGlobal("fetch", fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("saves the browser's zone once when unset on a UTC server", async () => {
    render(<TimezoneSync />)
    await waitFor(() => expect(puts()).toEqual([{ timezone: browserTimeZone() }]))
  })

  it.each([
    { timezone: null, system_utc: false },
    { timezone: "", system_utc: true },
    { timezone: "Europe/Paris", system_utc: true },
  ])("leaves $timezone alone (system_utc: $system_utc)", async (current) => {
    state = current
    render(<TimezoneSync />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(puts()).toEqual([])
  })

  it("saves the zone picked in Settings, including follow-the-system", async () => {
    state = { timezone: "Europe/Paris", system_utc: true }
    const user = userEvent.setup()
    render(<RegionPanel />)
    const select = await screen.findByRole("combobox", { name: "Time zone" })
    await waitFor(() => expect(select).toHaveValue("Europe/Paris"))

    await user.selectOptions(select, "Asia/Tokyo")
    await user.selectOptions(select, "")

    await waitFor(() => expect(puts()).toEqual([{ timezone: "Asia/Tokyo" }, { timezone: "" }]))
  })

  it("shows an error when saving fails", async () => {
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) =>
      init?.method === "PUT" ? new Response(null, { status: 422 }) : Response.json(state),
    )
    const user = userEvent.setup()
    render(<RegionPanel />)
    await screen.findByRole("option", { name: "Asia/Tokyo" })
    await user.selectOptions(await screen.findByRole("combobox", { name: "Time zone" }), "Asia/Tokyo")
    expect(await screen.findByRole("alert")).toHaveTextContent("422")
  })

  it("saves the zone chosen in the wizard's first step", async () => {
    const user = userEvent.setup()
    render(<Wizard />)
    const select = screen.getByRole("combobox", { name: "Time zone" })
    await waitFor(() => expect(select).toHaveValue(browserTimeZone()))
    await user.selectOptions(select, "Europe/Paris")
    await user.click(screen.getByTestId("wizard-primary"))

    await waitFor(() => expect(puts()).toEqual([{ timezone: "Europe/Paris" }]))
  })
})
