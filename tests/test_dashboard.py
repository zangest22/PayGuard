"""Headless test of the Streamlit dashboard against a live API with simulated traffic."""
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402
import uvicorn  # noqa: E402

from payguard.api import create_app  # noqa: E402
from payguard.demo_feed import feed  # noqa: E402
from payguard.manage import create_key  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    url = f"sqlite:///{tmp_path_factory.mktemp('db') / 'dash.db'}"
    provider, analyst = create_key(url, "feed", "provider"), create_key(url, "analyst1", "analyst")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(database_url=url, rate_limit_per_min=100000),
                                           host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    feed(base, provider, seed=2, progress=False, n_accounts=40, days=8, n_sim_swap=3, n_rapid=2, n_mule_bursts=2,
         n_reversal=3, n_fanout=1)
    yield base, analyst, provider
    server.should_exit = True
    thread.join(timeout=5)


def run_app(monkeypatch, base, analyst, provider):
    monkeypatch.setenv("PAYGUARD_API", base)
    monkeypatch.setenv("PAYGUARD_ANALYST_KEY", analyst)
    monkeypatch.setenv("PAYGUARD_PROVIDER_KEY", provider)
    return AppTest.from_file(APP, default_timeout=60).run()


def test_dashboard_renders_all_tabs_without_errors(live, monkeypatch):
    at = run_app(monkeypatch, *live)
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Overview", "Flagged transactions", "Cases", "Mule suspects", "Alert simulator"]
    labels = [m.label for m in at.metric]
    assert "Transactions scored" in labels and "Precision on reviewed cases" in labels
    assert int(next(m for m in at.metric if m.label == "Transactions scored").value.replace(",", "")) > 500
    assert not at.error


def test_dashboard_asks_for_a_key_when_none_given(live, monkeypatch):
    base, _, _ = live
    monkeypatch.setenv("PAYGUARD_API", base)
    monkeypatch.setenv("PAYGUARD_ANALYST_KEY", "")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and any("analyst API key" in i.value for i in at.info)
    assert len(at.tabs) == 0


def test_dashboard_shows_error_for_a_bad_key(live, monkeypatch):
    base, _, _ = live
    monkeypatch.setenv("PAYGUARD_API", base)
    monkeypatch.setenv("PAYGUARD_ANALYST_KEY", "pg_wrong")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and any("401" in e.value for e in at.error)


def test_claiming_a_case_in_the_dashboard_updates_the_api(live, monkeypatch):
    base, analyst, provider = live
    at = run_app(monkeypatch, base, analyst, provider)
    claim = [b for b in at.button if b.key and b.key.startswith("claim")]
    assert claim, "expected open cases with a Claim button"
    case_id = int(claim[0].key.removeprefix("claim"))
    claim[0].click()
    at.run()
    assert not at.exception
    cases = httpx.get(f"{base}/cases", headers={"X-API-Key": analyst}, params={"limit": 500}).json()
    assert next(c for c in cases if c["id"] == case_id)["status"] == "in_review"
