"""Page Alerts: filtered list, detail of the selected alert with its SHAP values, analyst decision."""
import psycopg2
import streamlit as st

import queries
import style

PAGE_SIZE = 10
WIDTHS = [1.5, 1.3, 1.5, 1.1, 0.7, 1.1, 1.4]


def select(trans_num: str) -> None:
    st.session_state.selected = trans_num


def reset() -> None:
    """A new filter: first page, and select the first alert of the new list."""
    st.session_state.selected = None
    st.session_state.limit = PAGE_SIZE


def more() -> None:
    st.session_state.limit += PAGE_SIZE


def review(trans_num: str, status: str) -> None:
    queries.review_alert(trans_num, status)


def filters() -> dict:
    risk, category, status, amount, order = st.columns(5)
    values = {
        "risk": risk.selectbox("Risk", ["All", "HIGH", "MEDIUM"], format_func=str.title, on_change=reset, key="f_risk"),
        "category": category.selectbox("Category", ["All", *queries.alert_categories()], on_change=reset, key="f_category"),
        "status": status.selectbox("Status", ["All", *queries.STATUSES],
                                   format_func=lambda s: queries.STATUSES.get(s, s), on_change=reset, key="f_status"),
        "min_amount": amount.number_input("Minimum amount ($)", min_value=0.0, step=50.0, on_change=reset, key="f_amount"),
        "order": order.selectbox("Sort by", list(queries.ORDERS), on_change=reset, key="f_order"),
    }
    return {name: None if value == "All" else value for name, value in values.items()}


def table(rows, total: int) -> None:
    for column, title in zip(st.columns(WIDTHS), ["ID", "Time", "Category", "Amount", "Score", "Risk", "Status"]):
        column.markdown(f'<div class="th">{title}</div>', unsafe_allow_html=True)
    for row in rows.itertuples(index=False):
        columns = st.columns(WIDTHS, vertical_alignment="center")
        columns[0].button(row.trans_num[:8], key=f"row_{row.trans_num}", on_click=select, args=(row.trans_num,),
                          type="primary" if row.trans_num == st.session_state.selected else "secondary")
        cells = [
            row.time, row.category, f"&#36;{row.amount:,.2f}", f"<b>{row.score:.2f}</b>",
            f'<span class="badge {row.risk}">{row.risk.title()}</span>', queries.STATUSES[row.status],
        ]
        for column, cell in zip(columns[1:], cells):
            column.markdown(f'<div class="td">{cell}</div>', unsafe_allow_html=True)
    st.caption(f"{len(rows)} of {total} alerts")
    if total > len(rows):
        st.button("Show more", on_click=more)


def detail(alert: dict) -> None:
    st.markdown(style.alert_detail(alert), unsafe_allow_html=True)
    st.button("Mark under investigation", on_click=review, args=(alert["trans_num"], "UNDER_INVESTIGATION"),
              use_container_width=True, disabled=alert["status"] == "UNDER_INVESTIGATION")
    confirm, dismiss = st.columns(2)
    confirm.button("Confirm fraud", on_click=review, args=(alert["trans_num"], "CONFIRMED_FRAUD"),
                   type="primary", use_container_width=True, disabled=alert["status"] == "CONFIRMED_FRAUD")
    dismiss.button("False positive", on_click=review, args=(alert["trans_num"], "FALSE_POSITIVE"),
                   use_container_width=True, disabled=alert["status"] == "FALSE_POSITIVE")
    st.caption(f"Status: {queries.STATUSES[alert['status']]}")


@st.fragment(run_every=5)
def render() -> None:
    title, subtitle = "Alerts to review", "Select a transaction to see why the model flagged it."
    st.session_state.setdefault("selected", None)
    st.session_state.setdefault("limit", PAGE_SIZE)
    try:
        badge, text = queries.stream_state(queries.streaming_running(), queries.seconds_since_last_batch())
        st.markdown(style.header(title, subtitle, badge, text), unsafe_allow_html=True)
        left, right = st.columns([2.4, 1])
        with left, st.container(border=True):
            st.markdown('<div class="h2">Suspicious transactions</div>', unsafe_allow_html=True)
            chosen = filters()
            rows, total = queries.alerts(limit=st.session_state.limit, **chosen)
            # The first alert is selected once, then the selection does not move when new alerts arrive
            if st.session_state.selected is None and len(rows):
                st.session_state.selected = rows["trans_num"].iloc[0]
            if rows.empty:
                st.info("No alert matches these filters.")
            else:
                table(rows, total)
        with right, st.container(border=True):
            alert = queries.alert_detail(st.session_state.selected) if st.session_state.selected else None
            if alert:
                detail(alert)
            else:
                st.info("No alert selected.")
    except psycopg2.Error:
        st.error("PostgreSQL does not answer. Start it with: docker compose up -d postgres")
