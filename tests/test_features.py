"""Phase 1 - Unit tests for features.py, on small invented data.

They prove that the card history uses only the past, that the personal columns are removed, that the
computations are right, and that the quality checks fail when they must.

Run:  docker compose exec spark pytest -q
"""
import math
from datetime import datetime

import pytest
from pyspark.sql import functions as F

from src import config, features
from src.spark_session import get_spark


@pytest.fixture(scope="session")
def spark():
    session = get_spark("tests")
    session.conf.set("spark.sql.shuffle.partitions", 1)   # tiny data: faster
    yield session
    session.stop()


# One valid line of the CSV. Each test changes only what it needs.
VALID_ROW = {
    "row_index": 0, "trans_date_trans_time": "2020-03-10 14:30:00", "cc_num": 1, "merchant": "fraud_A",
    "category": "travel", "amt": 10.0, "first": "Ann", "last": "Doe", "gender": "F", "street": "1 Main St",
    "city": "Paris", "state": "TX", "zip": "75000", "lat": 40.0, "long": -75.0, "city_pop": 1000,
    "job": "Engineer", "dob": "1990-03-10", "trans_num": "t0", "unix_time": 1, "merch_lat": 40.0,
    "merch_long": -75.0, "is_fraud": 0,
}


def make_bronze(spark, *changes):
    """Bronze table with one row per dict of changes."""
    rows = [{**VALID_ROW, "trans_num": f"t{i}", **change} for i, change in enumerate(changes)]
    return features.clean_raw(spark.createDataFrame(rows, features.RAW_SCHEMA))


def tx(time, amt=10.0, card=1, merchant="A", **other):
    """A transaction on 10 March 2020, or at a full date."""
    full = time if len(time) > 8 else f"2020-03-10 {time}"
    return {"trans_date_trans_time": full, "amt": amt, "cc_num": card, "merchant": merchant, **other}


def history(spark, *changes):
    """History features, in the order of the given transactions."""
    df = features.add_history_features(make_bronze(spark, *changes))
    return [r.asDict() for r in df.orderBy(F.expr("int(substring(trans_num, 2))")).collect()]


# ---------- Bronze ----------
def test_personal_columns_are_removed(spark):
    columns = make_bronze(spark, {}).columns
    for name in ["first", "last", "street", "gender", "job", "zip", "city"]:
        assert name not in columns
    assert "unix_time" not in columns   # shifted by several years


def test_event_time_comes_from_the_date_column(spark):
    assert make_bronze(spark, {}).first()["trans_ts"] == datetime(2020, 3, 10, 14, 30)


# ---------- Features of the row ----------
def test_age_changes_on_the_birthday(spark):
    df = make_bronze(spark, tx("2020-03-09 23:59:59"), tx("2020-03-10 00:00:00"))   # born on 1990-03-10
    ages = {r["trans_num"]: r["age"] for r in features.add_base_features(df).collect()}
    assert ages == {"t0": 29, "t1": 30}


def test_distance(spark):
    df = make_bronze(
        spark,
        {},                                                                      # same place
        {"lat": 0.0, "long": 0.0, "merch_lat": 1.0, "merch_long": 0.0},           # one degree of latitude
        {"lat": 48.8566, "long": 2.3522, "merch_lat": 51.5074, "merch_long": -0.1278},   # Paris - London
    )
    km = {r["trans_num"]: r["distance_km"] for r in features.add_base_features(df).collect()}
    assert km["t0"] == pytest.approx(0, abs=1e-6)
    assert km["t1"] == pytest.approx(math.pi * 6371 / 180)
    assert km["t2"] == pytest.approx(343.6, abs=1)


def test_night_hour_and_day_of_week(spark):
    times = {"21:59:59": 0, "22:00:00": 1, "00:00:00": 1, "05:59:59": 1, "06:00:00": 0}
    rows = features.add_base_features(make_bronze(spark, *[tx(t) for t in times])).collect()
    for row in rows:
        time = row["trans_ts"].strftime("%H:%M:%S")
        assert row["is_night"] == times[time], time
        assert row["hour_of_day"] == int(time[:2])
        assert row["day_of_week"] == 1   # 10 March 2020 was a Tuesday (0 = Monday)


def test_one_column_per_category(spark):
    assert len(features.CATEGORY_FEATURES) == 14
    df = make_bronze(spark, *[{"category": c} for c in config.CATEGORIES])
    for row in features.add_base_features(df).collect():
        active = [c for c in features.CATEGORY_FEATURES if row[c] == 1]
        assert active == [f"cat_{row['category']}"]


# ---------- Card history ----------
def test_first_transaction_has_no_history(spark):
    row = history(spark, tx("10:00:00"))[0]
    assert [row[c] for c in ("cust_tx_count_1h", "cust_tx_count_24h", "cust_amt_sum_24h", "cust_tx_count_before")] == [0, 0, 0, 0]
    assert row["amt_to_cust_mean"] is None and row["secs_since_last_tx"] is None
    assert row["is_new_merchant"] == 1


def test_history_values(spark):
    row = history(
        spark,
        tx("2020-03-08 09:00:00", 100.0, merchant="B"),   # more than 24 h before
        tx("2020-03-10 07:00:00", 20.0),                  # in the last 24 h
        tx("2020-03-10 09:30:00", 30.0),                  # in the last hour
        tx("2020-03-10 10:00:00", 200.0, merchant="B"),
    )[-1]
    assert row["cust_tx_count_1h"] == 1
    assert row["cust_tx_count_24h"] == 2
    assert row["cust_amt_sum_24h"] == pytest.approx(50)          # the 200 $ of the row are not included
    assert row["cust_tx_count_before"] == 3
    assert row["amt_to_cust_mean"] == pytest.approx(200 / 50)    # mean of 100, 20 and 30
    assert row["secs_since_last_tx"] == 1800
    assert row["is_new_merchant"] == 0


def test_window_limits(spark):
    """Exactly 1 h (or 24 h) before is still in the window; one second more is not."""
    row = history(spark, tx("10:00:00"), tx("11:00:00"))[-1]
    assert row["cust_tx_count_1h"] == 1
    row = history(spark, tx("09:59:59"), tx("11:00:00"))[-1]
    assert row["cust_tx_count_1h"] == 0
    row = history(spark, tx("2020-03-09 11:00:00"), tx("2020-03-10 11:00:00"))[-1]
    assert row["cust_tx_count_24h"] == 1
    row = history(spark, tx("2020-03-09 10:59:59"), tx("2020-03-10 11:00:00"))[-1]
    assert row["cust_tx_count_24h"] == 0


def test_future_never_changes_the_history(spark):
    past = [tx("10:00:00", 20.0), tx("10:30:00", 40.0, merchant="B")]
    future = [tx("10:30:01", 9999.0, merchant="B", is_fraud=1), tx("2020-03-11 08:00:00", 5000.0)]
    alone = history(spark, *past)
    with_future = history(spark, *past, *future)[:2]
    for before, after in zip(alone, with_future):
        assert {c: before[c] for c in features.HISTORY_FEATURES} == {c: after[c] for c in features.HISTORY_FEATURES}


def test_same_second_is_not_the_past(spark):
    for row in history(spark, tx("10:00:00", 20.0), tx("10:00:00", 40.0)):
        assert row["cust_tx_count_before"] == 0
        assert row["amt_to_cust_mean"] is None


def test_cards_are_independent(spark):
    row = history(spark, tx("10:00:00", 500.0, card=2), tx("10:10:00", 20.0, card=1))[-1]
    assert row["cust_tx_count_before"] == 0
    assert row["is_new_merchant"] == 1   # card 2 already paid this merchant, but not card 1


# ---------- Quality checks ----------
def test_quality_accepts_valid_data(spark):
    features.check_quality(make_bronze(spark, {}, {}))


@pytest.mark.parametrize("bad, message", [
    ({"amt": 0.0}, "amount"),
    ({"amt": -5.0}, "amount"),
    ({"amt": None}, "amount"),
    ({"trans_date_trans_time": "not a date"}, "unreadable date"),
    ({"trans_date_trans_time": "10/03/2020 14:30"}, "unreadable date"),
    ({"dob": "1990-13-45"}, "unreadable date"),
    ({"category": "casino"}, "unknown category"),
    ({"lat": 95.0}, "latitude"),
    ({"merch_lat": -91.0}, "latitude"),
    ({"trans_num": "t0"}, "trans_num"),   # same id as the first row
])
def test_quality_rejects_bad_data(spark, bad, message):
    with pytest.raises(features.DataQualityError, match=message):
        features.check_quality(make_bronze(spark, {}, bad))


# ---------- Silver ----------
def test_birth_date_and_positions_are_not_in_silver():
    assert {"dob", "lat", "long", "merch_lat", "merch_long"} <= set(features.SILVER_DROPPED_COLUMNS)
    assert not set(features.SILVER_DROPPED_COLUMNS) & set(features.FEATURE_COLUMNS)
