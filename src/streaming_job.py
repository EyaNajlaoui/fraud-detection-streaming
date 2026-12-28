"""Phase 2 - Real-time scoring with Spark Structured Streaming.

Read the topic, parse the JSON, add the features of the row (same function as in batch) and the history
of the card (customer_state.py), score the transactions (scoring.py), save the alerts and the metrics in
PostgreSQL (alerts_sink.py), show the alerts in the console and add one line to reports/stream_metrics.csv. One micro-batch every config.TRIGGER_SECONDS seconds.

The checkpoint keeps the position in the topic and the card states: after a stop, the job continues where
it was. It belongs to ONE topic: if the topic is deleted or created again, delete the checkpoint too:
      docker compose exec spark rm -rf checkpoints/transactions

Run:  docker compose exec spark python -m src.streaming_job
      (Ctrl+C stops it)
      --available-now   process the messages already in the topic, then stop
"""
import argparse
import signal
import threading
import time
import warnings
from typing import Callable, Optional

import pandas as pd
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming import StreamingQuery
from pyspark.sql.types import (
    DoubleType, IntegerType, LongType, StringType, StructField, StructType,
)

from src import alerts_sink, config, customer_state, features, scoring
from src.spark_session import get_spark

# Fields of the JSON sent by producer.py. cc_num is a LONG, never a double: a card number has up to
# 19 digits and a double keeps only about 16. The dates are read as text, then converted.
MESSAGE_SCHEMA = StructType([
    StructField("trans_num", StringType()),
    StructField("trans_ts", StringType()),
    StructField("cc_num", LongType()),
    StructField("merchant", StringType()),
    StructField("category", StringType()),
    StructField("amt", DoubleType()),
    StructField("state", StringType()),
    StructField("city_pop", IntegerType()),
    StructField("dob", StringType()),
    StructField("lat", DoubleType()),
    StructField("long", DoubleType()),
    StructField("merch_lat", DoubleType()),
    StructField("merch_long", DoubleType()),
    StructField("is_fraud", IntegerType()),   # only to check the simulation, never used by the model
    StructField("sent_at", StringType()),
])


def read_topic(spark: SparkSession) -> DataFrame:
    """Raw stream of the topic. On the first start, begin with the oldest message."""
    return (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", config.KAFKA_BOOTSTRAP)
        .option("subscribe", config.TRANSACTIONS_TOPIC)
        .option("startingOffsets", "earliest")
        .option("maxOffsetsPerTrigger", config.MAX_MESSAGES_PER_BATCH)   # protects the memory after a stop
        .load()
    )


def parse_messages(raw: DataFrame) -> DataFrame:
    """JSON text -> typed columns, like the bronze layer. A message that is not valid JSON is skipped."""
    return (
        raw.select(F.from_json(F.col("value").cast("string"), MESSAGE_SCHEMA).alias("m")).select("m.*")
        .withColumn("trans_ts", F.to_timestamp("trans_ts", "yyyy-MM-dd HH:mm:ss"))
        .withColumn("dob", F.to_date("dob", "yyyy-MM-dd"))
        .withColumn("sent_at", F.to_timestamp("sent_at"))
        .filter("trans_num IS NOT NULL AND cc_num IS NOT NULL AND trans_ts IS NOT NULL")
    )


def batch_metrics(scored: pd.DataFrame, batch_id: int) -> dict:
    """Summary of the micro-batch. Latency = time when the scores are ready - time when it was sent."""
    now = pd.Timestamp.now("UTC").tz_localize(None)   # sent_at is in UTC too
    alerts = scored[scored["risk_level"].notna()]
    return {
        "batch_id": batch_id,
        "processed_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "transactions": len(scored),
        "alerts": len(alerts),
        "alerted_amount": round(alerts["amt"].sum(), 2),
        "avg_latency_s": round((now - scored["sent_at"]).dt.total_seconds().mean(), 2),
    }


def save_metrics(metrics: dict) -> None:
    """Add the line of the micro-batch to the CSV file.

    After a crash, Spark runs the unfinished micro-batch again with the same number: its old line is
    replaced, not duplicated. With a new checkpoint the numbers restart at 0, so the file does too.
    """
    lines = pd.DataFrame([metrics])
    try:
        if config.STREAM_METRICS_PATH.exists():
            old = pd.read_csv(config.STREAM_METRICS_PATH)
            old = old[old["batch_id"] < metrics["batch_id"]]
            lines = pd.concat([old, lines]) if len(old) else lines
        lines.to_csv(config.STREAM_METRICS_PATH, index=False)
    except OSError as error:   # for example the file is open in Excel: the detection must go on
        print(f"metrics of batch {metrics['batch_id']} not saved: {error}", flush=True)


def show_alerts(scored: pd.DataFrame, metrics: dict) -> None:
    """Print the summary and the alerts, riskiest first, with only the last 4 digits of the card."""
    latency = f"{metrics['avg_latency_s']:.1f} s" if metrics["transactions"] else "-"   # empty micro-batch
    print(
        f"\nbatch {metrics['batch_id']}: {metrics['transactions']:,} transactions, {metrics['alerts']} alerts, "
        f"${metrics['alerted_amount']:,.2f} alerted, average latency {latency}", flush=True,
    )
    alerts = scored[scored["risk_level"].notna()].sort_values("fraud_score", ascending=False)
    if len(alerts):
        alerts = alerts.assign(card_last4=alerts["cc_num"].astype(str).str[-4:])
        columns = ["trans_ts", "card_last4", "category", "amt", "cust_amt_sum_24h", "fraud_score", "risk_level", "main_reason", "is_fraud"]
        print(alerts[columns].round({"cust_amt_sum_24h": 2, "fraud_score": 4}).to_string(index=False), flush=True)


def wait_until_stopped(query: StreamingQuery) -> None:
    """Wait for the end of the query, or stop it cleanly on Ctrl+C (or docker stop)."""
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    while query.isActive and not stop.wait(1):
        pass
    if stop.is_set():
        print("stopping after the current micro-batch...", flush=True)
        # Spark adds a progress report when a micro-batch is finished and saved in the checkpoint
        finished = len(query.recentProgress)
        deadline = time.monotonic() + 30
        while (
            query.isActive and query.status["isTriggerActive"]
            and len(query.recentProgress) == finished and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        query.stop()
    elif query.exception():
        raise query.exception()


def main(available_now: bool = False, after_batch: Optional[Callable] = None, write_db: bool = True) -> None:
    """after_batch(scored, batch_id) is called at the end of each micro-batch (used by check_streaming.py).
    write_db=False leaves PostgreSQL untouched (check_streaming.py too)."""
    if not config.SNAPSHOT_PATH.exists():
        raise SystemExit("Card snapshot missing. Build it with:\ndocker compose exec spark python -m src.customer_state")

    # Spark 3.5 itself triggers a pandas FutureWarning at each micro-batch, in its own code. Hide only this
    # type of warning: here for this process, below (PYTHONWARNINGS) for the Python workers of Spark.
    warnings.filterwarnings("ignore", category=FutureWarning)

    if write_db:
        alerts_sink.ensure_tables()   # fail now, not in the middle of a batch

    spark = get_spark("klyrisk-streaming", {
        "spark.executorEnv.PYTHONWARNINGS": "ignore::FutureWarning",
        "spark.jars.packages": config.KAFKA_PACKAGE,              # downloaded on the first run
        "spark.driver.memory": config.STREAMING_DRIVER_MEMORY,
        "spark.sql.shuffle.partitions": config.STATE_PARTITIONS,
        "spark.ui.showConsoleProgress": "false",
    })
    # Same function as in batch (features.py), so the values cannot differ
    transactions = features.add_base_features(parse_messages(read_topic(spark)))
    transactions = customer_state.add_history_state(transactions)

    scorer = scoring.load_scorer()

    def process_batch(batch: DataFrame, batch_id: int) -> None:
        # toPandas() runs the whole micro-batch, once. It is small (MAX_MESSAGES_PER_BATCH at most).
        scored = scoring.score_transactions(batch.toPandas(), scorer)
        metrics = batch_metrics(scored, batch_id)
        if write_db:
            alerts_sink.write_batch(scored, metrics)
        show_alerts(scored, metrics)
        save_metrics(metrics)
        if after_batch:
            after_batch(scored, batch_id)

    trigger = {"availableNow": True} if available_now else {"processingTime": f"{config.TRIGGER_SECONDS} seconds"}
    resumed = (config.CHECKPOINT_DIR / "commits").exists()
    query = (
        transactions.writeStream.queryName("klyrisk_scoring")   # name shown in the Spark UI
        .foreachBatch(process_batch)
        .option("checkpointLocation", str(config.CHECKPOINT_DIR))
        .trigger(**trigger)
        .start()
    )
    start = "resuming from the checkpoint" if resumed else "first start, no checkpoint yet"
    print(f"streaming started on '{config.TRANSACTIONS_TOPIC}': {start} (Ctrl+C to stop)", flush=True)
    wait_until_stopped(query)
    spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the transactions of the topic in real time")
    parser.add_argument("--available-now", action="store_true", help="process what is in the topic, then stop")
    main(parser.parse_args().available_now)
