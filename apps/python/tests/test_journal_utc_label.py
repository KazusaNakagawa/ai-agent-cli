"""#634: the journal API says whether the server's clock is UTC, so the UI can
label times that would otherwise read as local."""
import time

import pytest

from src import journal_store

pytestmark = pytest.mark.usefixtures("isolated_state")


@pytest.fixture
def server_timezone(monkeypatch):
    def use(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield use
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def journal(tmp_path, monkeypatch):
    d = tmp_path / "journal"
    (d / ".trash").mkdir(parents=True)
    (d / "2026-11-28_141321.md").write_text("# Journal 2026-11-28\n\nnote", encoding="utf-8")
    monkeypatch.setattr(journal_store, "JOURNAL_DIR", d)
    return d


@pytest.mark.parametrize(
    ("zone", "expected"),
    # London is at offset zero in winter only: its times are local, not UTC.
    [("UTC", True), ("Asia/Tokyo", False), ("Europe/London", False)],
)
async def test_entries_say_whether_the_server_runs_in_utc(authed_client, journal, server_timezone, zone, expected):
    server_timezone(zone)
    for url in ("/api/journal", "/api/journal/trash"):
        if url.endswith("trash"):
            assert (await authed_client.delete("/api/journal/2026-11-28_141321")).status_code < 300
        response = await authed_client.get(url)
        assert response.status_code == 200
        assert [e["utc"] for e in response.json()["entries"]] == [expected]
