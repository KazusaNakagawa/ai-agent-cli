"""Markdown rendering, including the allocation-rule verdicts.

Reads a ``Snapshot`` and returns text; it never fetches or computes valuations.
"""
from __future__ import annotations

from src.config import get_fx_scenario_rates
from src.investment_policy import InvestmentPolicy, fx_level_verdict

from .models import (
    HIGH_RISK_BUCKET,
    INDEX_BUCKET,
    Snapshot,
    Valued,
    bucket_label,
)
from .valuation import FX_SYMBOL

# Yen-strengthening levels to price the portfolio against, used when
# briefing.json is absent or has no fx.scenario_rates.
FX_SCENARIOS = (150, 140, 130)


def fx_scenarios() -> tuple[float, ...]:
    """Scenario rates, preferring briefing.json so the two surfaces can't drift.

    The snapshot must keep working without briefing.json (it is optional), and
    a hand-edited section can hold a zero or a negative rate that would render
    a nonsense scenario — so unusable values are dropped and, if nothing
    usable remains, ``FX_SCENARIOS`` is used.
    """
    configured = tuple(
        float(rate)
        for rate in get_fx_scenario_rates()
        if isinstance(rate, (int, float)) and not isinstance(rate, bool) and rate > 0
    )
    return configured or FX_SCENARIOS


# Allocation guidelines from the 2026-08-04 analyses, checked automatically so a
# snapshot answers "am I inside my own rules" without re-deriving them.
HIGH_RISK_BUCKET_MAX = 0.15  # the high-risk sleeve as a whole
SINGLE_HIGH_RISK_MAX = 0.05  # any single high-risk name
SINGLE_NAME_MAX = 0.15  # any single stock, above which adding deepens concentration


def _yen(value: float | None) -> str:
    return "—" if value is None else f"{value:,.0f}"


def _yen_symbol(value: float | None) -> str:
    """Yen with its symbol, or a bare em dash — never a symbol with no number."""
    return "—" if value is None else f"¥{value:,.0f}"


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def _money(value: float | None, currency: str) -> str:
    if value is None:
        return "—"
    return f"{'¥' if currency == 'JPY' else '$'}{value:,.2f}"


def _price_cell(v: Valued) -> str:
    if v.estimated and v.position.proxy:
        # The base date belongs here too: the older the statement, the more
        # tracking error the estimate has accumulated.
        proxy = v.position.proxy.ticker
        if v.position.manual_as_of:
            return f"推定（{v.position.manual_as_of}基準・{proxy}連動）"
        return f"推定（{proxy}連動）"
    if v.is_manual:
        return f"手入力（{v.position.manual_as_of}）" if v.position.manual_as_of else "手入力"
    if v.price is None:
        return v.error or "—"
    return _money(v.price, v.currency)


def _render_header(s: Snapshot) -> list[str]:
    lines = [
        f"# ポートフォリオ・スナップショット {s.holdings.as_of}",
        "",
        f"- USD/JPY **{s.fx:,.2f}**（{'指定値' if s.fx_is_override else 'yfinance 直近値'}）",
        f"- 株式評価額 **{_yen_symbol(s.equity_jpy)}** ／ 現金 **{_yen_symbol(s.cash_jpy)}**"
        f" ／ 総資産 **{_yen_symbol(s.total_jpy)}**",
    ]
    if s.unvalued_tickers:
        lines.append(
            f"- ⚠️ 株数または現在値が取れず集計に含めていない銘柄: {', '.join(s.unvalued_tickers)}"
        )
    estimated = [v for v in s.valued if v.estimated]
    if estimated:
        proxies = ", ".join(
            sorted({f"{v.position.ticker}→{v.position.proxy.ticker}" for v in estimated})
        )
        lines.append(
            f"- 「推定」の行は基準日の評価額をベンチマークと為替の変化で更新した概算（{proxies}）"
        )
    if any(v.is_manual and not v.estimated for v in s.valued) and s.holdings.source:
        lines.append(f"- ⚠️ 「手入力」の行は holdings.json 記載時点の評価額。出典: {s.holdings.source}")
    return lines


def _render_positions(s: Snapshot) -> list[str]:
    lines = [
        "",
        "## 保有一覧",
        "",
        "| 銘柄 | 口座 | 区分 | 株数 | 取得単価 | 現在値 | 評価額(円) | 損益率 | 比率 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    # Unvalued rows sort last; a genuine 0 keeps its place above them.
    for v in sorted(
        s.valued, key=lambda x: (x.value_jpy is not None, x.value_jpy or 0), reverse=True
    ):
        p = v.position
        label = p.ticker + (f"<br>{p.name}" if p.name else "")
        lines.append(
            f"| {label} | {p.account} | {bucket_label(p.bucket)} "
            f"| {f'{p.shares:g}' if p.shares else '—'} | {_money(p.avg_cost, v.currency)} "
            f"| {_price_cell(v)} | {_yen(v.value_jpy)} | {_pct(v.pnl_pct)} "
            f"| {_pct(s.weight(v.value_jpy))} |"
        )
    lines.append(
        f"| **現金** | - | - | - | - | - | {_yen(s.cash_jpy)} | — | {_pct(s.weight(s.cash_jpy))} |"
    )
    return lines


def _render_ticker_totals(s: Snapshot) -> list[str]:
    """Only names held in more than one account; the rest are readable above."""
    split = {t: v for t, v in s.by_ticker().items() if s.account_count(t) > 1}
    if not split:
        return []
    lines = [
        "",
        "## 口座をまたぐ銘柄の合計",
        "",
        "| 銘柄 | 評価額(円) | 比率 |",
        "|---|---:|---:|",
    ]
    for ticker, value in sorted(split.items(), key=lambda kv: kv[1], reverse=True):
        lines.append(f"| {ticker} | {_yen(value)} | {_pct(s.weight(value))} |")
    return lines


def _render_fx_exposure(s: Snapshot) -> list[str]:
    """Look-through, not listing currency: a yen-quoted world index still moves
    with the yen, and that is what the scenarios below have to price."""
    foreign = s.foreign_jpy
    domestic = s.total_jpy - foreign
    lines = [
        "",
        "## 通貨エクスポージャー（ルックスルー）",
        "",
        "| 区分 | 評価額(円) | 比率 |",
        "|---|---:|---:|",
        f"| 外貨建て（主に USD） | {_yen(foreign)} | {_pct(s.weight(foreign))} |",
        f"| 円建て | {_yen(domestic)} | {_pct(s.weight(domestic))} |",
        "",
    ]
    # s.fx can be anything --fx was given; a non-positive rate makes the ratio
    # below meaningless (and divides by zero at 0), so say so instead.
    if s.total_jpy and s.fx > 0:
        for rate in fx_scenarios():
            impact = foreign * (rate / s.fx - 1) / s.total_jpy * 100
            lines.append(
                f"- USD/JPY **{rate:g}** まで円高が進んだ場合の総資産インパクト: **{impact:.1f}%**"
            )
    elif s.total_jpy:
        lines.append("- USD/JPY が不正なため円高シナリオを計算できません。")
    return lines


def _render_buckets(s: Snapshot) -> list[str]:
    lines = ["", "## 区分別の集中度", "", "| 区分 | 評価額(円) | 比率 |", "|---|---:|---:|"]
    for bucket, value in sorted(s.by_bucket().items(), key=lambda kv: kv[1], reverse=True):
        lines.append(f"| {bucket_label(bucket)} | {_yen(value)} | {_pct(s.weight(value))} |")
    return lines


def _allocation_limits(policy: InvestmentPolicy | None) -> tuple[float, float]:
    """(high-risk sleeve max, single high-risk name max), per key from the policy."""
    alloc = policy.allocation if policy else None
    bucket_max = alloc.high_risk_bucket_max if alloc else None
    single_max = alloc.single_high_risk_max if alloc else None
    return (
        HIGH_RISK_BUCKET_MAX if bucket_max is None else bucket_max,
        SINGLE_HIGH_RISK_MAX if single_max is None else single_max,
    )


def _render_fx_policy(s: Snapshot, policy: InvestmentPolicy | None) -> list[str]:
    """The owner's FX levels and USD-share ceiling, judged on this snapshot (#699)."""
    fx = policy.fx if policy else None
    if fx is None:
        return []
    lines = []
    if fx.intervention_watch is not None or fx.usd_add_on_below is not None:
        if fx.symbol == FX_SYMBOL:
            lines.append(f"- USD/JPY {fx_level_verdict(fx, s.fx)}")
        else:
            # The snapshot only knows USD/JPY; judging another pair's levels
            # against it would print a confident, meaningless verdict.
            lines.append(
                f"- 為替の判断ライン: fx.symbol {fx.symbol} はスナップショットの USD/JPY "
                f"({FX_SYMBOL}) と異なるため判定しません"
            )
    if fx.target_usd_share_max is not None:
        # s.weight() returns a percentage (0-100); the config stores a 0-1 share.
        share_pct = s.weight(s.foreign_jpy) or 0
        max_pct = fx.target_usd_share_max * 100
        lines.append(
            f"- 外貨比率 **{share_pct:.1f}%**（目標上限 {max_pct:.0f}% 以内）"
            f" → {'OK' if share_pct <= max_pct else '超過'}"
        )
    return lines


def _render_rules(s: Snapshot, policy: InvestmentPolicy | None = None) -> list[str]:
    """Pass/fail against the allocation rules earlier analyses set.

    Limits come from investment_policy.json when it sets them (#699), else the
    built-in constants, so a snapshot without the file reads as before.
    """
    lines = ["", "## ルール判定", ""]
    if not s.total_jpy:
        return lines + ["- 株数が未入力のため判定できません。holdings.json を埋めてください。"]

    bucket_max, single_max = _allocation_limits(policy)
    buckets = s.by_bucket()
    high_risk = s.weight(buckets.get(HIGH_RISK_BUCKET, 0)) or 0
    lines.append(
        f"- 高リスク枠 **{high_risk:.1f}%**（ガイド {bucket_max:.0%} 以内）"
        f" → {'OK' if high_risk <= bucket_max * 100 else '超過'}"
    )
    for v in s.valued:
        if v.position.bucket == HIGH_RISK_BUCKET and v.value_jpy is not None:
            w = s.weight(v.value_jpy) or 0
            lines.append(
                f"  - {v.position.ticker} {w:.1f}%（1銘柄 {single_max:.0%} 以内）"
                f" → {'OK' if w <= single_max * 100 else '超過'}"
            )
    lines += _render_fx_policy(s, policy)

    # Single-name concentration, summed across accounts. Index funds are
    # diversified by construction, so the rule applies to individual names only.
    index_tickers = {
        v.position.ticker for v in s.valued if v.position.bucket == INDEX_BUCKET
    }
    for ticker, value in sorted(s.by_ticker().items(), key=lambda kv: kv[1], reverse=True):
        if ticker in index_tickers:
            continue
        w = s.weight(value) or 0
        if w >= SINGLE_NAME_MAX * 100:
            lines.append(
                f"- {ticker} 比率 **{w:.1f}%**（単一銘柄 {SINGLE_NAME_MAX:.0%} 超）"
                " → 買い増しは集中を深める。見送り・比率維持が既定"
            )

    for bucket in (b for b in buckets if b not in (INDEX_BUCKET, HIGH_RISK_BUCKET)):
        w = s.weight(buckets[bucket]) or 0
        if w >= SINGLE_NAME_MAX * 100:
            lines.append(f"- {bucket_label(bucket)} 1テーマへの集中 **{w:.1f}%** → 同時に下げる部分の大きさ")

    if s.holdings.nisa_growth_remaining_jpy:
        lines.append(
            f"- NISA成長投資枠 残 **{_yen_symbol(s.holdings.nisa_growth_remaining_jpy)}**"
            "（配当のある円建て・長期保有向け）"
        )
    lines.append(f"- 現金余力 **{_yen_symbol(s.cash_jpy)}** → 分割エントリー何回分かの原資")
    return lines


def render_snapshot(s: Snapshot, policy: InvestmentPolicy | None = None) -> str:
    sections = (
        _render_header(s)
        + _render_positions(s)
        + _render_ticker_totals(s)
        + _render_fx_exposure(s)
        + _render_buckets(s)
        + _render_rules(s, policy)
        + ["", "---", "", "※ 価格は yfinance の直近値。取得単価・現金は holdings.json の入力値。"]
    )
    return "\n".join(sections) + "\n"
