-- Layers:  raw   every row of every file, never changed
--          ref   lookups (SKU master, combos, statuses, SKU links)
--          core  one row per order line, newest version, cleaned
--          mart  what dashboards read, replaced only after all checks pass
--          meta  the log of runs and checks

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ref;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS build;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS meta;

CREATE SEQUENCE IF NOT EXISTS raw.file_seq;
CREATE SEQUENCE IF NOT EXISTS meta.run_seq;

CREATE TABLE IF NOT EXISTS raw.files (
    file_id     INTEGER PRIMARY KEY DEFAULT nextval('raw.file_seq'),
    file_name   TEXT NOT NULL,
    portal      TEXT NOT NULL,             -- or Stock / Production
    file_date   DATE NOT NULL,
    fingerprint TEXT NOT NULL,             -- hash of the content
    row_count   INTEGER NOT NULL,
    status      TEXT NOT NULL,             -- loaded / rejected
    reason      TEXT,
    run_id      INTEGER NOT NULL,
    seen_at     TIMESTAMP DEFAULT current_timestamp,
    -- The date is part of the key: a production file can be the same two days in a row.
    UNIQUE (portal, file_date, fingerprint)
);

CREATE TABLE IF NOT EXISTS raw.order_lines (
    file_id     INTEGER NOT NULL,
    portal      TEXT NOT NULL,
    row_no      INTEGER NOT NULL,
    order_id    TEXT,                      -- empty for portals that send daily totals
    line_id     TEXT,
    order_ts_text TEXT,                    -- exactly as written in the file
    order_ts    TIMESTAMP,                 -- Indian time
    portal_code TEXT,
    qty         DOUBLE,
    amount      DOUBLE,
    discount    DOUBLE,
    status_text TEXT,
    ship_state  TEXT
);

CREATE TABLE IF NOT EXISTS raw.stock (
    file_id   INTEGER NOT NULL,
    row_no    INTEGER NOT NULL,
    sku       TEXT,
    available INTEGER,
    damaged   INTEGER
);

CREATE TABLE IF NOT EXISTS raw.production_orders (
    file_id  INTEGER NOT NULL,
    row_no   INTEGER NOT NULL,
    po_no    TEXT,
    sku      TEXT,
    issued   INTEGER,
    received INTEGER,
    status   TEXT                          -- Open / Closed / Cancelled
);

CREATE TABLE IF NOT EXISTS meta.runs (
    run_id         INTEGER PRIMARY KEY,
    started_at     TIMESTAMP DEFAULT current_timestamp,
    as_of          DATE,
    files_new      INTEGER,
    files_skipped  INTEGER,
    files_rejected INTEGER,
    raw_rows_new   INTEGER,
    published      BOOLEAN,                -- sales tables updated
    plan_published BOOLEAN                 -- production plan updated
);

CREATE TABLE IF NOT EXISTS meta.check_results (
    run_id    INTEGER,
    check_name TEXT,
    severity  TEXT,                        -- block / block plan / warn
    problems  INTEGER,
    detail    TEXT
);
