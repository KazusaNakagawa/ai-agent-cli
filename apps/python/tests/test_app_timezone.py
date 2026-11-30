"""User-selected time zone (#657)."""
from datetime import datetime, timezone

import pytest

from src import app_timezone, state as state_mod

_NOON_UTC = datetime(2026, 1, 1, 20, 0, tzinfo=timezone.utc).timestamp()


@pytest.fixture(autouse=True)
def restore_clock(monkeypatch, tmp_path):
    monkeypatch.setattr(state_mod, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setattr(app_timezone, "_ORIGINAL_TZ", "UTC")
    app_timezone.apply("")
    yield
    monkeypatch.undo()
    app_timezone.time.tzset()


def _local_date() -> str:
    return datetime.fromtimestamp(_NOON_UTC).strftime("%Y-%m-%d")


def test_a_saved_zone_changes_local_dates_and_empty_restores_them():
    app_timezone.apply("Asia/Tokyo")
    assert _local_date() == "2026-01-02"
    app_timezone.apply("")
    assert _local_date() == "2026-01-01"


def test_apply_saved_uses_the_state_file():
    state_mod.write_state(state_mod.State(timezone="Asia/Tokyo"))
    app_timezone.apply_saved()
    assert _local_date() == "2026-01-02"


def test_apply_saved_ignores_a_broken_state_file():
    state_mod.STATE_FILE.write_text("not json", encoding="utf-8")
    app_timezone.apply_saved()
    assert _local_date() == "2026-01-01"


@pytest.mark.parametrize("name", ["Mars/Olympus", "../etc/passwd", "/etc/localtime", "JST-9"])
def test_unknown_names_are_invalid(name):
    assert not app_timezone.is_valid(name)


async def test_put_state_saves_applies_and_clears_the_zone(authed_client):
    assert (await authed_client.get("/api/state")).json()["timezone"] is None

    response = await authed_client.put("/api/state", json={"timezone": "Asia/Tokyo"})
    assert response.status_code == 200
    assert response.json()["timezone"] == "Asia/Tokyo"
    assert _local_date() == "2026-01-02"

    # Another field must not touch the zone.
    await authed_client.put("/api/state", json={"onboarded": True})
    assert state_mod.read_state().timezone == "Asia/Tokyo"

    assert (await authed_client.put("/api/state", json={"timezone": ""})).json()["timezone"] == ""
    assert _local_date() == "2026-01-01"
    assert (await authed_client.put("/api/state", json={"timezone": None})).json()["timezone"] is None


async def test_put_state_rejects_an_unknown_zone(authed_client):
    response = await authed_client.put("/api/state", json={"timezone": "Mars/Olympus"})
    assert response.status_code == 422
    assert state_mod.read_state().timezone is None
