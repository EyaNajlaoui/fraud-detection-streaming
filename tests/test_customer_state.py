"""Phase 2 - Unit tests for customer_state.py, on small invented data.

They prove that the card history computed on a stream is the same as features.add_history_features() in
batch. Small files replace the topic, so Redpanda is not needed.

Run:  docker compose exec spark pytest -q
"""
import pandas as pd
import pytest

from src import config, customer_state
from test_features import history, make_bronze, tx

COLUMNS = customer_state.STREAM_HISTORY_SCHEMA.names


def batch_history(spark, transactions):
    """Expected values: the batch function of phase 1, on all the transactions together."""
    return [{name: row[name] for name in COLUMNS} for row in history(spark, *transactions)]


def one_by_one(transactions):
    """The streaming logic alone, without Spark, for one card."""
    state = customer_state.CardState()
    rows = []
    for t in transactions:
        ts = int(pd.Timestamp(t["trans_date_trans_time"]).timestamp())
        rows.append(dict(zip(COLUMNS, customer_state.add_transaction(state, ts, t["amt"]))))
    return rows


def assert_same(rows, expected):
    assert len(rows) == len(expected)
    for row, right in zip(rows, expected):
        assert row == pytest.approx(right)


# ---------- The logic, one transaction at a time ----------
def test_first_transaction_has_no_history():
    [row] = one_by_one([tx("10:00:00")])
    assert row == {
        "cust_tx_count_1h": 0, "cust_tx_count_24h": 0, "cust_amt_sum_24h": 0.0,
        "amt_to_cust_mean": None, "secs_since_last_tx": None,
    }


@pytest.mark.parametrize("transactions", [
    [tx("10:00:00", 10.0), tx("10:20:00", 20.0), tx("10:50:00", 60.0)],
    # same second: they do not count for each other, but both count for the next one
    [tx("10:00:00", 5.0), tx("10:30:00", 10.0), tx("10:30:00", 20.0), tx("10:30:01", 30.0)],
    # exactly 1 h later (counted), then 1 h and 1 s after the second one (not counted)
    [tx("10:00:00"), tx("11:00:00"), tx("12:00:01")],
    # exactly 24 h later (counted), then 24 h and 1 s after the second one (not counted)
    [tx("2020-03-10 10:00:00"), tx("2020-03-11 10:00:00"), tx("2020-03-12 10:00:01")],
    # old transactions leave the last 24 h but stay in the usual amount of the card
    [tx("2020-03-01 10:00:00", 100.0), tx("2020-03-05 10:00:00", 50.0), tx("2020-03-09 10:00:00", 300.0)],
], ids=["simple", "same second", "1 h limit", "24 h limit", "old history"])
def test_logic_is_the_same_as_batch(spark, transactions):
    assert_same(one_by_one(transactions), batch_history(spark, transactions))


# ---------- A real Spark stream ----------
class Stream:
    """A small stream: each file is one micro-batch. run() reads the new files, then stops."""

    def __init__(self, spark, folder):
        self.spark, self.folder, self.rows, self.batches = spark, folder, [], 0
        (folder / "input").mkdir()

    def send(self, rows):
        self.batches += 1
        rows.toPandas().to_parquet(self.folder / "input" / f"{self.batches}.parquet", index=False, coerce_timestamps="us")
        self.schema = rows.schema

    def run(self):
        source = (
            self.spark.readStream.schema(self.schema).option("maxFilesPerTrigger", 1)
            .parquet(str(self.folder / "input"))
        )
        query = (
            customer_state.add_history_state(source).writeStream
            .foreachBatch(lambda df, _: self.rows.extend(r.asDict() for r in df.collect()))
            .option("checkpointLocation", str(self.folder / "checkpoint"))
            .trigger(availableNow=True).start()
        )
        query.awaitTermination()

    def history(self):
        ordered = sorted(self.rows, key=lambda r: int(r["trans_num"][1:]))
        return [{name: row[name] for name in COLUMNS} for row in ordered]


@pytest.fixture
def snapshot_path(spark, tmp_path, monkeypatch):
    """Snapshot file of the test, also given to the Python workers of Spark."""
    path = tmp_path / "snapshot.parquet"
    monkeypatch.setattr(config, "SNAPSHOT_PATH", path)
    monkeypatch.setitem(spark.sparkContext.environment, "SNAPSHOT_PATH", str(path))
    return path


def test_stream_with_past_and_restart_is_the_same_as_batch(spark, tmp_path, monkeypatch, snapshot_path):
    """Card 1 has a past in the train period, card 2 is new. The stream is stopped, then started again."""
    train = [
        tx("2020-03-08 09:00:00", 40.0), tx("2020-03-09 10:30:00", 12.5), tx("2020-03-09 23:00:00", 7.5),
    ]
    streamed = [
        # micro-batch 1
        tx("10:30:00", 20.0), tx("10:30:00", 9.0, card=2),
        # micro-batch 2: starts in the same second as the previous one
        tx("10:30:00", 80.0), tx("11:30:00", 15.0), tx("11:30:01", 25.0, card=2),
        # stop, then micro-batch 3: again the same second, just after the restart
        tx("11:30:00", 33.0), tx("11:30:01", 44.0), tx("12:00:00", 5.0, card=2),
        # micro-batch 4: 24 h after 10:30:00, then one second later
        tx("2020-03-11 10:30:00", 60.0), tx("2020-03-11 10:30:01", 70.0),
    ]
    rows = make_bronze(spark, *train, *streamed)
    number = "int(substring(trans_num, 2))"

    monkeypatch.setattr(config, "BRONZE_PATH", tmp_path / "bronze")
    (tmp_path / "bronze" / "split=train").mkdir(parents=True)
    rows.filter(f"{number} < 3").toPandas().to_parquet(tmp_path / "bronze" / "split=train" / "0.parquet", index=False)
    customer_state.build_snapshot()

    stream = Stream(spark, tmp_path)
    parts = [rows.filter(f"{number} BETWEEN {a} AND {b}") for a, b in [(3, 4), (5, 7), (8, 10), (11, 12)]]
    for part in parts[:2]:
        stream.send(part)
    stream.run()
    assert len(stream.rows) == 5
    for part in parts[2:]:
        stream.send(part)
    stream.run()   # continues from the checkpoint

    assert_same(stream.history(), batch_history(spark, train + streamed)[3:])
