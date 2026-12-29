-- Created automatically the first time the postgres container starts.

-- One row per transaction flagged by the model (filled in phase 2-3)
CREATE TABLE IF NOT EXISTS fraud_alerts (
    alert_id        BIGSERIAL PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    trans_num       TEXT        NOT NULL UNIQUE,   -- transaction id: a retried batch cannot duplicate it
    trans_ts        TIMESTAMP   NOT NULL,          -- event time of the transaction
    card_last4      TEXT        NOT NULL,          -- last 4 digits only (never the full card number)
    merchant        TEXT        NOT NULL,
    category        TEXT        NOT NULL,          -- shopping_net, grocery_pos, travel...
    amount          NUMERIC(12, 2) NOT NULL,       -- US dollars
    distance_km     REAL,                          -- customer <-> merchant distance
    fraud_score     REAL        NOT NULL,          -- model probability
    risk_level      TEXT        NOT NULL,          -- HIGH / MEDIUM
    top_reason      TEXT,                          -- main SHAP reason
    shap_values     JSONB,                         -- top SHAP contributions, for the dashboard
    status          TEXT        NOT NULL DEFAULT 'NEW',   -- NEW / UNDER_INVESTIGATION / CONFIRMED_FRAUD / FALSE_POSITIVE
    reviewed_at     TIMESTAMPTZ,                   -- when the analyst gave feedback (phase 4)
    is_fraud_label  SMALLINT                       -- ground truth (simulation only)
);

-- Values of the features when the alert was raised (added after the first version of the table)
ALTER TABLE fraud_alerts ADD COLUMN IF NOT EXISTS context JSONB;

CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON fraud_alerts (created_at);
CREATE INDEX IF NOT EXISTS idx_alerts_risk ON fraud_alerts (risk_level);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON fraud_alerts (status);

-- Aggregated metrics per micro-batch, for the live dashboard
CREATE TABLE IF NOT EXISTS stream_metrics (
    batch_id          BIGINT PRIMARY KEY,
    processed_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    n_transactions    INTEGER NOT NULL,
    n_alerts          INTEGER NOT NULL,
    amount_total      NUMERIC(16, 2) NOT NULL,
    amount_alerted    NUMERIC(16, 2) NOT NULL,
    avg_latency_ms    REAL                           -- event received -> alert written
);
