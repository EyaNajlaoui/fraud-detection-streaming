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
    metrics = read("""
        SELECT
            COALESCE(SUM(n_transactions) FILTER (WHERE processed_at > now() - interval '60 seconds'), 0) AS per_minute,
            COALESCE(SUM(n_transactions) FILTER (WHERE processed_at > now() - interval '1 hour'), 0) AS hour_total,
            COALESCE(SUM(n_alerts) FILTER (WHERE processed_at > now() - interval '1 hour'), 0) AS hour_alerts,
            SUM(avg_latency_ms * n_transactions) FILTER (WHERE processed_at > now() - interval '60 seconds')
              / NULLIF(SUM(n_transactions) FILTER (
                    WHERE processed_at > now() - interval '60 seconds' AND avg_latency_ms IS NOT NULL), 0) AS latency_ms
        FROM stream_metrics
    """, url=url).iloc[0]
    alerts = read("""
        SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE risk_level = 'HIGH') AS high
        FROM fraud_alerts WHERE created_at > now() - interval '1 hour'
    """, url=url).iloc[0]
    hour_total = int(metrics["hour_total"])
    return {
        "per_minute": int(metrics["per_minute"]),
        "alerts": int(alerts["total"]),
        "high": int(alerts["high"]),
        "alert_rate": int(metrics["hour_alerts"]) / hour_total if hour_total else None,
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
