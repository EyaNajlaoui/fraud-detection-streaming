"""Phase 2 - Real-time scoring with Spark Structured Streaming.

Version 4: read the topic, parse the JSON, add the features of the row (same function as in batch) and the
history of the card (customer_state.py), score the transactions (scoring.py) and show the alerts in the
console, one micro-batch every config.TRIGGER_SECONDS seconds. The checkpoint and the metrics come next.

Run:  docker compose exec spark python -m src.streaming_job
      (Ctrl+C stops it)
      --available-now   process the messages already in the topic, then stop
"""
import argparse
import signal
import threading
import time

import pandas as pd
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming import StreamingQuery
from pyspark.sql.types import (
    DoubleType, IntegerType, LongType, StringType, StructField, StructType,
)

from src import config, customer_state, features, scoring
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


def show_alerts(scored: pd.DataFrame, batch_id: int) -> None:
    """Print the alerts of the micro-batch, riskiest first, with only the last 4 digits of the card."""
    alerts = scored[scored["risk_level"].notna()].sort_values("fraud_score", ascending=False)
    print(f"\nbatch {batch_id}: {len(scored):,} transactions, {len(alerts)} alerts", flush=True)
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
        deadline = time.monotonic() + 30
        while query.isActive and query.status["isTriggerActive"] and time.monotonic() < deadline:
            time.sleep(0.05)
        query.stop()
    elif query.exception():
        raise query.exception()


def main(available_now: bool = False) -> None:
    if not config.SNAPSHOT_PATH.exists():
        raise SystemExit("Card snapshot missing. Build it with:\ndocker compose exec spark python -m src.customer_state")

    spark = get_spark("klyrisk-streaming", {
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
        show_alerts(scoring.score_transactions(batch.toPandas(), scorer), batch_id)

    trigger = {"availableNow": True} if available_now else {"processingTime": f"{config.TRIGGER_SECONDS} seconds"}
    query = transactions.writeStream.foreachBatch(process_batch).trigger(**trigger).start()
    print(f"streaming started on '{config.TRANSACTIONS_TOPIC}' (Ctrl+C to stop)", flush=True)
    wait_until_stopped(query)
    spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the transactions of the topic in real time")
    parser.add_argument("--available-now", action="store_true", help="process what is in the topic, then stop")
    main(parser.parse_args().available_now)
