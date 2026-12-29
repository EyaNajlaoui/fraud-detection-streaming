"""Page Real-time: header, 4 indicators, last 30 minutes and latest alerts. Refreshed every 5 s."""
import altair as alt
import psycopg2
import streamlit as st

import queries
import style


def chart(data) -> alt.LayerChart:
    x = alt.X("minute:O", title=None, axis=alt.Axis(labelAngle=0, values=data["minute"].iloc[::5].tolist()))
    alerts = alt.Chart(data).mark_bar(color="#F08A4B", opacity=0.85, size=8).encode(
        x=x, y=alt.Y("alerts:Q", title="Alerts", axis=alt.Axis(tickMinStep=1)), tooltip=["minute", "transactions", "alerts"],
    )
    transactions = alt.Chart(data).mark_line(color="#4361EE", strokeWidth=2.5).encode(
        x=x, y=alt.Y("transactions:Q", title="Transactions / min"), tooltip=["minute", "transactions", "alerts"],
    )
    return (
        alt.layer(alerts, transactions).resolve_scale(y="independent")
        .properties(height=280, background="#FFFFFF")
    )


@st.fragment(run_every=5)
def render(open_alerts) -> None:
    title, subtitle = "Real-time transaction monitoring", "Kafka stream scored by the model, updated continuously."
    try:
        kpis = queries.kpis()
        badge, text = queries.stream_state(queries.streaming_running(), queries.seconds_since_last_batch())
        series = queries.last_30_minutes()
        latest = queries.latest_alerts()
    except psycopg2.Error:
        st.markdown(style.header(title, subtitle, "OFFLINE", "Database unreachable"), unsafe_allow_html=True)
        st.error("PostgreSQL does not answer. Start it with: docker compose up -d postgres")
        return

    st.markdown(style.header(title, subtitle, badge, text), unsafe_allow_html=True)
    rate = "—" if kpis["alert_rate"] is None else f"{kpis['alert_rate']:.2%}"
    latency = "—" if kpis["latency_s"] is None else f"{kpis['latency_s']:.1f} s"
    cards = [
        style.card("pulse", "Transactions / minute", f"{kpis['per_minute']:,}", "scored in the last 60 seconds"),
        style.card("bell", "Alerts (last hour)", f"{kpis['alerts']:,}", f"{kpis['high']:,} of them high risk", orange=True),
        style.card("shield", "Alert rate", rate, f"{kpis['alerts']:,} alerts / {kpis['hour_total']:,} transactions, last hour"),
        style.card("scale", "Fraud amount detected", f"&#36;{kpis['amount']:,.0f}",
                   "flagged in the last hour, not all confirmed", orange=True),
        style.card("clock", "Scoring latency", latency, "from event to score, last 60 seconds"),
    ]
    st.markdown(f'<div class="cards">{"".join(cards)}</div>', unsafe_allow_html=True)

    left, right = st.columns([3, 2])
    with left, st.container(border=True):
        st.markdown(
            '<div class="h2">Last 30 minutes</div><div class="legend">'
            '<span style="color:#4361EE">━</span> Transactions / min &nbsp; <span style="color:#F08A4B">■</span> Alerts</div>',
            unsafe_allow_html=True,
        )
        st.altair_chart(chart(series), use_container_width=True)
    with right, st.container(border=True):
        st.markdown('<div class="h2">Latest alerts</div>', unsafe_allow_html=True)
        if latest.empty:
            st.info("No alert yet. Start the streaming job and the producer.")
        else:
            st.markdown(style.alerts_table(latest), unsafe_allow_html=True)
        if st.button("View all →", key="view_all"):
            open_alerts()
