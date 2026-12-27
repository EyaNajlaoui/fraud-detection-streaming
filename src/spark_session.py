"""One place to create the Spark session with settings that fit a laptop."""
from pyspark.sql import SparkSession

from src import config


def get_spark(app_name: str = "fraud-detection", extra_conf: dict = None) -> SparkSession:
    """extra_conf adds or replaces some settings (used by the streaming job)."""
    builder = (
        SparkSession.builder.appName(app_name)
        .master(config.SPARK_MASTER)
        .config("spark.driver.memory", config.SPARK_DRIVER_MEMORY)
        .config("spark.sql.shuffle.partitions", config.SHUFFLE_PARTITIONS)
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")   # faster toPandas()
        .config("spark.sql.session.timeZone", "UTC")
        # a date in the wrong format becomes null (caught by check_quality) instead of a Spark crash
        .config("spark.sql.legacy.timeParserPolicy", "CORRECTED")
    )
    for key, value in (extra_conf or {}).items():
        builder = builder.config(key, value)
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    return spark
