"""Phase 3 - Tests of the dashboard queries (temporary schema of PostgreSQL, your tables are not touched).

Run:  docker compose exec spark python -m pytest -q tests/test_dashboard.py
"""
import sys

import pytest

from src import alerts_sink, config
from src.features import MODEL_FEATURES
from tests.test_alerts_sink import batch, url  # noqa: F401  (url is a fixture)

sys.path.insert(0, str(config.ROOT / "dashboard"))
import queries  # noqa: E402
import results  # noqa: E402
import simulator  # noqa: E402


def test_live_only_when_transactions_are_recent():
    assert queries.stream_state(True, 3) == ("LIVE", "Stream active · Last update: just now")
    assert queries.stream_state(True, 200) == ("WAITING", "No new transactions · Last update: 3 min ago")
    assert queries.stream_state(False, None) == ("OFFLINE", "Stream stopped · Last update: never")


def test_empty_database(url):  # noqa: F811
    assert queries.kpis(url) == {"per_minute": 0, "alerts": 0, "high": 0, "alert_rate": None, "latency_s": None}
    assert queries.seconds_since_last_batch(url) is None
    assert len(queries.last_30_minutes(url)) == 30
    assert queries.latest_alerts(url=url).empty


def test_numbers_after_one_batch(url):  # noqa: F811
    alerts_sink.write_batch(*batch(), url=url)
    assert queries.kpis(url) == {"per_minute": 2, "alerts": 1, "high": 1, "alert_rate": 0.5, "latency_s": 6.5}
    assert queries.last_30_minutes(url)[["transactions", "alerts"]].sum().tolist() == [2, 1]
    assert queries.latest_alerts(url=url)["id"].tolist() == ["a1"]


def test_alert_list_filters_and_detail(url):  # noqa: F811
    alerts_sink.write_batch(*batch(), url=url)
    rows, total = queries.alerts(url=url)
    assert total == 1 and rows["trans_num"].tolist() == ["a1"]
    assert queries.alerts(url=url, risk="MEDIUM")[1] == 0
    assert queries.alerts(url=url, min_amount=1000)[1] == 0
    assert queries.alerts(url=url, category="shopping_net", status="NEW")[1] == 1
    detail = queries.alert_detail("a1", url=url)
    assert detail["card_last4"] == "4567" and detail["shap_values"][0]["feature"] == "amount"
    assert "is_fraud_label" not in detail


def test_analyst_decision_is_saved(url):  # noqa: F811
    alerts_sink.write_batch(*batch(), url=url)
    queries.review_alert("a1", "FALSE_POSITIVE", url=url)
    assert queries.alert_detail("a1", url=url)["status"] == "FALSE_POSITIVE"
    with pytest.raises(ValueError):
        queries.review_alert("a1", "NEW", url=url)


def test_confusion_matrix_matches_the_saved_results():
    metrics = results.load_metrics()
    cases = results.confusion(metrics)
    period, model = metrics["periods"]["test"], metrics["test"]["xgboost_tuned"]
    assert sum(cases.values()) == period["rows"]
    assert cases["caught"] + cases["false_alerts"] == model["n_alerts"]
    assert cases["caught"] / model["n_alerts"] == pytest.approx(model["precision"])


FORM = {
    "amt": 900.0, "category": "shopping_net", "hour": 23, "day": "Sunday", "age": 40, "city_pop": 1000,
    "count_1h": 1, "count_24h": 3, "sum_24h": 1500.0, "usual_amount": 60.0, "minutes": 10.0,
}


def test_form_gives_the_features_of_the_model():
    row = simulator.build_row(FORM)
    assert list(row.columns) == MODEL_FEATURES
    first = row.iloc[0]
    assert (first["day_of_week"], first["is_night"], first["cat_shopping_net"]) == (6, 1, 1)
    assert (first["amt_to_cust_mean"], first["secs_since_last_tx"]) == (15.0, 600.0)
    assert simulator.to_form(first) == FORM


def test_impossible_history_is_refused():
    assert simulator.check(FORM) == []
    assert simulator.check({**FORM, "count_1h": 5})
    assert simulator.check({**FORM, "sum_24h": 0.0})
    assert simulator.check({**FORM, "minutes": 2000.0})
    first_purchase = {**FORM, "count_1h": 0, "count_24h": 0, "sum_24h": 0.0, "usual_amount": 0.0, "minutes": 0.0}
    assert simulator.check(first_purchase) == []
    assert simulator.build_row(first_purchase)["amt_to_cust_mean"].isna().all()


def test_feedback_counts_the_decisions(url):  # noqa: F811
    alerts_sink.write_batch(*batch(), url=url)
    assert queries.feedback(url=url) == {"confirmed": 0, "false_positives": 0, "waiting": 1}
    assert queries.latest_reviews(url=url).empty
    queries.review_alert("a1", "CONFIRMED_FRAUD", url=url)
    assert queries.feedback(url=url) == {"confirmed": 1, "false_positives": 0, "waiting": 0}
    assert queries.latest_reviews(url=url)["id"].tolist() == ["a1"]
