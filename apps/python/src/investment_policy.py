"""The owner's investment decision rules: per-holding sell theses, FX levels
and allocation limits (#699).

Kept apart from ``briefing.json`` (system / watch-list config edited through
``/api/config``) and ``holdings.json`` (a brokerage snapshot that gets
rewritten), because these rules change on their own cadence and must not be
lost when either of those is regenerated.

The file is optional and edited by hand or from the Portfolio screen
(``/api/investment-policy``): when it is absent every consumer keeps
its previous behavior. A file that exists but is invalid fails loudly at load,
naming the offending field, like ``briefing.json`` does — a silently ignored
sell condition is worse than a failed run.
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from src import paths
from src.logger import get_logger
from src.prompt_safety import neutralize_user_text

logger = get_logger(__name__)

POLICY_FILENAME = "investment_policy.json"
# Lets the test suite point away from the developer's real file (conftest).
POLICY_PATH_ENV = "INVESTMENT_POLICY_PATH"
EXAMPLE_PATH = paths.EXAMPLE_CONFIG_DIR / f"{POLICY_FILENAME}.example"

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Share = Annotated[float, Field(ge=0, le=1)]
Level = Annotated[float, Field(gt=0)]


def policy_path() -> Path:
    """Where the policy file is read from; resolved per call so tests can redirect it."""
    raw = os.environ.get(POLICY_PATH_ENV, "").strip()
    return Path(raw).expanduser() if raw else paths.CONFIG_DIR / POLICY_FILENAME


def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()


class HoldingPolicy(BaseModel):
    """Why a name is held, and what would make that reason break."""

    model_config = ConfigDict(extra="forbid")

    ticker: NonBlank
    thesis: NonBlank
    sell_when: list[NonBlank] = Field(min_length=1)
    review_by: date | None = None


class FxPolicy(BaseModel):
    """Action levels for one pair, keyed by the same yfinance symbol as ``fx.pairs``."""

    model_config = ConfigDict(extra="forbid")

    symbol: NonBlank
    intervention_watch: Level | None = None
    usd_add_on_below: Level | None = None
    target_usd_share_max: Share | None = None

    @model_validator(mode="after")
    def _levels_ordered(self) -> FxPolicy:
        watch, add_on = self.intervention_watch, self.usd_add_on_below
        if watch is not None and add_on is not None and add_on >= watch:
            raise ValueError(
                f"usd_add_on_below ({add_on:g}) must be lower than intervention_watch ({watch:g})"
            )
        return self


class AllocationPolicy(BaseModel):
    """Allocation limits as shares of the whole portfolio; unset keeps the built-in value."""

    model_config = ConfigDict(extra="forbid")

    high_risk_bucket_max: Share | None = None
    single_high_risk_max: Share | None = None


class InvestmentPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    holdings: list[HoldingPolicy] = Field(default_factory=list)
    fx: FxPolicy | None = None
    allocation: AllocationPolicy | None = None

    @field_validator("holdings")
    @classmethod
    def _unique_tickers(cls, holdings: list[HoldingPolicy]) -> list[HoldingPolicy]:
        seen: set[str] = set()
        for holding in holdings:
            key = normalize_ticker(holding.ticker)
            if key in seen:
                raise ValueError(f"duplicate ticker {key!r}")
            seen.add(key)
        return holdings


class InvestmentPolicyError(ValueError):
    """The policy file exists but cannot be used; the message names the field."""


# Documents a block in the hand-edited file, as in holdings.json.example. Only
# this exact key is dropped, so a misspelt real key still fails validation.
COMMENT_KEY = "_comment"


def _strip_comments(value: object) -> object:
    if isinstance(value, dict):
        return {k: _strip_comments(v) for k, v in value.items() if k != COMMENT_KEY}
    if isinstance(value, list):
        return [_strip_comments(v) for v in value]
    return value


def load_policy(path: Path | None = None) -> InvestmentPolicy | None:
    """Return the parsed policy, or None when the file does not exist."""
    path = policy_path() if path is None else path
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise InvestmentPolicyError(f"{POLICY_FILENAME} is not valid JSON ({path}): {e}") from e
    try:
        return InvestmentPolicy.model_validate(_strip_comments(raw))
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"]) or "(root)"
        raise InvestmentPolicyError(
            f"{POLICY_FILENAME} validation failed at {loc}: {first['msg']}"
        ) from e


def match_holdings(
    policy: InvestmentPolicy, held: Iterable[str]
) -> list[tuple[str, HoldingPolicy]]:
    """Pair each held ticker with its policy entry, in held order.

    The held spelling (trimmed) is returned so prompts name the ticker the way
    the rest of the briefing does. A policy entry for a name that is no longer
    held is skipped with one warning — selling a name must not break the run.
    """
    by_key = {normalize_ticker(h.ticker): h for h in policy.holdings}
    matched: list[tuple[str, HoldingPolicy]] = []
    used: set[str] = set()
    for ticker in held:
        key = normalize_ticker(ticker)
        if key in by_key and key not in used:
            matched.append((ticker.strip(), by_key[key]))
            used.add(key)
    for key, holding in by_key.items():
        if key not in used and not any(normalize_ticker(t) == key for t in held):
            logger.warning(
                "%s: ticker %r is not held; its sell conditions are ignored",
                POLICY_FILENAME, holding.ticker,
            )
    return matched


def format_holdings_policy(
    policy: InvestmentPolicy | None, held: Iterable[str], today: date | None = None
) -> str:
    """Render the held names' theses as a prompt block, or "" when there are none.

    The block opens with a blank line because templates splice it directly
    after an existing line: an empty block then leaves the prompt byte-for-byte
    unchanged, which is what keeps the no-policy path identical.
    """
    if policy is None:
        return ""
    matched = match_holdings(policy, list(held))
    if not matched:
        return ""
    today = today or date.today()
    lines = [
        "",
        "",
        "## 保有理由と売却条件（本人が設定）",
        "各銘柄は「保有理由が崩れたか」で判断する。株価の下落だけを売却理由にしないこと。",
        "今日のニュースが下の売却条件に触れる場合は、その銘柄の示唆で該当する条件を名指しで書くこと。",
    ]
    for ticker, holding in matched:
        lines += [
            "",
            f"### {neutralize_user_text(ticker)}",
            f"- 保有理由: {neutralize_user_text(holding.thesis)}",
            "- 売却条件:",
        ]
        lines += [f"  - {neutralize_user_text(cond)}" for cond in holding.sell_when]
        if holding.review_by is not None:
            overdue = "（期限切れ。保有理由の見直しを促すこと）" if holding.review_by < today else ""
            lines.append(f"- 見直し期限: {holding.review_by.isoformat()}{overdue}")
    return "\n".join(lines)


def holdings_policy_block(held: Iterable[str], today: date | None = None) -> str:
    """Load the policy file and render the block for ``held``; "" without a file."""
    return format_holdings_policy(load_policy(), held, today)


def fx_level_verdict(fx: FxPolicy, rate: float) -> str | None:
    """State which configured level ``rate`` has reached, or None with no levels set.

    Levels are inclusive: sitting exactly on a level counts as reaching it.
    """
    watch, add_on = fx.intervention_watch, fx.usd_add_on_below
    if watch is None and add_on is None:
        return None
    if watch is not None and rate >= watch:
        return f"介入警戒ライン {watch:g} に到達（現在 {rate:.2f}）"
    if add_on is not None and rate <= add_on:
        return f"ドル買い増しライン {add_on:g} 以下に到達（現在 {rate:.2f}）"
    levels = []
    if watch is not None:
        levels.append(f"介入警戒 {watch:g}")
    if add_on is not None:
        levels.append(f"ドル買い増し {add_on:g}")
    return f"判断ライン未到達（{' / '.join(levels)}、現在 {rate:.2f}）"
