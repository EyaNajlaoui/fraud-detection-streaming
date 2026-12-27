"""Phase 2 - Card history in streaming.

Window functions do not work on a stream, so Spark keeps a small state for each card (cc_num) and
updates it at each micro-batch. The values are the same as features.add_history_features() in batch:
only the transactions at least one second BEFORE the current one count.

Warm start: at the beginning of the test period the cards already have a past (train period). It is
summarized in a small snapshot, used when a card appears in the stream for the first time.

Build the snapshot (once, after src.ingest):  docker compose exec spark python -m src.customer_state
"""
from dataclasses import astuple, dataclass, field
from functools import lru_cache
from typing import Iterator, Optional

import pandas as pd
from pyspark.sql import DataFrame
from pyspark.sql.streaming.state import GroupState, GroupStateTimeout
from pyspark.sql.types import ArrayType, DoubleType, LongType, StructField, StructType

from src import config

# History features used by the model (the two others are in config.EXCLUDED_FEATURES)
STREAM_HISTORY_SCHEMA = StructType([
    StructField("cust_tx_count_1h", LongType()),
    StructField("cust_tx_count_24h", LongType()),
    StructField("cust_amt_sum_24h", DoubleType()),
    StructField("amt_to_cust_mean", DoubleType()),
    StructField("secs_since_last_tx", LongType()),
])


@dataclass
class CardState:
    """What we remember about a card. The times are in seconds.

    Transactions of the same second must not count for each other, even if they arrive in two
    different micro-batches. So the totals stop just before last_ts: the transactions made exactly
    at last_ts are only in the recent lists, and join the totals when a later one arrives.
    """
    count_before: int = 0                # transactions before last_ts
    sum_before: float = 0.0              # their total amount
    previous_ts: Optional[int] = None    # time of the last one before last_ts
    last_ts: Optional[int] = None        # time of the most recent transaction
    recent_ts: list = field(default_factory=list)    # transactions of the last 24 h, oldest first
    recent_amt: list = field(default_factory=list)


# Same fields as CardState, in the same order
STATE_SCHEMA = StructType([
    StructField("count_before", LongType()),
    StructField("sum_before", DoubleType()),
    StructField("previous_ts", LongType()),
    StructField("last_ts", LongType()),
    StructField("recent_ts", ArrayType(LongType())),
    StructField("recent_amt", ArrayType(DoubleType())),
])


def add_transaction(state: CardState, ts: int, amt: float) -> tuple:
    """History of the card before this transaction, then remember it. Changes the state.

    Returns the values of STREAM_HISTORY_SCHEMA, in the same order.
    """
    if state.last_ts is not None:
        # The topic keeps the order inside a card. If a message were late anyway, it would be
        # treated as arriving now, because the older history is no longer available.
        ts = max(ts, state.last_ts)

    if state.last_ts is not None and ts > state.last_ts:
        for old_ts, old_amt in zip(state.recent_ts, state.recent_amt):
            if old_ts == state.last_ts:
                state.count_before += 1
                state.sum_before += old_amt
        state.previous_ts = state.last_ts

        # Forget what is older than 24 h
        kept = [(t, a) for t, a in zip(state.recent_ts, state.recent_amt) if t >= ts - config.LONG_WINDOW_SECONDS]
        state.recent_ts = [t for t, _ in kept]
        state.recent_amt = [a for _, a in kept]

    past = [(t, a) for t, a in zip(state.recent_ts, state.recent_amt) if t < ts]
    history = (
        sum(t >= ts - config.SHORT_WINDOW_SECONDS for t, _ in past),
        len(past),
        float(sum(a for _, a in past)),
        amt / (state.sum_before / state.count_before) if state.count_before else None,
        ts - state.previous_ts if state.previous_ts is not None else None,
    )

    state.last_ts = ts
    state.recent_ts.append(ts)
    state.recent_amt.append(amt)
    return history


# ---------- Snapshot of the train period ----------
def to_seconds(times: pd.Series) -> pd.Series:
    return times.astype("datetime64[s]").astype("int64")


def build_snapshot() -> pd.DataFrame:
    """State of every card at the end of the train period, computed with the same function."""
    train = pd.read_parquet(
        config.BRONZE_PATH, columns=["cc_num", "trans_ts", "amt"], filters=[("split", "==", "train")]
    ).sort_values("trans_ts", kind="stable")
    train["ts"] = to_seconds(train["trans_ts"])

    rows = []
    for card, group in train.groupby("cc_num"):
        state = CardState()
        for ts, amt in zip(group["ts"].tolist(), group["amt"].tolist()):
            add_transaction(state, ts, amt)
        rows.append((card, *astuple(state)))
    snapshot = pd.DataFrame(rows, columns=["cc_num", *STATE_SCHEMA.names])
    snapshot["previous_ts"] = snapshot["previous_ts"].astype("Int64")   # integer, can be empty

    config.SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    snapshot.to_parquet(config.SNAPSHOT_PATH, index=False)
    return snapshot


@lru_cache(maxsize=1)
def load_snapshot() -> dict:
    """Snapshot by card number. Each Python worker of Spark reads the file only once."""
    return {
        row.cc_num: row
        for row in pd.read_parquet(config.SNAPSHOT_PATH).itertuples(index=False)
    }


def first_state(card: int) -> CardState:
    """State of a card seen for the first time in the stream: its train history, or nothing."""
    saved = load_snapshot().get(card)
    if saved is None:
        return CardState()
    return CardState(
        saved.count_before, saved.sum_before, None if pd.isna(saved.previous_ts) else int(saved.previous_ts),
        saved.last_ts, saved.recent_ts.tolist(), saved.recent_amt.tolist(),
    )


# ---------- Streaming ----------
def update_card(key: tuple, chunks: Iterator[pd.DataFrame], group_state: GroupState) -> Iterator[pd.DataFrame]:
    """Called by Spark for each card that has new transactions in the micro-batch."""
    if group_state.exists:
        state = CardState(*group_state.get)
        state.recent_ts, state.recent_amt = list(state.recent_ts), list(state.recent_amt)
    else:
        state = first_state(key[0])

    rows = pd.concat(list(chunks)).sort_values("trans_ts", kind="stable", ignore_index=True)
    history = [
        add_transaction(state, ts, amt)
        for ts, amt in zip(to_seconds(rows["trans_ts"]).tolist(), rows["amt"].tolist())
    ]
    group_state.update(astuple(state))

    history = pd.DataFrame(history, columns=STREAM_HISTORY_SCHEMA.names)
    history["amt_to_cust_mean"] = history["amt_to_cust_mean"].astype("float64")
    history["secs_since_last_tx"] = history["secs_since_last_tx"].astype("Int64")   # can be empty
    yield pd.concat([rows, history], axis=1)


def add_history_state(stream: DataFrame) -> DataFrame:
    """Streaming version of features.add_history_features(): adds the 5 history columns."""
    return stream.groupBy("cc_num").applyInPandasWithState(
        update_card,
        outputStructType=StructType(stream.schema.fields + STREAM_HISTORY_SCHEMA.fields),
        stateStructType=STATE_SCHEMA,
        outputMode="append",
        timeoutConf=GroupStateTimeout.NoTimeout,
    )


if __name__ == "__main__":
    print(f"snapshot of {len(build_snapshot())} cards written in {config.SNAPSHOT_PATH}")
