import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { InvestmentPolicyForm } from "@/components/screens/InvestmentPolicyForm"
import { InvestmentPolicy } from "@/lib/investment-policy-types"

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
}))

const policy: InvestmentPolicy = {
  holdings: [
    {
      ticker: "ACME",
      thesis: "Contract growth continues",
      sell_when: ["Growth stalls", "Margin collapses"],
      review_by: "2026-12-01",
    },
    { ticker: "GONE", thesis: "Old idea", sell_when: ["x"], review_by: null },
  ],
  fx: { symbol: "JPY=X", intervention_watch: 160, usd_add_on_below: 150 },
  allocation: { high_risk_bucket_max: 0.15 },
}

describe("InvestmentPolicyForm", () => {
  const fetchMock = vi.fn()
  beforeEach(() => {
    fetchMock.mockReset()
    fetchMock.mockImplementation(async () => Response.json({}))
    vi.stubGlobal("fetch", fetchMock)
  })
  afterEach(() => vi.unstubAllGlobals())

  const renderForm = (initial: InvestmentPolicy | null = policy, loadError: string | null = null) =>
    render(
      <InvestmentPolicyForm
        initial={initial}
        loadError={loadError}
        portfolioTickers={["acme", "BETA"]}
        today="2026-12-09"
      />,
    )

  const lastBody = () => JSON.parse(fetchMock.mock.calls.at(-1)![1].body as string)

  it("flags a ticker that is not in the portfolio and an overdue review date", () => {
    renderForm()
    expect(screen.getByTestId("policy-not-held-1")).toBeInTheDocument()
    expect(screen.queryByTestId("policy-not-held-0")).not.toBeInTheDocument()
    expect(screen.getByTestId("policy-overdue-0")).toBeInTheDocument()
    expect(screen.queryByTestId("policy-overdue-1")).not.toBeInTheDocument()
  })

  it("does not flag a review date that is today", () => {
    renderForm({ holdings: [{ ...policy.holdings[0], review_by: "2026-12-09" }], fx: null, allocation: null })
    expect(screen.queryByTestId("policy-overdue-0")).not.toBeInTheDocument()
  })

  it("saves edits as the API's JSON shape, dropping blank lines and empty sections", async () => {
    const user = userEvent.setup()
    renderForm({ holdings: [], fx: null, allocation: null })
    await user.click(screen.getByTestId("policy-add-holding"))
    await user.type(screen.getByTestId("policy-ticker-0"), "beta")
    await user.type(screen.getByTestId("policy-thesis-0"), "Moat holds")
    await user.type(screen.getByTestId("policy-sell-when-0"), "Moat breaks{Enter}{Enter}  ")
    await user.click(screen.getByTestId("policy-save"))

    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(fetchMock.mock.calls[0][0]).toBe("/api/investment-policy")
    expect(fetchMock.mock.calls[0][1].method).toBe("PUT")
    expect(lastBody()).toEqual({
      holdings: [{ ticker: "BETA", thesis: "Moat holds", sell_when: ["Moat breaks"], review_by: null }],
      fx: null,
      allocation: null,
    })
    expect(await screen.findByTestId("save-status")).toHaveTextContent("Saved")
  })

  it("sends numeric FX and allocation levels as numbers", async () => {
    const user = userEvent.setup()
    renderForm()
    const share = screen.getByTestId("policy-fx-target_usd_share_max")
    await user.type(share, "0.9")
    await user.clear(screen.getByTestId("policy-alloc-high_risk_bucket_max"))
    await user.click(screen.getByTestId("policy-save"))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(lastBody().fx).toEqual({
      symbol: "JPY=X",
      intervention_watch: 160,
      usd_add_on_below: 150,
      target_usd_share_max: 0.9,
    })
    expect(lastBody().allocation).toBeNull()
  })

  it("shows server validation errors next to the offending field", async () => {
    const user = userEvent.setup()
    fetchMock.mockImplementation(async () =>
      Response.json(
        {
          detail: [
            { type: "too_short", loc: ["body", "holdings", 0, "sell_when"], msg: "List should have at least 1 item" },
            { type: "value_error", loc: ["body", "fx"], msg: "Value error, usd_add_on_below must be lower" },
            { type: "less_than_equal", loc: ["body", "allocation", "single_high_risk_max"], msg: "Input should be <= 1" },
          ],
        },
        { status: 422 },
      ),
    )
    renderForm()
    await user.click(screen.getByTestId("policy-save"))
    expect(await screen.findByTestId("policy-sell-when-error-0")).toHaveTextContent("at least 1 item")
    expect(screen.getByTestId("policy-fx-error")).toHaveTextContent("must be lower")
    expect(screen.getByTestId("policy-alloc-single_high_risk_max-error")).toHaveTextContent("<= 1")
    expect(screen.getByTestId("save-status")).toHaveTextContent("Save failed")
  })

  it("reports a non-validation failure as a generic error", async () => {
    const user = userEvent.setup()
    fetchMock.mockImplementation(async () => new Response(null, { status: 500 }))
    renderForm()
    await user.click(screen.getByTestId("policy-save"))
    expect(await screen.findByTestId("policy-generic-error")).toHaveTextContent("HTTP 500")
  })

  it("clears the policy file only after a second confirming click", async () => {
    const user = userEvent.setup()
    renderForm()
    await user.click(screen.getByTestId("policy-clear"))
    expect(fetchMock).not.toHaveBeenCalled()
    await user.click(screen.getByTestId("policy-clear"))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(fetchMock.mock.calls[0][1].method).toBe("DELETE")
    await waitFor(() => expect(screen.queryByTestId("policy-ticker-0")).not.toBeInTheDocument())
  })

  it("shows why an existing file could not be loaded", () => {
    renderForm(null, "investment_policy.json validation failed at holdings.0.thesis: Field required")
    expect(screen.getByTestId("policy-load-error")).toHaveTextContent("holdings.0.thesis")
  })
})
