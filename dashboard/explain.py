"""Rule-based text: fixed Python rules turn SHAP values and observed values into sentences.

No language model is used. The sentences describe how the model computed its score; they do not
say that a transaction is a fraud.
"""
from src import config

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def duration(seconds) -> str:
    if seconds is None:
        return "first purchase"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.0f} days"


# reason (as saved by scoring.py) -> (key of the context, format)
_FORMATS = {
    "money spent in 24 h": ("sum_24h", lambda v: f"${v:,.2f} before"),
    "number of transactions in 24 h": ("count_24h", lambda v: f"{v:.0f} before"),
    "number of transactions in 1 h": ("count_1h", lambda v: f"{v:.0f} before"),
    "hour": ("hour", lambda v: f"{v:.0f} h"),
    "night": ("hour", lambda v: f"{'yes' if v >= config.NIGHT_START_HOUR or v < config.NIGHT_END_HOUR else 'no'}, {v:.0f} h"),
    "amount vs usual amount": ("amt_to_cust_mean", lambda v: f"{v:.1f}× usual"),
    "age": ("age", lambda v: f"{v:.0f} years"),
    "city size": ("city_pop", lambda v: f"{v:,.0f} inhabitants"),
    "day of the week": ("day_of_week", lambda v: DAYS[int(v)]),
}


def observed(reason: str, context, category: str, amount: float) -> str:
    """The real value of a feature, as text. "—" when it was not saved (old alerts)."""
    if reason == "amount":
        return f"${amount:,.2f}"
    if reason == "category":
        return category
    context = context or {}
    if reason == "time since the last transaction":
        return duration(context["secs_since_last_tx"]) if "secs_since_last_tx" in context else "—"
    key, fmt = _FORMATS.get(reason, (None, None))
    value = context.get(key)
    return "—" if value is None else fmt(value)


def with_values(items: list, context, category: str, amount: float) -> list:
    return [{**item, "observed": observed(item["feature"], context, category, amount)} for item in items or []]


def _listing(items: list) -> str:
    parts = [f"{i['feature']}" + ("" if i["observed"] == "—" else f" ({i['observed']})") for i in items]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def interpretation(items: list) -> list:
    """Sentences about one transaction. items come from with_values()."""
    up = sorted((i for i in items if i["value"] > 0), key=lambda i: -i["value"])
    down = sorted((i for i in items if i["value"] < 0), key=lambda i: i["value"])
    sentences = []
    if up:
        sentences.append(f"The factor that raises the score most is {_listing(up[:1])}.")
    else:
        sentences.append("None of the strongest factors raises the score.")
    if up[1:]:
        sentences.append(f"The score is also raised by {_listing(up[1:3])}.")
    if down:
        sentences.append(f"The score is lowered by {_listing(down[:2])}.")
    sentences.append("This explains the model's score, it does not prove fraud.")
    return sentences


def model_summary(model: dict, rule: dict) -> list:
    """Sentences about the test results, computed from reports/metrics.json."""
    ratio = rule["n_alerts"] / model["n_alerts"]
    saved = 1 - model["cost"] / rule["cost"]
    return [
        f"The model catches {model['recall']:.1%} of the frauds: {1 - model['recall']:.1%} are missed.",
        f"{model['precision']:.1%} of its alerts are real frauds: {1 - model['precision']:.1%} are false alarms.",
        f"Compared with the amount rule, it raises {ratio:.1f} times fewer alerts and its total cost is {saved:.0%} lower.",
    ]
