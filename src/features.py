"""Phase 1 - Feature engineering (shared by the batch pipeline and the streaming job).

Steps, in the order used by ingest.py:
    1. RAW_SCHEMA              explicit Spark schema of the Sparkov CSV
    2. clean_raw()             parse the dates, drop the personal columns       -> bronze
    3. check_quality()         raise DataQualityError if the data is not valid
    4. add_base_features()     features computed from the row alone
    5. add_history_features()  card history, using ONLY earlier transactions    -> silver

add_base_features() uses no window, so it also works on a stream (phase 2).
"""
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType, IntegerType, LongType, StringType, StructField, StructType,
)

from src import config

# ---------- Schema ----------
# With an explicit schema Spark does not scan the file to guess the types.
# The order must be the order of the CSV columns. The dates are read as text and converted in
# clean_raw(), so that check_quality() can count the ones that could not be read.
RAW_SCHEMA = StructType([
    StructField("row_index", LongType()),            # first CSV column, it has no name
    StructField("trans_date_trans_time", StringType()),
    StructField("cc_num", LongType()),
    StructField("merchant", StringType()),
    StructField("category", StringType()),
    StructField("amt", DoubleType()),
    StructField("first", StringType()),
    StructField("last", StringType()),
    StructField("gender", StringType()),
    StructField("street", StringType()),
    StructField("city", StringType()),
    StructField("state", StringType()),
    StructField("zip", StringType()),
    StructField("lat", DoubleType()),
    StructField("long", DoubleType()),
    StructField("city_pop", IntegerType()),
    StructField("job", StringType()),
    StructField("dob", StringType()),
    StructField("trans_num", StringType()),
    StructField("unix_time", LongType()),
    StructField("merch_lat", DoubleType()),
    StructField("merch_long", DoubleType()),
    StructField("is_fraud", IntegerType()),
])

# Dropped before anything is written to the lake (privacy and fairness)
PERSONAL_COLUMNS = ["first", "last", "street", "gender", "job", "zip", "city"]
# row_index is only a line number; unix_time is shifted by several years, trans_ts replaces it
USELESS_COLUMNS = ["row_index", "unix_time"]
# Kept in bronze to compute age and distance_km, then dropped from silver. The merchants of a card
# are spread around the customer's home, so their average position would reveal the address.
SILVER_DROPPED_COLUMNS = ["dob", "lat", "long", "merch_lat", "merch_long"]

# ---------- Model inputs (28 features) ----------
CATEGORY_FEATURES = [f"cat_{c}" for c in config.CATEGORIES]
BASE_FEATURES = [
    "amt", "city_pop", "hour_of_day", "day_of_week", "is_night", "age", "distance_km",
] + CATEGORY_FEATURES
HISTORY_FEATURES = [
    "cust_tx_count_1h", "cust_tx_count_24h", "cust_amt_sum_24h", "cust_tx_count_before",
    "amt_to_cust_mean", "secs_since_last_tx", "is_new_merchant",
]
FEATURE_COLUMNS = BASE_FEATURES + HISTORY_FEATURES     # the 28 columns of silver
MODEL_FEATURES = [c for c in FEATURE_COLUMNS if c not in config.EXCLUDED_FEATURES]   # used by the model
TARGET = "is_fraud"

EARTH_RADIUS_KM = 6371.0


class DataQualityError(ValueError):
    """Raised when the data breaks at least one quality rule."""


# ---------- Bronze ----------
def clean_raw(df: DataFrame) -> DataFrame:
    """Parse the dates and drop the personal and useless columns.

    A date that cannot be read becomes null; check_quality() then reports it.
    """
    return (
        df.withColumn("trans_ts", F.to_timestamp("trans_date_trans_time", "yyyy-MM-dd HH:mm:ss"))
        .withColumn("dob", F.to_date("dob", "yyyy-MM-dd"))
        .drop("trans_date_trans_time", *PERSONAL_COLUMNS, *USELESS_COLUMNS)
    )


def check_quality(df: DataFrame) -> None:
    """Raise DataQualityError, listing every broken rule and its number of rows.

    A null value also breaks the rule: a number Spark could not read is null.
    """
    valid_rows = {
        "amount missing or <= 0": F.col("amt") > 0,
        "unreadable date (trans_ts or dob)": F.col("trans_ts").isNotNull() & F.col("dob").isNotNull(),
        "unknown category": F.col("category").isin(config.CATEGORIES),
        "invalid latitude (lat or merch_lat)":
            F.col("lat").between(-90, 90) & F.col("merch_lat").between(-90, 90),
    }
    # One pass over the data: for each rule, count the rows where it is false or null
    counts = df.agg(*[
        F.count(F.when(~F.coalesce(is_valid, F.lit(False)), 1)).alias(rule)
        for rule, is_valid in valid_rows.items()
    ]).first().asDict()

    counts["duplicated or missing trans_num"] = (
        df.groupBy("trans_num").count()
        .filter((F.col("count") > 1) | F.col("trans_num").isNull())
        .count()
    )

    errors = [f"{rule}: {n}" for rule, n in counts.items() if n > 0]
    if errors:
        raise DataQualityError("Data quality check failed -> " + " | ".join(errors))


# ---------- Silver: features of the row itself ----------
def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km between two points (Spark columns, in degrees)."""
    dlat = F.radians(lat2 - lat1)
    dlon = F.radians(lon2 - lon1)
    a = (
        F.pow(F.sin(dlat / 2), 2)
        + F.cos(F.radians(lat1)) * F.cos(F.radians(lat2)) * F.pow(F.sin(dlon / 2), 2)
    )
    return 2 * EARTH_RADIUS_KM * F.asin(F.sqrt(a))


def add_base_features(df: DataFrame) -> DataFrame:
    """Time, age, distance and category. amt and city_pop are already columns."""
    hour = F.hour("trans_ts")
    df = df.withColumns({
        "hour_of_day": hour,
        "day_of_week": F.weekday("trans_ts"),   # 0 = Monday ... 6 = Sunday
        "is_night": (
            (hour >= config.NIGHT_START_HOUR) | (hour < config.NIGHT_END_HOUR)
        ).cast("int"),
        # full years between birth and purchase
        "age": F.floor(F.months_between("trans_ts", "dob") / 12).cast("int"),
        "distance_km": haversine_km(
            F.col("lat"), F.col("long"), F.col("merch_lat"), F.col("merch_long")
        ),
    })
    return df.withColumns({
        f"cat_{c}": (F.col("category") == c).cast("int") for c in config.CATEGORIES
    })


# ---------- Silver: card history ----------
def add_history_features(df: DataFrame) -> DataFrame:
    """History of the card (cc_num) before each transaction.

    No leakage: every window is ordered by time in seconds and ends at -1, i.e. one second BEFORE
    the current transaction. The current row, the future, and other transactions of the card in
    the same second are therefore never used.

    For the first transaction of a card, the counts and the sum are 0, while amt_to_cust_mean and
    secs_since_last_tx stay null: there is no history to compare with (XGBoost accepts nulls).
    """
    df = df.withColumn("_ts", F.col("trans_ts").cast("long"))

    card = Window.partitionBy("cc_num").orderBy("_ts")
    last_1h = card.rangeBetween(-config.SHORT_WINDOW_SECONDS, -1)
    last_24h = card.rangeBetween(-config.LONG_WINDOW_SECONDS, -1)
    before = card.rangeBetween(Window.unboundedPreceding, -1)
    same_merchant_before = (
        Window.partitionBy("cc_num", "merchant").orderBy("_ts")
        .rangeBetween(Window.unboundedPreceding, -1)
    )

    return df.withColumns({
        "cust_tx_count_1h": F.count("*").over(last_1h),
        "cust_tx_count_24h": F.count("*").over(last_24h),
        "cust_amt_sum_24h": F.coalesce(F.sum("amt").over(last_24h), F.lit(0.0)),
        "cust_tx_count_before": F.count("*").over(before),
        "amt_to_cust_mean": F.col("amt") / F.avg("amt").over(before),
        "secs_since_last_tx": F.col("_ts") - F.max("_ts").over(before),
        "is_new_merchant": (F.count("*").over(same_merchant_before) == 0).cast("int"),
    }).drop("_ts")
