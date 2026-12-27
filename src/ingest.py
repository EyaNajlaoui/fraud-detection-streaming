"""Phase 1 - Batch ingestion: raw CSVs -> bronze -> silver.

    CSV    -> bronze   dates parsed, personal columns removed, `split` column (train / test)
    bronze             data-quality checks: the job stops here if a rule is broken
    bronze -> silver   all the features, without the birth date and the positions

Both layers are Parquet, partitioned by split.

Run:  docker compose exec spark python -m src.ingest
"""
from functools import reduce

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src import config, features
from src.spark_session import get_spark


def write_layer(df: DataFrame, path) -> None:
    df.write.mode("overwrite").partitionBy("split").parquet(str(path))


def build_bronze(spark: SparkSession) -> DataFrame:
    """Read the two CSVs once, write bronze, then check the quality on the Parquet files."""
    parts = [
        features.clean_raw(
            spark.read.csv(str(path), header=True, schema=features.RAW_SCHEMA)
        ).withColumn("split", F.lit(split))
        for split, path in config.raw_csvs().items()
    ]
    write_layer(reduce(DataFrame.unionByName, parts), config.BRONZE_PATH)

    # Read back from Parquet: much faster than parsing the CSVs again for each check
    bronze = spark.read.parquet(str(config.BRONZE_PATH))
    features.check_quality(bronze)
    return bronze


def build_silver(spark: SparkSession, bronze: DataFrame) -> DataFrame:
    """Add the features and write silver.

    The history is computed on train and test TOGETHER, so that a card keeps its past when the
    test period starts. This is not leakage: the windows only look at earlier transactions.
    """
    silver = features.add_history_features(features.add_base_features(bronze))
    write_layer(silver.drop(*features.SILVER_DROPPED_COLUMNS), config.SILVER_PATH)
    return spark.read.parquet(str(config.SILVER_PATH))


def summarize(df: DataFrame) -> DataFrame:
    """One line per split: rows, frauds, fraud rate, first and last date."""
    return (
        df.groupBy("split")
        .agg(
            F.count("*").alias("rows"),
            F.sum("is_fraud").alias("frauds"),
            F.round(100 * F.avg("is_fraud"), 3).alias("fraud_rate_pct"),
            F.min("trans_ts").alias("first_date"),
            F.max("trans_ts").alias("last_date"),
        )
        .orderBy("first_date")
    )


def main() -> None:
    spark = get_spark("klyrisk-ingest")
    try:
        print("1/2 CSV -> bronze, then quality checks...")
        bronze = build_bronze(spark)
        print(f"    quality checks passed, bronze written in {config.BRONZE_PATH}")

        print("2/2 bronze -> silver (features)...")
        silver = build_silver(spark, bronze)
        print(f"    silver written in {config.SILVER_PATH}")

        summarize(silver).show(truncate=False)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
