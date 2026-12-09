"""Every route that writes the "自分への示唆" section carries the policy (#699).

Four routes: BriefScript holdings call, Markdown main prompt, API spike and
local LLM insight. Each gets one test with a policy file and one without.
"""
import json
from unittest.mock import patch

import pytest

from src import investment_policy as ip
from src.config import BriefingConfig, GeopoliticalConfig, PortfolioConfig, WatchSector
from src.generator import briefing, briefing_api
from src.local_llm.briefing.prompts import build_section_insight_prompt

THESIS = "Government contract growth continues"
CONDITION = "Contract growth stalls for 2 quarters"
ORPHAN_THESIS = "Not held any more"


def _config():
    return BriefingConfig(
        portfolio=PortfolioConfig(tickers=["ACME", "BETA"], themes=["AI"]),
        geopolitical=GeopoliticalConfig(conflicts=[]),
        watch_sectors=[WatchSector(sector="Tech", tickers=["AAPL"])],
    )


@pytest.fixture
def policy_file(tmp_path, monkeypatch):
    path = tmp_path / "investment_policy.json"
    path.write_text(json.dumps({"holdings": [
        {"ticker": "acme", "thesis": THESIS, "sell_when": [CONDITION]},
        {"ticker": "GONE", "thesis": ORPHAN_THESIS, "sell_when": ["x"]},
    ]}), encoding="utf-8")
    monkeypatch.setenv(ip.POLICY_PATH_ENV, str(path))
    return path


def _assert_policy_in(prompt: str) -> None:
    assert THESIS in prompt
    assert CONDITION in prompt
    assert ORPHAN_THESIS not in prompt


def _assert_no_policy(prompt: str) -> None:
    assert "保有理由と売却条件" not in prompt


# --- 1. BriefScript holdings call -------------------------------------------


def _briefscript_holdings_prompt() -> str:
    captured = {}

    def fake(prompt, *args, **kwargs):
        captured["prompt"] = prompt
        raise briefing.BriefScriptError("stop")

    with patch.object(briefing, "_generate_validated", side_effect=fake):
        with pytest.raises(briefing.BriefScriptError):
            briefing.generate_holdings("ACME +1%", _config())
    return captured["prompt"]


class TestBriefScriptHoldings:
    def test_policy_injected(self, policy_file):
        _assert_policy_in(_briefscript_holdings_prompt())

    def test_no_policy_file(self):
        _assert_no_policy(_briefscript_holdings_prompt())


# --- 2. Markdown main prompt -------------------------------------------------


def _markdown_main_prompt() -> str:
    prompts = {}

    def fake_run(prompt, label, timeout, **kwargs):
        prompts[label] = prompt
        if label == "メイン分析":
            return "### 今日のサマリー（1文）\n\nok"
        return "### セクター動向\n\n#### Tech\nok"

    with patch("src.generator.briefing.run_claude", side_effect=fake_run):
        briefing.generate_briefing_document("ACME +1%", _config())
    return prompts["メイン分析"]


def _briefscript_main_prompt() -> str:
    prompts = []

    def fake_validated(prompt, label, *args, **kwargs):
        prompts.append((label, prompt))
        raise briefing.BriefScriptError("stop")

    def fake_run(prompt, label, timeout, **kwargs):
        return "### セクター動向\n\n#### Tech\nok"

    quotes = {"ACME": object()}
    with patch.object(briefing, "_generate_validated", side_effect=fake_validated), \
            patch("src.generator.briefing.run_claude", side_effect=fake_run), \
            patch.object(briefing, "generate_sectors_section", side_effect=RuntimeError("skip")):
        try:
            briefing.generate_briefing_document("ACME +1%", _config(), quotes=quotes)
        except Exception:
            pass
    return next(p for label, p in prompts if label == "メイン分析")


class TestMarkdownMain:
    def test_policy_injected(self, policy_file):
        _assert_policy_in(_markdown_main_prompt())

    def test_no_policy_file(self):
        _assert_no_policy(_markdown_main_prompt())

    def test_briefscript_main_prompt_leaves_it_to_the_holdings_call(self, policy_file):
        # The holdings call carries it in BriefScript mode; repeating it in the
        # main prompt would invite per-ticker commentary there (#511).
        _assert_no_policy(_briefscript_main_prompt())


# --- 3. API spike --------------------------------------------------------------


class _Client:
    def __init__(self):
        self.prompts = []
        outer = self

        class _Messages:
            def create(self, **kwargs):
                outer.prompts.append(kwargs["messages"][0]["content"])
                usage = type("U", (), {})()
                block = type("B", (), {"text": "body"})()
                return type("M", (), {"content": [block], "usage": usage})()

        self.messages = _Messages()


def _api_main_prompt() -> str:
    client = _Client()
    with patch.object(briefing_api, "fetch_stock_move_map", return_value={"ACME": "+1%"}), \
            patch.object(briefing_api, "_require_brave_key", return_value="k"), \
            patch.object(briefing_api, "BraveSearchClient"), \
            patch.object(briefing_api, "prefetch_briefing_context", return_value=None), \
            patch.object(briefing_api, "enrich_with_article_text", return_value=None), \
            patch.object(briefing_api, "build_context_block", return_value="CTX"), \
            patch.object(briefing_api, "log_section_usage"):
        briefing_api.run_briefing_api(_config(), client)
    return client.prompts[0]


class TestApiSpike:
    def test_policy_injected(self, policy_file):
        _assert_policy_in(_api_main_prompt())

    def test_no_policy_file(self):
        _assert_no_policy(_api_main_prompt())


# --- 4. Local LLM insight -----------------------------------------------------


class TestLocalInsight:
    def test_policy_injected(self, policy_file):
        prompt = build_section_insight_prompt(_config(), prior_text="P", today="2026-12-09")
        _assert_policy_in(prompt)

    def test_no_policy_file(self):
        prompt = build_section_insight_prompt(_config(), prior_text="P", today="2026-12-09")
        _assert_no_policy(prompt)


# --- invalid file fails the run instead of being ignored ----------------------


def test_invalid_policy_fails_loudly(tmp_path, monkeypatch):
    path = tmp_path / "investment_policy.json"
    path.write_text(json.dumps({"holdings": [{"ticker": "ACME"}]}), encoding="utf-8")
    monkeypatch.setenv(ip.POLICY_PATH_ENV, str(path))
    with pytest.raises(ip.InvestmentPolicyError, match=r"holdings\.0\.thesis"):
        build_section_insight_prompt(_config(), prior_text="P", today="2026-12-09")
