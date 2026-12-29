"""Klyrisk, the live fraud alerts dashboard (Streamlit).

Run: docker compose up -d dashboard   ->   http://localhost:8501

Files: queries.py (the data), style.py (the design), views/ (the pages).
"""
import psycopg2
import streamlit as st

import queries
import style
from src import alerts_sink
from views import alerts, mlops, model, realtime, test_transaction

PAGES = {
    "Real-time": ":material/monitoring:",
    "Alerts": ":material/notifications:",
    "Model & SHAP": ":material/bar_chart:",
    "Test a transaction": ":material/tune:",
    "MLOps": ":material/autorenew:",
}

st.set_page_config(page_title="Klyrisk", page_icon="🔎", layout="wide")
st.markdown(style.CSS, unsafe_allow_html=True)
st.session_state.setdefault("page", "Real-time")


@st.cache_resource
def database_ready() -> bool:
    alerts_sink.ensure_tables()   # adds the columns a newer version needs
    return True


try:
    database_ready()
except (RuntimeError, psycopg2.Error):
    pass   # PostgreSQL stopped: each page says it


def go(page: str) -> None:
    st.session_state.page = page


def open_alerts() -> None:
    go("Alerts")
    st.rerun()


@st.fragment(run_every=5)
def pipeline_status() -> None:
    services = [
        ("Redpanda", queries.redpanda_up()),
        ("Spark streaming", queries.streaming_running()),
        ("PostgreSQL", queries.postgres_up()),
    ]
    lines = "".join(
        f'<div><span style="color:{"#5EE0A8" if up else "#FFB26B"} !important">●</span> '
        f'{name}: {"running" if up else "stopped"}</div>'
        for name, up in services
    )
    st.markdown(f'<div class="status"><b>Pipeline status</b>{lines}</div>', unsafe_allow_html=True)


with st.sidebar:
    st.markdown(style.LOGO, unsafe_allow_html=True)
    for name, icon in PAGES.items():
        active = st.session_state.page == name
        st.button(name, icon=icon, type="primary" if active else "secondary",
                  use_container_width=True, on_click=go, args=(name,))
    pipeline_status()

if st.session_state.page == "Real-time":
    realtime.render(open_alerts)
elif st.session_state.page == "Alerts":
    alerts.render()
elif st.session_state.page == "Model & SHAP":
    model.render()
elif st.session_state.page == "Test a transaction":
    test_transaction.render()
else:
    mlops.render()
