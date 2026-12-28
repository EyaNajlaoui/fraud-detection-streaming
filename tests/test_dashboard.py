"""Phase 3 - Tests of the dashboard queries (temporary schema of PostgreSQL, your tables are not touched).

Run:  docker compose exec spark python -m pytest -q tests/test_dashboard.py
"""
import sys

import pytest

from src import alerts_sink, config
from tests.test_alerts_sink import batch, url  # noqa: F401  (url is a fixture)

sys.path.insert(0, str(config.ROOT / "dashboard"))
import queries  # noqa: E402


def test_live_only_when_transactions_are_recent():
    assert queries.stream_state(True, 3) == ("LIVE", "Stream active · Last update: just now")
    assert queries.stream_state(True, 200) == ("WAITING", "No new transactions · Last update: 3 min ago")
    assert queries.stream_state(False, None) == ("OFFLINE", "Stream stopped · Last update: never")


def test_empty_database(url):  # noqa: F811
    assert queries.kpis(url) == {"per_minute": 0, "alerts": 0, "high": 0, "alert_rate": None, "latency_s": None}
    assert queries.seconds_since_last_batch(url) is None
    assert len(queries.last_30_minutes(url)) == 30
    assert queries.latest_alerts(url=url).empty


def test_numbers_after_one_batch(url):  # noqa: F811
    alerts_sink.write_batch(*batch(), url=url)
    assert queries.kpis(url) == {"per_minute": 2, "alerts": 1, "high": 1, "alert_rate": 0.5, "latency_s": 6.5}
    assert queries.last_30_minutes(url)[["transactions", "alerts"]].sum().tolist() == [2, 1]
    assert queries.latest_alerts(url=url)["id"].tolist() == ["a1"]
