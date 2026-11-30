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

describe("re-running setup (#657 review)", () => {
  const fetchMock = vi.fn()
  const assignMock = vi.fn()
  let stateReply: () => Response
  let statePutReply: () => Response

  const putBodies = (url: string) =>
    fetchMock.mock.calls
      .filter(([u, init]) => u === url && init?.method === "PUT")
      .map(([, init]) => JSON.parse(init.body as string))

  beforeEach(() => {
    stateReply = () => Response.json({ timezone: null, system_utc: false })
    statePutReply = () => Response.json({})
    fetchMock.mockReset()
    assignMock.mockReset()
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === "/api/state") return init?.method === "PUT" ? statePutReply() : stateReply()
      if (url === "/api/auth/mode" && !init?.method) return Response.json({ auth_mode: "api" })
      if (url === "/api/config" && !init?.method) return new Response(null, { status: 404 })
      return Response.json({})
    })
    vi.stubGlobal("fetch", fetchMock)
    vi.stubGlobal("location", { ...window.location, assign: assignMock })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  const openRerun = async () => {
    const user = userEvent.setup()
    render(<Wizard rerun />)
    await screen.findByRole("option", { name: "Europe/Paris" })
    return user
  }

  it.each([
    ["unset", () => Response.json({ timezone: null, system_utc: false })],
    ["unreadable", () => new Response(null, { status: 500 })],
  ])("keeps an %s zone when the select is not touched", async (_name, reply) => {
    stateReply = reply
    const user = await openRerun()

    await user.click(screen.getByTestId("wizard-primary"))
    await screen.findByTestId("tickers-input")

    expect(putBodies("/api/state")).toEqual([])
  })

  it("saves a zone the user picks", async () => {
    const user = await openRerun()

    await user.selectOptions(screen.getByRole("combobox", { name: "Time zone" }), "Europe/Paris")
    await user.click(screen.getByTestId("wizard-primary"))
    await screen.findByTestId("tickers-input")

    expect(putBodies("/api/state")).toEqual([{ timezone: "Europe/Paris" }])
  })

  it("restores the auth mode on Cancel after saving the zone failed", async () => {
    statePutReply = () => new Response(null, { status: 500 })
    const user = await openRerun()
    await user.click(screen.getByRole("radio", { name: /Claude Pro/ }))
    await user.selectOptions(screen.getByRole("combobox", { name: "Time zone" }), "Europe/Paris")
    await user.click(screen.getByTestId("wizard-primary"))
    await screen.findByText(/PUT \/api\/state failed/)

    statePutReply = () => Response.json({})
    await user.click(screen.getByTestId("wizard-cancel-rerun"))

    await waitFor(() => expect(assignMock).toHaveBeenCalledWith("/portfolio"))
    expect(putBodies("/api/auth/mode")).toEqual([{ auth_mode: "cli" }, { auth_mode: "api" }])
    expect(putBodies("/api/state").at(-1)).toEqual({ timezone: null })
  })
})
