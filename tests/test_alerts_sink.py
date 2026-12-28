"""Phase 3 - Tests of alerts_sink.py, on the real PostgreSQL but in a temporary schema.

Your tables are not touched. The tests are skipped when PostgreSQL is not running (for example in CI).

Run:  docker compose exec spark python -m pytest -q tests/test_alerts_sink.py
"""
import uuid

import numpy as np
import pandas as pd
import psycopg2
import pytest

from src import alerts_sink, config


@pytest.fixture()
def url():
    schema = f"test_{uuid.uuid4().hex[:8]}"
    try:
        conn = psycopg2.connect(config.POSTGRES_URL, connect_timeout=3)
    except psycopg2.OperationalError:
        pytest.skip("PostgreSQL is not running")
    conn.autocommit = True
    conn.cursor().execute(f"CREATE SCHEMA {schema}")
    test_url = f"{config.POSTGRES_URL}?options=-csearch_path%3D{schema}"
    alerts_sink.ensure_tables(test_url)
    yield test_url
    conn.cursor().execute(f"DROP SCHEMA {schema} CASCADE")
    conn.close()


def batch(batch_id=0):
    """One alert and one normal transaction, with an invented card number."""
    scored = pd.DataFrame({
        "trans_num": ["a1", "b2"],
        "trans_ts": pd.to_datetime(["2020-06-21 22:00:00", "2020-06-21 22:00:05"]),
        "cc_num": [4111111111111234567, 4222222222222229999],
        "merchant": ["shop one", "shop two"],
        "category": ["shopping_net", "home"],
        "amt": [900.0, 12.5],
        "distance_km": [np.nan, 10.0],
        "is_fraud": [1, 0],
        "fraud_score": [0.99, 0.001],
        "risk_level": ["HIGH", None],
        "main_reason": ["amount", None],
        "shap_values": [[{"feature": "amount", "value": 2.1}], None],
    })
    metrics = {"batch_id": batch_id, "transactions": 2, "alerts": 1, "alerted_amount": 900.0, "avg_latency_s": 6.5}
    return scored, metrics


def query(url, sql):
    conn = psycopg2.connect(url)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute(sql)
            return cursor.fetchall() if cursor.description else None
    finally:
        conn.close()


def test_only_alerts_are_saved_with_4_digits(url):
    alerts_sink.write_batch(*batch(), url=url)
    rows = query(url, "SELECT trans_num, card_last4, status, shap_values->0->>'feature' FROM fraud_alerts")
    assert rows == [("a1", "4567", "NEW", "amount")]
    assert query(url, "SELECT n_transactions, n_alerts, amount_total, avg_latency_ms FROM stream_metrics") == [
        (2, 1, pytest.approx(912.5), 6500.0)
    ]


def test_replayed_batch_makes_no_duplicate_and_keeps_the_analyst_decision(url):
    alerts_sink.write_batch(*batch(), url=url)
    query(url, "UPDATE fraud_alerts SET status = 'FALSE_POSITIVE'")
    alerts_sink.write_batch(*batch(), url=url)
    assert query(url, "SELECT status FROM fraud_alerts") == [("FALSE_POSITIVE",)]
    assert query(url, "SELECT count(*) FROM stream_metrics") == [(1,)]


def test_empty_batch(url):
    scored, metrics = batch()
    metrics.update(transactions=0, alerts=0, alerted_amount=0.0, avg_latency_s=float("nan"))
    alerts_sink.write_batch(scored.head(0), metrics, url=url)
    assert query(url, "SELECT n_transactions, avg_latency_ms FROM stream_metrics") == [(0, None)]
