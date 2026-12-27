import { apiFetch } from "@/lib/api"
import { getServerT } from "@/lib/i18n/server"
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
    return { policy: null, error: typeof body.detail === "string" ? body.detail : (await getServerT())("policy.invalidFile") }
  }
  if (!res.ok) throw new Error(`GET /api/investment-policy returned HTTP ${res.status}`)
  return { policy: (await res.json()) as InvestmentPolicy, error: null }
}

export const dynamic = "force-dynamic"

export default async function PortfolioPage() {
  const t = await getServerT()
  const config = await loadConfig()
  if (!config) {
    return (
      <div className="rounded-md border border-destructive/40 p-4 text-sm text-destructive">
        {t("config.missing")}
      </div>
    )
  }
  const policy = await loadPolicy()
  return (
    <div className="space-y-8">
      <div className="space-y-4">
        <header>
          <h2 className="text-xl font-semibold">{t("nav.portfolio")}</h2>
          <p className="text-sm text-muted-foreground">
            {t("portfolio.description")}
          </p>
        </header>
        <PortfolioForm initial={config} />
      </div>
      <div className="space-y-4" data-testid="investment-policy">
        <header>
          <h2 className="text-xl font-semibold">{t("policy.title")}</h2>
          <p className="text-sm text-muted-foreground">
            {t("policy.description")}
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
