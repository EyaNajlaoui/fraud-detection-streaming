"""Design of the Klyrisk prototype: colours, fonts, cards and icons."""
from html import escape

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;700&display=swap');
.stApp { background:#F5F6FA; color:#111827; font-family:Inter,sans-serif; }
header[data-testid="stHeader"] { background:transparent; }
.block-container { padding-top:2.2rem; max-width:1400px; }
section[data-testid="stSidebar"] { background:#0B1033; }
section[data-testid="stSidebar"] * { color:#FFFFFF; }
section[data-testid="stSidebar"] button { justify-content:flex-start; border:none; border-radius:10px; min-height:44px; }
section[data-testid="stSidebar"] button[kind="secondary"] { background:transparent; }
section[data-testid="stSidebar"] button[kind="secondary"] * { color:#B9C2E8; }
section[data-testid="stSidebar"] button[kind="secondary"]:hover { background:rgba(255,255,255,0.08); }
section[data-testid="stSidebar"] button[kind="primary"] { background:#4361EE; }
.brand { display:flex; align-items:center; gap:10px; margin-bottom:18px; }
.brand b { font-family:'Space Grotesk',sans-serif; font-size:21px; display:block; line-height:1.1; }
.brand span { font-size:12px; color:#A9B4E6 !important; }
.status { background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:14px; font-size:13px; line-height:1.9; margin-top:24px; }
.title { font-family:'Space Grotesk',sans-serif; font-size:30px; font-weight:700; color:#0B1033; line-height:1.2; }
.sub { font-size:14px; color:#5B6275; margin-top:4px; }
.head { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
.pill { display:flex; align-items:center; gap:8px; background:#FFFFFF; border:1px solid #E5E8F0; border-radius:999px; padding:8px 16px; font-size:13px; }
.dot { width:9px; height:9px; border-radius:50%; display:inline-block; }
.pulse { animation:pulse 1.2s ease-in-out infinite alternate; }
@keyframes pulse { from { opacity:.3 } to { opacity:1 } }
@media (prefers-reduced-motion: reduce) { .pulse { animation:none } }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:16px; margin:8px 0; }
.card { background:#FFFFFF; border:1px solid #E5E8F0; border-radius:16px; padding:18px 20px; }
.kicon { width:40px; height:40px; border-radius:10px; display:flex; align-items:center; justify-content:center; background:#EEF1FE; color:#4361EE; }
.kicon.orange { background:#FFF1E6; color:#C2410C; }
.label { font-size:13px; color:#5B6275; margin-top:14px; }
.value { font-family:'Space Grotesk',sans-serif; font-size:32px; font-weight:700; color:#0B1033; margin-top:4px; }
.value.orange { color:#C2410C; }
.note { font-size:13px; color:#5B6275; }
.h2 { font-family:'Space Grotesk',sans-serif; font-size:18px; font-weight:700; color:#0B1033; }
.legend { font-size:12px; color:#5B6275; }
[data-testid="stColumn"] [data-testid="stVerticalBlockBorderWrapper"], [data-testid="column"] [data-testid="stVerticalBlockBorderWrapper"] { background:#FFFFFF; border-radius:16px; }
table.alerts { width:100%; border-collapse:collapse; font-size:14px; border:none; }
table.alerts th, table.alerts td, table.alerts tr { border:none !important; }
table.alerts th { text-align:left; font-size:12px; color:#5B6275; padding:8px 6px; }
table.alerts td { padding:11px 6px; }
table.alerts tr + tr td { border-top:1px solid #EDEFF5 !important; }
table.alerts td.id { font-family:'Space Grotesk',sans-serif; font-weight:700; color:#4361EE; }
.badge { padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700; }
.HIGH { background:#FFEDD5; color:#9A3412; }
.MEDIUM { background:#FEF3C7; color:#854D0E; }
.th { font-size:12px; font-weight:700; color:#5B6275; }
.td { font-size:13px; padding-bottom:14px; white-space:nowrap; }
.score { font-family:'Space Grotesk',sans-serif; font-size:44px; font-weight:700; color:#0B1033; }
.facts { display:grid; grid-template-columns:1fr 1fr; gap:10px 14px; font-size:13px; margin:6px 0 14px; }
.facts span { display:block; color:#5B6275; }
.shap { font-size:13px; margin-bottom:9px; }
.shap div:first-child { display:flex; justify-content:space-between; }
.track { height:8px; background:#F0F2F8; border-radius:4px; margin-top:4px; overflow:hidden; }
.track div { height:100%; border-radius:4px; }
.matrix { display:grid; grid-template-columns:110px 1fr 1fr; gap:8px; font-size:13px; margin-top:14px; align-items:center; }
.matrix .axis { color:#5B6275; font-weight:600; text-align:center; }
.cell { border-radius:12px; padding:18px 8px; text-align:center; }
.cell b { display:block; font-family:'Space Grotesk',sans-serif; font-size:24px; }
.imp { display:grid; grid-template-columns:190px 1fr 44px; gap:10px; align-items:center; font-size:13px; margin-top:12px; }
.panel { margin-top:16px; }
.steps { display:flex; flex-wrap:wrap; gap:10px; margin-top:14px; }
.step { flex:1 1 150px; border:1px dashed #C7CEE3; border-radius:12px; padding:14px; font-size:12px; color:#5B6275; }
.step b { display:block; font-size:14px; color:#111827; margin:4px 0; }
table.compare { width:100%; background:#FFFFFF; border-radius:16px; font-size:14px; }
</style>
"""

_PATHS = {
    "trend": '<polyline points="3 17 9 11 13 15 21 7"/><polyline points="15 7 21 7 21 13"/>',
    "target": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    "scale": '<path d="M12 3v18"/><path d="M5 7h14"/><path d="M5 7l-3 7a4 4 0 0 0 6 0z"/><path d="M19 7l-3 7a4 4 0 0 0 6 0z"/>',
    "pulse": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "bell": '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
}

LOGO = (
    '<div class="brand"><svg width="36" height="36" viewBox="0 0 32 32"><rect width="32" height="32" rx="9" fill="#4361EE"/>'
    '<circle cx="14.5" cy="14.5" r="6" stroke="#fff" stroke-width="2.6" fill="none"/>'
    '<path d="M19 19l5 5" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/></svg>'
    '<div><b>Klyrisk</b><span>See risk clearly</span></div></div>'
)

_BADGE_COLORS = {"LIVE": "#16A34A", "WAITING": "#D97706", "OFFLINE": "#94A3B8"}


SPACE = '<div style="height:18px"></div>'   # keeps the content inside its white frame


def icon(name: str) -> str:
    return (
        '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{_PATHS[name]}</svg>'
    )


def header(title: str, subtitle: str, badge: str, text: str) -> str:
    pulse = " pulse" if badge == "LIVE" else ""
    return (
        f'<div class="head"><div><div class="title">{title}</div><div class="sub">{subtitle}</div></div>'
        f'<div class="pill"><span class="dot{pulse}" style="background:{_BADGE_COLORS[badge]}"></span>'
        f'<b>{badge}</b> {text}</div></div>'
    )


def card(icon_name: str, label: str, value: str, note: str, orange: bool = False) -> str:
    tone = " orange" if orange else ""
    return (
        f'<div class="card"><div class="kicon{tone}">{icon(icon_name)}</div><div class="label">{label}</div>'
        f'<div class="value{tone}">{value}</div><div class="note">{note}</div></div>'
    )


def alerts_table(alerts) -> str:
    rows = "".join(
        f'<tr><td class="id">{escape(row.id)}</td><td>{row.time}</td><td><b>{row.score:.2f}</b></td>'
        f'<td><span class="badge {row.risk}">{row.risk.title()}</span></td></tr>'
        for row in alerts.itertuples(index=False)
    )
    return f'<table class="alerts"><tr><th>ID</th><th>Detected at</th><th>Score</th><th>Risk</th></tr>{rows}</table>'


def shap_bars(values: list) -> str:
    """Orange pushes the score towards fraud, blue towards normal. Width relative to the strongest."""
    biggest = max((abs(item["value"]) for item in values), default=0) or 1
    return "".join(
        f'<div class="shap"><div><span>{escape(item["feature"].capitalize())}</span><b>{item["value"]:+.2f}</b></div>'
        f'<div class="track"><div style="width:{abs(item["value"]) / biggest:.0%};'
        f'background:{"#F08A4B" if item["value"] > 0 else "#7B93F5"}"></div></div></div>'
        for item in values
    )


def alert_detail(alert: dict) -> str:
    # Every merchant of the simulated data starts with "fraud_", fraud or not: not shown to the analyst
    merchant = escape(alert["merchant"].removeprefix("fraud_"))
    distance = alert["distance_km"]
    facts = [
        ("Card", f'•••• {escape(alert["card_last4"])}'),
        ("Amount", f'&#36;{alert["amount"]:,.2f}'),
        ("Merchant", merchant),
        ("Category", escape(alert["category"])),
        ("Transaction time", alert["time"]),
        ("Distance from home", "—" if distance is None or distance != distance else f"{distance:.0f} km"),
    ]
    grid = "".join(f"<div><span>{label}</span><b>{value}</b></div>" for label, value in facts)
    return (
        f'<div class="head"><div class="h2">Details {escape(alert["trans_num"][:8])}</div>'
        f'<span class="badge {alert["risk"]}">{alert["risk"].title()}</span></div>'
        f'<div><span class="score">{alert["score"]:.2f}</span> <span class="note">fraud probability</span></div>'
        f'<div class="facts">{grid}</div><div class="h2" style="font-size:14px;margin-bottom:10px">Why this score? (SHAP values)</div>'
        f'{shap_bars(alert["shap_values"] or [])}'
        '<div class="note" style="font-size:12px">Orange pushes toward “fraud”. Blue pushes toward “normal”.</div>' + SPACE
    )


def title(name: str, subtitle: str) -> str:
    return f'<div class="title">{name}</div><div class="sub" style="margin-bottom:10px">{subtitle}</div>'


def confusion(cases: dict) -> str:
    def cell(key: str, label: str, background: str, color: str) -> str:
        return f'<div class="cell" style="background:{background};color:{color}"><b>{cases[key]:,}</b>{label}</div>'

    return (
        '<div class="matrix"><div></div><div class="axis">Predicted: normal</div><div class="axis">Predicted: fraud</div>'
        '<div class="axis">Actual: normal</div>'
        + cell("normal", "true negatives", "#EEF1FE", "#0B1033")
        + cell("false_alerts", "false positives", "#FEF3C7", "#854D0E")
        + '<div class="axis">Actual: fraud</div>'
        + cell("missed", "missed frauds", "#FFEDD5", "#9A3412")
        + cell("caught", "frauds caught", "#0B1033", "#FFFFFF")
        + "</div>" + SPACE
    )


def importance_bars(table) -> str:
    biggest = table["mean_abs_shap"].max()
    return "".join(
        f'<div class="imp"><span>{escape(row.name)}</span><div class="track">'
        f'<div style="width:{row.mean_abs_shap / biggest:.0%};background:#4361EE"></div></div>'
        f'<b>{row.mean_abs_shap:.2f}</b></div>'
        for row in table.itertuples(index=False)
    ) + SPACE


def comparison(model: dict, rule: dict, rule_amount: float, review_cost: float) -> str:
    lines = [
        ("Alerts", "n_alerts", "{:,}"), ("Recall", "recall", "{:.1%}"), ("Precision", "precision", "{:.1%}"),
        ("First fraud of a card caught", "first_fraud_recall", "{:.1%}"),
        ("Fraud amount caught", "fraud_amount_caught_share", "{:.1%}"),
        (f"Cost (missed frauds + &#36;{review_cost:.0f} per alert)", "cost", "&#36;{:,.0f}"),
    ]
    rows = "".join(
        f"<tr><td>{label}</td><td><b>{fmt.format(model[key])}</b></td><td>{fmt.format(rule[key])}</td></tr>"
        for label, key, fmt in lines
    )
    return (
        '<div class="card"><div class="h2">Model vs simple rule</div><table class="alerts">'
        f"<tr><th>Test period</th><th>XGBoost</th><th>Rule: amount ≥ &#36;{rule_amount:,.2f}</th></tr>{rows}</table></div>"
    )


def result(outcome: dict, threshold: float) -> str:
    score, risk = outcome["score"], outcome["risk"]
    text = "&lt; 0.01" if score < 0.01 else f"{score:.2f}"
    colour = {"HIGH": "#C2410C", "MEDIUM": "#D97706"}.get(risk, "#94A3B8")
    badge = f'<span class="badge {risk}">{risk.title()}</span>' if risk else '<span class="badge" style="background:#EEF0F6">No alert</span>'
    verdict = f"This transaction would raise a {risk} alert." if risk else "No alert: this transaction is considered normal."
    return (
        f'<div class="head"><div class="h2">Result</div>{badge}</div>'
        f'<div><span class="score">{text}</span> <span class="note">fraud probability</span></div>'
        f'<div class="track" style="height:10px"><div style="width:{score:.1%};background:{colour}"></div></div>'
        f'<p><b>{verdict}</b><br><span class="note">Alert from {threshold:.2f}</span></p>'
        '<div class="h2" style="font-size:14px;margin-bottom:10px">What drives the score (SHAP)</div>'
        f'{shap_bars(outcome["shap"])}'
        '<div class="note" style="font-size:12px">Orange pushes toward “fraud”. Blue pushes toward “normal”.</div>' + SPACE
    )


def reviews_table(reviews, statuses: dict) -> str:
    head = '<div class="card panel"><div class="h2">Latest decisions</div>'
    if reviews.empty:
        return head + '<p class="note">No decision yet. Review an alert on the Alerts page.</p></div>'
    rows = "".join(
        f'<tr><td class="id">{escape(row.id)}</td><td>{row.reviewed}</td><td>&#36;{row.amount:,.2f}</td>'
        f"<td><b>{row.score:.2f}</b></td><td>{statuses[row.status]}</td></tr>"
        for row in reviews.itertuples(index=False)
    )
    return (
        head + '<table class="alerts"><tr><th>ID</th><th>Reviewed</th><th>Amount</th><th>Score</th><th>Decision</th></tr>'
        f"{rows}</table></div>"
    )


def roadmap() -> str:
    """The retraining pipeline of phase 4: shown as planned, with no invented run, date or version."""
    steps = [
        ("Collect feedback", "reviewed alerts from PostgreSQL"), ("Build the dataset", "features + new labels"),
        ("Train XGBoost", "run tracked in MLflow"), ("Evaluate", "compare with the current model"),
        ("Publish", "only if it is better"),
    ]
    boxes = "".join(
        f'<div class="step">0{number}<b>{name}</b>{detail}</div>' for number, (name, detail) in enumerate(steps, 1)
    )
    return (
        '<div class="card panel"><div class="h2">Weekly retraining (Airflow, MLflow)</div>'
        f'<div class="note">Coming in phase 4: not built yet.</div><div class="steps">{boxes}</div></div>'
    )
