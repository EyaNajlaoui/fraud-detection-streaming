"""Shared by all the test files: one Spark session for the whole run."""
import pytest

from src.spark_session import get_spark


def pytest_configure(config):
    # Spark 3.5 uses old functions of Python and pandas: hide the warnings of its own code only
    config.addinivalue_line("filterwarnings", "ignore::DeprecationWarning:pyspark")


@pytest.fixture(scope="session")
def spark():
    session = get_spark("tests")
    session.conf.set("spark.sql.shuffle.partitions", 1)   # tiny data: faster
    yield session
    session.stop()
