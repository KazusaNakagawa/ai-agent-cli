import { apiFetch } from "@/lib/api"
import { BriefingConfig } from "@/lib/config-types"
import { InvestmentPolicy } from "@/lib/investment-policy-types"
import { InvestmentPolicyForm } from "@/components/screens/InvestmentPolicyForm"
import { PortfolioForm } from "@/components/screens/PortfolioForm"

async function loadConfig(): Promise<BriefingConfig | null> {
  const res = await apiFetch("/api/config")
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`GET /api/config returned HTTP ${res.status}`)
  return (await res.json()) as BriefingConfig
}

type PolicyLoad = { policy: InvestmentPolicy | null; error: string | null }

// A file that exists but fails validation answers 409 with the reason; the
// editor shows it and a save replaces the file.
async function loadPolicy(): Promise<PolicyLoad> {
  const res = await apiFetch("/api/investment-policy")
  if (res.status === 409) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown }
    return { policy: null, error: typeof body.detail === "string" ? body.detail : "investment_policy.json is invalid" }
  }
  if (!res.ok) throw new Error(`GET /api/investment-policy returned HTTP ${res.status}`)
  return { policy: (await res.json()) as InvestmentPolicy, error: null }
}

export const dynamic = "force-dynamic"

export default async function PortfolioPage() {
  const config = await loadConfig()
  if (!config) {
    return (
      <div className="rounded-md border border-destructive/40 p-4 text-sm text-destructive">
        briefing.json is missing. Open Config → Setup and re-run the setup wizard.
      </div>
    )
  }
  const policy = await loadPolicy()
  return (
    <div className="space-y-8">
      <div className="space-y-4">
        <header>
          <h2 className="text-xl font-semibold">Portfolio</h2>
          <p className="text-sm text-muted-foreground">
            Edit the tickers you want briefed and the themes Claude should anchor on.
          </p>
        </header>
        <PortfolioForm initial={config} />
      </div>
      <div className="space-y-4" data-testid="investment-policy">
        <header>
          <h2 className="text-xl font-semibold">Investment policy</h2>
          <p className="text-sm text-muted-foreground">
            Why you hold each name and what would make you sell, plus FX and allocation
            limits. Saved to investment_policy.json and used by the next briefing and
            bin/portfolio.sh. Optional: with no policy everything behaves as before.
          </p>
        </header>
        <InvestmentPolicyForm
          initial={policy.policy}
          loadError={policy.error}
          portfolioTickers={config.portfolio.tickers}
        />
      </div>
    </div>
  )
}
