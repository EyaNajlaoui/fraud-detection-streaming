"""Every number shown by the dashboard comes from here: PostgreSQL, the Spark UI or a connection test."""
import json
import os
import socket
from urllib.request import urlopen

import pandas as pd
import psycopg2

from src import config

SPARK_UI_URL = os.getenv("SPARK_UI_URL", "http://spark:4040")
TIMEZONE = os.getenv("DASHBOARD_TZ", "Africa/Tunis")
ACTIVE_SECONDS = 30   # "live" if a micro-batch was saved less than 30 s ago


def read(sql: str, params: tuple = (), url: str = None) -> pd.DataFrame:
    conn = psycopg2.connect(url or config.POSTGRES_URL, connect_timeout=3)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute(sql, params)
            return pd.DataFrame(cursor.fetchall(), columns=[column.name for column in cursor.description])
    finally:
        conn.close()


def seconds_since_last_batch(url: str = None):
    """Age of the last micro-batch with transactions, or None when there is none."""
    age = read(
        "SELECT EXTRACT(EPOCH FROM now() - max(processed_at)) AS age FROM stream_metrics WHERE n_transactions > 0",
        url=url,
    )["age"].iloc[0]
    return None if pd.isna(age) else max(0.0, float(age))


def kpis(url: str = None) -> dict:
    """Alerts, amount and rate cover the same hour, so that the cards agree with each other."""
    metrics = read("""
        SELECT
            COALESCE(SUM(n_transactions) FILTER (WHERE processed_at > now() - interval '60 seconds'), 0) AS per_minute,
            COALESCE(SUM(n_transactions) FILTER (WHERE processed_at > now() - interval '1 hour'), 0) AS hour_total,
            SUM(avg_latency_ms * n_transactions) FILTER (WHERE processed_at > now() - interval '60 seconds')
              / NULLIF(SUM(n_transactions) FILTER (
                    WHERE processed_at > now() - interval '60 seconds' AND avg_latency_ms IS NOT NULL), 0) AS latency_ms
        FROM stream_metrics
    """, url=url).iloc[0]
    alerts = read("""
        SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE risk_level = 'HIGH') AS high,
               COALESCE(SUM(amount), 0)::float AS amount
        FROM fraud_alerts WHERE created_at > now() - interval '1 hour'
    """, url=url).iloc[0]
    hour_total = int(metrics["hour_total"])
    return {
        "per_minute": int(metrics["per_minute"]),
        "hour_total": hour_total,
        "alerts": int(alerts["total"]),
        "high": int(alerts["high"]),
        "amount": float(alerts["amount"]),
        "alert_rate": int(alerts["total"]) / hour_total if hour_total else None,
        "latency_s": None if pd.isna(metrics["latency_ms"]) else float(metrics["latency_ms"]) / 1000,
    }


def last_30_minutes(url: str = None) -> pd.DataFrame:
    """One line per minute, with zeros for the minutes without any micro-batch."""
    return read("""
        WITH minutes AS (
            SELECT generate_series(date_trunc('minute', now()) - interval '29 minutes',
                                   date_trunc('minute', now()), interval '1 minute') AS minute
        )
        SELECT to_char(minute AT TIME ZONE %s, 'HH24:MI') AS minute,
               COALESCE(SUM(n_transactions), 0)::int AS transactions,
               COALESCE(SUM(n_alerts), 0)::int AS alerts
        FROM minutes
        LEFT JOIN stream_metrics ON date_trunc('minute', processed_at) = minute
        GROUP BY minutes.minute ORDER BY minutes.minute
    """, (TIMEZONE,), url=url)


def latest_alerts(limit: int = 5, url: str = None) -> pd.DataFrame:
    return read("""
        SELECT left(trans_num, 8) AS id, to_char(created_at AT TIME ZONE %s, 'HH24:MI:SS') AS time,
               fraud_score AS score, risk_level AS risk
        FROM fraud_alerts ORDER BY created_at DESC, fraud_score DESC LIMIT %s
    """, (TIMEZONE, limit), url=url)


# ---------- Services ----------
def postgres_up() -> bool:
    try:
        read("SELECT 1 AS ok")
        return True
    except psycopg2.Error:
        return False


def redpanda_up() -> bool:
    host, port = config.KAFKA_BOOTSTRAP.split(":")
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except OSError:
        return False


def streaming_running() -> bool:
    """True when the Spark UI answers for the streaming job (not for a notebook)."""
    try:
        with urlopen(f"{SPARK_UI_URL}/api/v1/applications", timeout=1) as response:
            return any(app["name"] == "klyrisk-streaming" for app in json.load(response))
    except (OSError, ValueError):
        return False


# ---------- State of the stream ----------
def ago(seconds) -> str:
    if seconds is None:
        return "never"
    if seconds < 15:
        return "just now"
    if seconds < 60:
        return f"{int(seconds)} s ago"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def stream_state(running: bool, age) -> tuple:
    """(badge, text). LIVE only when transactions were really scored in the last seconds."""
    if age is not None and age < ACTIVE_SECONDS:
        return "LIVE", f"Stream active · Last update: {ago(age)}"
    if running:
        return "WAITING", f"No new transactions · Last update: {ago(age)}"
    return "OFFLINE", f"Stream stopped · Last update: {ago(age)}"


# ---------- Page Alerts ----------
STATUSES = {
    "NEW": "New", "UNDER_INVESTIGATION": "Under investigation",
    "CONFIRMED_FRAUD": "Fraud confirmed", "FALSE_POSITIVE": "False positive",
}
ORDERS = {"Newest": "created_at DESC, alert_id DESC", "Highest score": "fraud_score DESC, alert_id DESC"}


def alert_filters(risk=None, category=None, status=None, min_amount=0.0) -> tuple:
    """WHERE clause and its parameters. None means "all"."""
    clauses, params = ["amount >= %s"], [min_amount]
    for column, value in (("risk_level", risk), ("category", category), ("status", status)):
        if value:
            clauses.append(f"{column} = %s")   # column names are fixed above, values are parameters
            params.append(value)
    return " AND ".join(clauses), params


def alerts(order: str = "Newest", limit: int = 10, url: str = None, **filters) -> tuple:
    """(first alerts matching the filters, total number of matches)."""
    where, params = alert_filters(**filters)
    rows = read(f"""
        SELECT trans_num, to_char(trans_ts, 'DD Mon HH24:MI') AS time, category, amount::float AS amount,
               fraud_score AS score, risk_level AS risk, status
        FROM fraud_alerts WHERE {where} ORDER BY {ORDERS[order]} LIMIT %s
    """, (*params, limit), url=url)
    total = read(f"SELECT COUNT(*) AS n FROM fraud_alerts WHERE {where}", tuple(params), url=url)["n"].iloc[0]
    return rows, int(total)


def alert_categories(url: str = None) -> list:
    return read("SELECT DISTINCT category FROM fraud_alerts ORDER BY category", url=url)["category"].tolist()


def alert_detail(trans_num: str, url: str = None):
    """Everything about one alert, or None. The simulation label (is_fraud_label) is never read:
    a real analyst does not know the answer."""
    rows = read("""
        SELECT trans_num, to_char(trans_ts, 'DD Mon YYYY, HH24:MI:SS') AS time, card_last4, merchant, category,
               amount::float AS amount, distance_km, fraud_score AS score, risk_level AS risk, shap_values, context, status
        FROM fraud_alerts WHERE trans_num = %s
    """, (trans_num,), url=url)
    return None if rows.empty else rows.iloc[0].to_dict()


def review_alert(trans_num: str, status: str, url: str = None) -> None:
    """Save the decision of the analyst."""
    if status == "NEW" or status not in STATUSES:
        raise ValueError(f"unknown decision: {status}")
    conn = psycopg2.connect(url or config.POSTGRES_URL, connect_timeout=3)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("UPDATE fraud_alerts SET status = %s, reviewed_at = now() WHERE trans_num = %s",
                           (status, trans_num))
    finally:
        conn.close()


# ---------- Page MLOps ----------
def feedback(url: str = None) -> dict:
    """What the analyst has decided so far: the labels the retraining of phase 4 will use."""
    row = read("""
        SELECT COUNT(*) FILTER (WHERE status = 'CONFIRMED_FRAUD') AS confirmed,
               COUNT(*) FILTER (WHERE status = 'FALSE_POSITIVE') AS false_positives,
               COUNT(*) FILTER (WHERE status = 'UNDER_INVESTIGATION') AS investigating,
               COUNT(*) FILTER (WHERE status = 'NEW') AS waiting
        FROM fraud_alerts
    """, url=url).iloc[0]
    return {name: int(value) for name, value in row.items()}


def latest_reviews(limit: int = 8, url: str = None) -> pd.DataFrame:
    return read("""
        SELECT left(trans_num, 8) AS id, to_char(reviewed_at AT TIME ZONE %s, 'DD Mon HH24:MI') AS reviewed,
               amount::float AS amount, fraud_score AS score, status
        FROM fraud_alerts WHERE reviewed_at IS NOT NULL ORDER BY reviewed_at DESC LIMIT %s
    """, (TIMEZONE, limit), url=url)


def streaming_sessions(limit: int = 5, url: str = None) -> pd.DataFrame:
    """History of the streaming runs: a pause of more than 1 minute starts a new session."""
    return read("""
        WITH batches AS (
            SELECT *, CASE WHEN processed_at - lag(processed_at) OVER (ORDER BY processed_at) > interval '1 minute'
                           THEN 1 ELSE 0 END AS new_session
            FROM stream_metrics WHERE n_transactions > 0
        ), numbered AS (
            SELECT *, SUM(new_session) OVER (ORDER BY processed_at) AS session FROM batches
        )
        SELECT to_char(min(processed_at) AT TIME ZONE %s, 'DD Mon HH24:MI') AS start,
               to_char(max(processed_at) AT TIME ZONE %s, 'HH24:MI') AS "end",
               SUM(n_transactions)::int AS transactions, SUM(n_alerts)::int AS alerts,
               (SUM(avg_latency_ms * n_transactions) / SUM(n_transactions) / 1000)::float AS latency_s
        FROM numbered GROUP BY session ORDER BY min(processed_at) DESC LIMIT %s
    """, (TIMEZONE, TIMEZONE, limit), url=url)
