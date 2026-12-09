// Mirrors src/investment_policy.py (InvestmentPolicy) as served by
// GET /api/investment-policy. Optional keys may be absent or null.

export type HoldingPolicy = {
  ticker: string
  thesis: string
  sell_when: string[]
  review_by?: string | null
}

export type FxPolicy = {
  symbol: string
  intervention_watch?: number | null
  usd_add_on_below?: number | null
  target_usd_share_max?: number | null
}

export type AllocationPolicy = {
  high_risk_bucket_max?: number | null
  single_high_risk_max?: number | null
}

export type InvestmentPolicy = {
  holdings: HoldingPolicy[]
  fx: FxPolicy | null
  allocation: AllocationPolicy | null
}

export const FX_LEVEL_KEYS = [
  "intervention_watch",
  "usd_add_on_below",
  "target_usd_share_max",
] as const

export const ALLOCATION_KEYS = [
  "high_risk_bucket_max",
  "single_high_risk_max",
] as const
