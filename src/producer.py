"""Phase 2 - Replay the test period into the Redpanda topic `transactions`.

Reads split=test of the bronze layer in time order and sends each transaction as JSON, as if the
payments were arriving live. The message key is the card number: all the transactions of a card go
to the same partition, so they stay in order.

Run:  docker compose exec spark python -m src.producer --speed 50 --limit 1000
      (Ctrl+C stops it cleanly)

Every run starts again from the FIRST transaction of the test period: running it twice sends the
same transactions twice.
"""
import argparse
import json
import time
from datetime import datetime, timezone

import pandas as pd
from confluent_kafka import KafkaException, Producer

from src import config


def load_transactions(limit: int = None) -> pd.DataFrame:
    """Test period in time order (trans_num only breaks the ties, so the order is always the same)."""
    df = pd.read_parquet(config.BRONZE_PATH, filters=[("split", "==", "test")]).drop(columns="split")
    df = df.sort_values(["trans_ts", "trans_num"]).head(limit if limit else len(df))
    df["trans_ts"] = df["trans_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    df["dob"] = df["dob"].astype(str)
    return df


def to_message(transaction: dict) -> str:
    """JSON message. sent_at (real UTC time) is used later to measure the latency.

    is_fraud is sent only to check the results of the simulation: the model never uses it.
    """
    sent_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    return json.dumps({**transaction, "sent_at": sent_at})


def check_topic(producer: Producer) -> None:
    """Stop if the topic is missing: Redpanda would silently create it with a single partition."""
    try:
        topics = producer.list_topics(timeout=10).topics
    except KafkaException as error:
        raise SystemExit(f"Cannot reach Redpanda at {config.KAFKA_BOOTSTRAP}: {error}")
    if config.TRANSACTIONS_TOPIC not in topics:
        raise SystemExit(
            f"Topic '{config.TRANSACTIONS_TOPIC}' does not exist. Create it with:\n"
            f"docker compose exec redpanda rpk topic create {config.TRANSACTIONS_TOPIC} --partitions 3 --replicas 1"
        )


def replay(speed: float, limit: int = None) -> None:
    # idempotence: a message sent again after a network error is neither duplicated nor reordered
    producer = Producer({"bootstrap.servers": config.KAFKA_BOOTSTRAP, "enable.idempotence": True})
    check_topic(producer)
    transactions = load_transactions(limit)
    print(f"sending {len(transactions):,} transactions to '{config.TRANSACTIONS_TOPIC}' at {speed:g} per second", flush=True)

    delivered, failed = 0, 0

    def on_delivery(error, _message):
        nonlocal delivered, failed
        if error:
            failed += 1
            print("not delivered:", error, flush=True)
        else:
            delivered += 1

    start = last_print = time.monotonic()
    try:
        for i, row in enumerate(transactions.itertuples(index=False)):
            # Transaction number i must leave i / speed seconds after the start
            wait = start + i / speed - time.monotonic()
            if wait > 0:
                time.sleep(wait)

            transaction = row._asdict()
            message = to_message(transaction)
            while True:
                try:
                    producer.produce(config.TRANSACTIONS_TOPIC, key=str(transaction["cc_num"]), value=message, on_delivery=on_delivery)
                    break
                except BufferError:        # local queue full: wait for some deliveries
                    producer.poll(0.5)
            producer.poll(0)               # run the delivery callbacks

            if time.monotonic() - last_print >= 5:
                last_print = time.monotonic()
                print(f"  {i + 1:,} sent, now at {transaction['trans_ts']}", flush=True)
    except KeyboardInterrupt:
        print("stopped by the user")
    finally:
        producer.flush(30)
        seconds = time.monotonic() - start
        print(f"done: {delivered:,} delivered, {failed} failed, in {seconds:.0f} s ({delivered / seconds:.0f} per second)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay the test period into Redpanda")
    parser.add_argument("--speed", type=float, default=config.REPLAY_SPEED, help="transactions per second")
    parser.add_argument("--limit", type=int, default=None, help="maximum number of transactions")
    args = parser.parse_args()
    if args.speed <= 0 or (args.limit is not None and args.limit <= 0):
        parser.error("--speed and --limit must be above 0")
    replay(args.speed, args.limit)
