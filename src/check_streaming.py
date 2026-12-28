"""Phase 2 - End-to-end check of the streaming, with two stops.

Sends the first transactions of the test period to a temporary topic, then runs the real streaming job
three times on it:
  1. stopped cleanly, like Ctrl+C
  2. killed in the middle of a micro-batch, like a crash
  3. until the end of the topic
Then compares the results with the batch ones (silver features + scoring functions of phase 1).

The topic `transactions`, its checkpoint, reports/stream_metrics.csv and PostgreSQL are not touched.

Run:  docker compose exec spark python -m src.check_streaming
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd
from confluent_kafka.admin import AdminClient, NewTopic

from src import config, producer, scoring, streaming_job
from src.features import MODEL_FEATURES

MESSAGES_PER_BATCH = 2000
RESULT_COLUMNS = ["fraud_score", "risk_level", "main_reason"]


# ---------- The streaming job, in its own process ----------
def run_job(folder: Path, stop: str) -> None:
    """Real job, which also saves the scored transactions, and stops itself during its first micro-batch."""
    config.MAX_MESSAGES_PER_BATCH = MESSAGES_PER_BATCH
    config.STREAM_METRICS_PATH = folder / "stream_metrics.csv"
    first_batch = True

    def after_batch(scored: pd.DataFrame, batch_id: int) -> None:
        nonlocal first_batch
        scored.assign(batch_id=batch_id, run=stop).to_pickle(folder / f"{batch_id:03d}_{stop}.pkl")
        if first_batch and stop == "clean":
            os.kill(os.getpid(), signal.SIGINT)    # same as Ctrl+C
        if first_batch and stop == "crash":
            os.kill(os.getpid(), signal.SIGKILL)   # results are ready, but Spark has not validated the batch
        first_batch = False

    streaming_job.main(available_now=stop == "end", after_batch=after_batch, write_db=False)


def start_job(folder: Path, stop: str, env: dict) -> None:
    """Run the job and show only its summary lines. The full log is printed if it fails."""
    log = folder / f"{stop}.log"
    with open(log, "w") as output:
        command = [sys.executable, "-m", "src.check_streaming", "--job", str(folder), "--stop", stop]
        code = subprocess.run(command, env=env, stdout=output, stderr=subprocess.STDOUT).returncode
    text = log.read_text()
    for line in text.splitlines():
        if line.startswith(("streaming started", "batch ", "stopping")):
            print("  " + line, flush=True)
    if code != (-signal.SIGKILL if stop == "crash" else 0):
        raise SystemExit(f"{text}\nthe streaming job failed (exit code {code})")


# ---------- Comparison ----------
def batch_results(n: int) -> pd.DataFrame:
    """The same transactions, with the features computed in batch (silver)."""
    sent = producer.load_transactions(n)["trans_num"]
    silver = pd.read_parquet(
        config.SILVER_PATH, columns=["trans_num", "amt", *[f for f in MODEL_FEATURES if f != "amt"]],
        filters=[("split", "==", "test")],
    )
    silver = silver[silver["trans_num"].isin(sent)]
    return scoring.score_transactions(silver, scoring.load_scorer()).set_index("trans_num")


def compare(folder: Path, n: int) -> bool:
    outputs = pd.concat([pd.read_pickle(f) for f in sorted(folder.glob("*.pkl"))])
    # The micro-batch of the crash is run twice, with the same number: the second result replaces the first
    crashed = outputs[outputs["run"] == "crash"]
    streamed = outputs[outputs["run"] != "crash"]
    replayed = streamed[streamed["batch_id"].isin(crashed["batch_id"])]
    same_replay = set(crashed["trans_num"]) == set(replayed["trans_num"])

    expected = batch_results(n)
    duplicates = int(streamed["trans_num"].duplicated().sum())
    lost = len(set(expected.index) - set(streamed["trans_num"]))
    streamed = streamed.drop_duplicates("trans_num").set_index("trans_num").reindex(expected.index)

    alerts = expected[expected["risk_level"].notna()]
    metrics = pd.read_csv(folder / "stream_metrics.csv")
    checks = {
        "transactions lost": lost,
        "transactions processed twice": duplicates,
        **{f"different {name}": int((streamed[name].fillna("-") != expected[name].fillna("-")).sum()) for name in RESULT_COLUMNS},
        "metrics file: wrong totals": int(
            metrics["batch_id"].duplicated().any()
            or metrics["transactions"].sum() != n
            or metrics["alerts"].sum() != len(alerts)
            or abs(metrics["alerted_amount"].sum() - alerts["amt"].sum()) > 0.01
        ),
        "crashed micro-batch not replayed": int(not same_replay),
    }
    print(f"\nstreaming: {len(outputs) - len(crashed):,} transactions, {int(streamed['risk_level'].notna().sum())} alerts")
    print(f"batch:     {len(expected):,} transactions, {len(alerts)} alerts\n")
    for name, value in checks.items():
        print(f"{'OK  ' if value == 0 else 'FAIL'}  {name}: {value}")
    return not any(checks.values())


def main(n: int) -> None:
    topic = f"streaming_check_{int(time.time())}"   # new name each time: always an empty topic
    env = {**os.environ, "TRANSACTIONS_TOPIC": topic}
    folder = Path(tempfile.mkdtemp())
    admin = AdminClient({"bootstrap.servers": config.KAFKA_BOOTSTRAP})
    try:
        admin.create_topics([NewTopic(topic, num_partitions=3, replication_factor=1)])[topic].result(30)
        print(f"1/4  sending {n:,} transactions to a temporary topic", flush=True)
        subprocess.run([sys.executable, "-m", "src.producer", "--speed", "2000", "--limit", str(n)], env=env, check=True, stdout=subprocess.DEVNULL)
        print("2/4  streaming, then clean stop (Ctrl+C)", flush=True)
        start_job(folder, "clean", env)
        print("3/4  streaming again, then killed in the middle of a micro-batch", flush=True)
        start_job(folder, "crash", env)
        print("4/4  streaming again, until the end", flush=True)
        start_job(folder, "end", env)
        ok = compare(folder, n)
    finally:
        admin.delete_topics([topic])[topic].result(30)
        shutil.rmtree(config.ROOT / "checkpoints" / topic, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
    print("\nRESULT: streaming = batch, nothing lost, nothing twice" if ok else "\nRESULT: PROBLEM, see the FAIL lines")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check that streaming and batch give the same results")
    parser.add_argument("--limit", type=int, default=6000, help="number of transactions")
    parser.add_argument("--job", type=Path, help=argparse.SUPPRESS)    # used by the script itself
    parser.add_argument("--stop", choices=["clean", "crash", "end"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.job:
        run_job(args.job, args.stop)
    else:
        main(args.limit)
