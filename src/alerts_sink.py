"""Phase 3 - Write alerts and micro-batch metrics to PostgreSQL.

Called by streaming_job.py for each micro-batch. Writing the same micro-batch twice (replay after a
crash) does not create duplicates:
  - fraud_alerts: trans_num is unique, an alert already saved is left as it is (the analyst's
    decision is never overwritten);
  - stream_metrics: the line of the batch is updated.
Only the last 4 digits of the card are saved.
"""
import pandas as pd
import psycopg2
from psycopg2.extras import Json, execute_values

from src import config

SCHEMA_PATH = config.ROOT / "sql" / "init.sql"

ALERT_COLUMNS = [
    "trans_num", "trans_ts", "card_last4", "merchant", "category", "amount",
    "distance_km", "fraud_score", "risk_level", "top_reason", "shap_values", "is_fraud_label", "context",
]

INSERT_ALERTS = f"""
    INSERT INTO fraud_alerts ({", ".join(ALERT_COLUMNS)}) VALUES %s
    ON CONFLICT (trans_num) DO NOTHING
"""

UPSERT_METRICS = """
    INSERT INTO stream_metrics
        (batch_id, n_transactions, n_alerts, amount_total, amount_alerted, avg_latency_ms)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (batch_id) DO UPDATE SET
        processed_at = now(),
        n_transactions = EXCLUDED.n_transactions,
        n_alerts = EXCLUDED.n_alerts,
        amount_total = EXCLUDED.amount_total,
        amount_alerted = EXCLUDED.amount_alerted,
        avg_latency_ms = EXCLUDED.avg_latency_ms
"""


def connect(url: str = config.POSTGRES_URL):
    """Open a connection. Stop with a clear message if PostgreSQL does not answer."""
    try:
        return psycopg2.connect(url, connect_timeout=10)
    except psycopg2.OperationalError as error:
        raise RuntimeError(
            "PostgreSQL does not answer. Start it with:\ndocker compose up -d postgres"
        ) from error


def ensure_tables(url: str = config.POSTGRES_URL) -> None:
    """Create the tables if they are missing (init.sql only runs on an empty database)."""
    conn = connect(url)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    finally:
        conn.close()


# name shown by the dashboard -> feature of the model
CONTEXT = {
    "sum_24h": "cust_amt_sum_24h", "count_24h": "cust_tx_count_24h", "count_1h": "cust_tx_count_1h",
    "secs_since_last_tx": "secs_since_last_tx", "amt_to_cust_mean": "amt_to_cust_mean", "hour": "hour_of_day",
    "day_of_week": "day_of_week", "age": "age", "city_pop": "city_pop",
}


def context_of(row: dict) -> dict:
    """Observed values of a transaction, to show next to the SHAP values. Missing value -> None."""
    return {
        name: None if pd.isna(row[column]) else float(row[column])
        for name, column in CONTEXT.items() if column in row
    }


def alert_rows(scored: pd.DataFrame) -> list:
    """One tuple per alert, in the order of ALERT_COLUMNS."""
    rows = []
    for alert in scored[scored["risk_level"].notna()].itertuples(index=False):
        rows.append((
            alert.trans_num,
            alert.trans_ts.to_pydatetime(),
            str(alert.cc_num)[-4:],
            alert.merchant,
            alert.category,
            round(float(alert.amt), 2),
            None if pd.isna(alert.distance_km) else float(alert.distance_km),
            float(alert.fraud_score),
            alert.risk_level,
            alert.main_reason,
            Json(alert.shap_values),
            None if pd.isna(alert.is_fraud) else int(alert.is_fraud),
            Json(context_of(alert._asdict())),
        ))
    return rows


def metrics_row(scored: pd.DataFrame, metrics: dict) -> tuple:
    latency = metrics["avg_latency_s"]
    return (
        int(metrics["batch_id"]),
        int(metrics["transactions"]),
        int(metrics["alerts"]),
        round(float(scored["amt"].sum()), 2),
        float(metrics["alerted_amount"]),
        None if pd.isna(latency) else float(latency) * 1000,   # no latency for an empty batch
    )


def write_batch(scored: pd.DataFrame, metrics: dict, url: str = config.POSTGRES_URL) -> None:
    """Save the micro-batch in one transaction: everything, or nothing.

    An error is not caught: the micro-batch then fails, Spark does not validate it, and it is
    processed again at the next start. No alert is lost.
    """
    rows = alert_rows(scored)
    conn = connect(url)
    try:
        with conn, conn.cursor() as cursor:   # commit at the end, rollback on error
            if rows:
                execute_values(cursor, INSERT_ALERTS, rows)
            cursor.execute(UPSERT_METRICS, metrics_row(scored, metrics))
    finally:
        conn.close()
