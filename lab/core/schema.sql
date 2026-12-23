-- Schema version 2. Change only with a migration and a PRAGMA user_version bump.
CREATE TABLE IF NOT EXISTS batches (
    id          TEXT PRIMARY KEY,   -- the --batch name; resuming reuses it
    created_at  TEXT NOT NULL,
    bench       TEXT NOT NULL,
    split       TEXT NOT NULL,
    config_json TEXT NOT NULL       -- harnesses, repeats, seed, client, task ids
);

CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY,
    batch_id            TEXT NOT NULL REFERENCES batches(id),
    task_id             TEXT NOT NULL,
    task_hash           TEXT NOT NULL,
    bench               TEXT NOT NULL,
    split               TEXT NOT NULL,
    harness             TEXT NOT NULL,
    harness_version     TEXT NOT NULL,
    harness_hash        TEXT NOT NULL,
    repeat              INTEGER NOT NULL,
    seed                INTEGER,
    status              TEXT NOT NULL CHECK (status IN ('running', 'done', 'infra_error')),
    passed              INTEGER,    -- NULL until done
    score               REAL,
    error_type          TEXT,
    review_flag         INTEGER NOT NULL DEFAULT 0,
    client              TEXT NOT NULL,
    model_id            TEXT,
    model_file_hash     TEXT,
    engine              TEXT,
    engine_version      TEXT,
    context_length      INTEGER,
    settings_json       TEXT NOT NULL,
    thinking            INTEGER,    -- detected from output; NULL = no model output
    steps               INTEGER,
    total_time_s        REAL,
    ttft_s              REAL,
    tokens_read         INTEGER,
    tokens_written      INTEGER,
    tokens_reprocessed  INTEGER,
    cost_usd            REAL,
    transcript_path     TEXT,       -- relative to the lab root
    details_json        TEXT,
    started_at          TEXT NOT NULL,
    finished_at         TEXT,
    -- Times a healthy server answered this run with an error. Kept across retries.
    server_failures     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (batch_id, task_id, harness, harness_version, repeat)
);

CREATE TABLE IF NOT EXISTS model_hashes (
    path    TEXT PRIMARY KEY,
    size    INTEGER NOT NULL,
    mtime   REAL NOT NULL,
    sha256  TEXT NOT NULL
);
