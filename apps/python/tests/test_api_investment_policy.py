"""GET / PUT / DELETE /api/investment-policy (#702)."""
import json
import stat

import pytest

from src import investment_policy as ip

VALID = {
    "holdings": [
        {
            "ticker": "ACME",
            "thesis": "Contract growth continues",
            "sell_when": ["Growth stalls for 2 quarters"],
            "review_by": "2027-03-31",
        }
    ],
    "fx": {"symbol": "JPY=X", "intervention_watch": 160, "usd_add_on_below": 150},
    "allocation": {"high_risk_bucket_max": 0.15},
}


@pytest.fixture
def policy_path(tmp_path, monkeypatch):
    path = tmp_path / "investment_policy.json"
    monkeypatch.setenv(ip.POLICY_PATH_ENV, str(path))
    return path


async def test_get_without_file_returns_empty_policy(authed_client, policy_path):
    response = await authed_client.get("/api/investment-policy")
    assert response.status_code == 200
    assert response.json() == {"holdings": [], "fx": None, "allocation": None}
    assert not policy_path.exists()


async def test_get_strips_comments_from_hand_edited_file(authed_client, policy_path):
    policy_path.write_text(
        json.dumps({"_comment": "note", "holdings": [{**VALID["holdings"][0], "_comment": "x"}]}),
        encoding="utf-8",
    )
    response = await authed_client.get("/api/investment-policy")
    assert response.status_code == 200
    body = response.json()
    assert body["holdings"][0]["ticker"] == "ACME"
    assert body["holdings"][0]["review_by"] == "2027-03-31"
    assert "_comment" not in body


async def test_get_invalid_file_returns_409_naming_field(authed_client, policy_path):
    policy_path.write_text(json.dumps({"holdings": [{"ticker": "A"}]}), encoding="utf-8")
    response = await authed_client.get("/api/investment-policy")
    assert response.status_code == 409
    assert "holdings.0.thesis" in response.json()["detail"]


async def test_requires_bearer(async_client, policy_path):
    assert (await async_client.get("/api/investment-policy")).status_code == 401
    assert (await async_client.put("/api/investment-policy", json=VALID)).status_code == 401
    assert (await async_client.delete("/api/investment-policy")).status_code == 401


async def test_put_creates_owner_only_file_readable_by_load_policy(authed_client, policy_path):
    response = await authed_client.put("/api/investment-policy", json=VALID)
    assert response.status_code == 200
    assert stat.S_IMODE(policy_path.stat().st_mode) == 0o600
    loaded = ip.load_policy()
    assert loaded is not None
    assert loaded.holdings[0].sell_when == ["Growth stalls for 2 quarters"]
    assert loaded.fx is not None and loaded.fx.usd_add_on_below == 150
    # Unset optional keys are left out so the file stays hand-editable.
    saved = json.loads(policy_path.read_text(encoding="utf-8"))
    assert "target_usd_share_max" not in saved["fx"]


async def test_put_tightens_existing_loose_file(authed_client, policy_path):
    policy_path.write_text("{}", encoding="utf-8")
    policy_path.chmod(0o644)
    assert (await authed_client.put("/api/investment-policy", json=VALID)).status_code == 200
    assert stat.S_IMODE(policy_path.stat().st_mode) == 0o600


async def test_put_empty_policy_is_accepted(authed_client, policy_path):
    response = await authed_client.put("/api/investment-policy", json={"holdings": []})
    assert response.status_code == 200
    assert ip.load_policy() == ip.InvestmentPolicy()


@pytest.mark.parametrize(
    ("payload", "loc"),
    [
        ({"holdings": [{**VALID["holdings"][0], "sell_when": []}]}, ["body", "holdings", 0, "sell_when"]),
        ({"holdings": [{**VALID["holdings"][0], "thesis": "  "}]}, ["body", "holdings", 0, "thesis"]),
        ({"holdings": [VALID["holdings"][0], {**VALID["holdings"][0], "ticker": " acme "}]}, ["body", "holdings"]),
        ({"fx": {"symbol": "JPY=X", "intervention_watch": 150, "usd_add_on_below": 150}}, ["body", "fx"]),
        ({"allocation": {"single_high_risk_max": 1.01}}, ["body", "allocation", "single_high_risk_max"]),
        ({"holdings": [], "unknown": 1}, ["body", "unknown"]),
    ],
)
async def test_put_invalid_returns_field_and_leaves_file(authed_client, policy_path, payload, loc):
    original = json.dumps(VALID)
    policy_path.write_text(original, encoding="utf-8")
    response = await authed_client.put("/api/investment-policy", json=payload)
    assert response.status_code == 422
    assert loc in [err["loc"] for err in response.json()["detail"]]
    assert policy_path.read_text(encoding="utf-8") == original


async def test_put_allocation_share_boundaries(authed_client, policy_path):
    payload = {"allocation": {"high_risk_bucket_max": 0, "single_high_risk_max": 1}}
    assert (await authed_client.put("/api/investment-policy", json=payload)).status_code == 200


async def test_delete_removes_file(authed_client, policy_path):
    policy_path.write_text(json.dumps(VALID), encoding="utf-8")
    response = await authed_client.delete("/api/investment-policy")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert not policy_path.exists()
    assert ip.load_policy() is None


async def test_delete_without_file_is_noop(authed_client, policy_path):
    response = await authed_client.delete("/api/investment-policy")
    assert response.status_code == 200
    assert response.json() == {"deleted": False}
