"""Phase 2 - Real-time scoring with Spark Structured Streaming.

Version 2: read the topic, parse the JSON, add the features of the row (same function as in batch) and
show the result in the console, one micro-batch every config.TRIGGER_SECONDS seconds.
The card history and the score come next.

Run:  docker compose exec spark python -m src.streaming_job
      (Ctrl+C stops it)
      --available-now   process the messages already in the topic, then stop
"""
import argparse
import signal
import threading

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming import StreamingQuery
from pyspark.sql.types import (
    DoubleType, IntegerType, LongType, StringType, StructField, StructType,
)

from src import config, features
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


def wait_until_stopped(query: StreamingQuery) -> None:
    """Wait for the end of the query, or stop it cleanly on Ctrl+C (or docker stop)."""
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    while query.isActive and not stop.wait(1):
        pass
    if stop.is_set():
        print("stopping...", flush=True)
        query.stop()
    elif query.exception():
        raise query.exception()


def main(available_now: bool = False) -> None:
    spark = get_spark("klyrisk-streaming", {
        "spark.jars.packages": config.KAFKA_PACKAGE,              # downloaded on the first run
        "spark.driver.memory": config.STREAMING_DRIVER_MEMORY,
        "spark.ui.showConsoleProgress": "false",
    })
    # Same function as in batch (features.py), so the values cannot differ
    transactions = features.add_base_features(parse_messages(read_topic(spark)))

    # Only the last 4 digits of the card are shown. The 14 cat_* columns exist but are not displayed.
    shown = transactions.select(
        "trans_ts", F.substring(F.col("cc_num").cast("string"), -4, 4).alias("card_last4"),
        "category", "amt", "hour_of_day", "day_of_week", "is_night", "age", F.round("distance_km", 1).alias("distance_km"),
    )
    trigger = {"availableNow": True} if available_now else {"processingTime": f"{config.TRIGGER_SECONDS} seconds"}
    query = (
        shown.writeStream.format("console").option("numRows", 10).option("truncate", "false")
        .trigger(**trigger).start()
    )
    print(f"streaming started on '{config.TRANSACTIONS_TOPIC}' (Ctrl+C to stop)", flush=True)
    wait_until_stopped(query)
    spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the transactions of the topic in real time")
    parser.add_argument("--available-now", action="store_true", help="process what is in the topic, then stop")
    main(parser.parse_args().available_now)
