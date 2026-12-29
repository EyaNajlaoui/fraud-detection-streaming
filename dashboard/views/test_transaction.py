"""Page Test a transaction: the score and its explanation change with the form."""
import streamlit as st

import simulator
import style
from src import config, scoring

DEFAULTS = {
    "amt": 45.0, "category": "grocery_pos", "hour": 14, "day": "Tuesday", "age": 40, "city_pop": 50000,
    "count_1h": 0, "count_24h": 2, "sum_24h": 90.0, "usual_amount": 65.0, "minutes": 240.0,
}


@st.cache_resource
def scorer(version: float):
    """version = date of the model file: a retrained model is loaded without restarting."""
    return scoring.load_scorer()


@st.cache_data(show_spinner="Reading two real transactions...")
def examples() -> dict:
    return simulator.examples()


def fill(values: dict) -> None:
    for name, value in values.items():
        st.session_state[f"t_{name}"] = value


def form() -> dict:
    try:
        presets = examples()
    except (FileNotFoundError, OSError, IndexError):
        presets = {}   # no silver data: the form still works
    for column, (label, values) in zip(st.columns(2), presets.items()):
        column.button(label, on_click=fill, args=(values,), use_container_width=True)

    st.button("Reset", on_click=fill, args=(DEFAULTS,))

    for name, value in DEFAULTS.items():
        st.session_state.setdefault(f"t_{name}", value)
    a, b = st.columns(2)
    values = {
        "amt": a.number_input("Amount ($)", min_value=0.0, step=10.0, key="t_amt"),
        "category": b.selectbox("Category", config.CATEGORIES, key="t_category"),
        "hour": a.number_input("Hour (0-23)", min_value=0, max_value=23, key="t_hour"),
        "day": b.selectbox("Day", simulator.DAYS, key="t_day"),
        "age": a.number_input("Customer age", min_value=14, max_value=100, key="t_age"),
        "city_pop": b.number_input("City population", min_value=0, step=1000, key="t_city_pop"),
    }
    st.markdown('<div class="h2" style="font-size:14px">Card history before this purchase</div>', unsafe_allow_html=True)
    a, b = st.columns(2)
    values.update({
        "count_1h": a.number_input("Purchases in the last hour", min_value=0, key="t_count_1h"),
        "count_24h": b.number_input("Purchases in the last 24 h", min_value=0, key="t_count_24h"),
        "sum_24h": a.number_input("Money spent in 24 h ($)", min_value=0.0, step=10.0, key="t_sum_24h"),
        "usual_amount": b.number_input("Usual amount of this card ($)", min_value=0.0, step=10.0,
                                       key="t_usual_amount", help="0 = first purchase of the card"),
        "minutes": a.number_input("Minutes since the last purchase", min_value=0.0, step=5.0, key="t_minutes"),
    })
    return values


def render() -> None:
    st.markdown(style.title("Test a transaction", "Enter a transaction and see its score and explanation."),
                unsafe_allow_html=True)
    try:
        model = scorer(config.MODEL_PATH.stat().st_mtime)
    except Exception as error:   # missing or outdated model files
        st.error(f"Model not available ({error}). Run: docker compose exec spark python -m src.train")
        return
    left, right = st.columns([1.3, 1])
    with left, st.container(border=True):
        st.markdown('<div class="h2">Enter a transaction</div>', unsafe_allow_html=True)
        values = form()
    with right, st.container(border=True):
        errors = simulator.check(values)
        if errors:
            for message in errors:
                st.warning(message)
        else:
            with st.spinner("Scoring..."):
                outcome = simulator.score(values, model)
            st.markdown(
                style.result(outcome, model.threshold, model.high_risk_threshold, values["category"], values["amt"]),
                unsafe_allow_html=True,
            )
    st.caption("Nothing is saved: this page does not create alerts.")
