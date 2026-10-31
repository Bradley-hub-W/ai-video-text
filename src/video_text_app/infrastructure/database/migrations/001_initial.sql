-- Schema v1: local-first metadata for tasks, stages, sources, attachments,
-- transcript segments, findings and export artifacts.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id          TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    status           TEXT NOT NULL,
    progress         REAL NOT NULL DEFAULT 0,
    current_stage    TEXT,
    request_json     TEXT NOT NULL,
    result_json      TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    started_at       TEXT,
    finished_at      TEXT,
    error_json       TEXT,
    errors_json      TEXT NOT NULL DEFAULT '[]',
    warnings_json    TEXT NOT NULL DEFAULT '[]',
    cancel_requested INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_tasks_status_created
    ON tasks(status, created_at DESC);

CREATE TABLE IF NOT EXISTS task_stages (
    task_id        TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    stage          TEXT NOT NULL,
    status         TEXT NOT NULL,
    progress       REAL NOT NULL DEFAULT 0,
    attempt        INTEGER NOT NULL DEFAULT 1,
    started_at     TEXT,
    finished_at    TEXT,
    duration_ms    INTEGER,
    message        TEXT NOT NULL DEFAULT '',
    error_json     TEXT,
    artifacts_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (task_id, stage)
);

CREATE TABLE IF NOT EXISTS video_sources (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id          TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    item_index       INTEGER NOT NULL,
    kind             TEXT NOT NULL,
    original_url     TEXT,
    local_path       TEXT,
    platform         TEXT NOT NULL,
    title            TEXT NOT NULL DEFAULT '',
    author           TEXT NOT NULL DEFAULT '',
    duration_seconds REAL,
    thumbnail_url    TEXT,
    resolved_url     TEXT,
    media_path       TEXT,
    media_hash       TEXT,
    size_bytes       INTEGER,
    metadata_json    TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    UNIQUE (task_id, item_index)
);

CREATE INDEX IF NOT EXISTS idx_video_sources_task ON video_sources(task_id);

CREATE TABLE IF NOT EXISTS attachments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    document_id   TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    file_type     TEXT NOT NULL,
    path          TEXT NOT NULL,
    status        TEXT NOT NULL,
    content       TEXT NOT NULL DEFAULT '',
    chunks_json   TEXT NOT NULL DEFAULT '[]',
    char_count    INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    error_json    TEXT,
    created_at    TEXT NOT NULL,
    UNIQUE (task_id, document_id)
);

CREATE INDEX IF NOT EXISTS idx_attachments_task ON attachments(task_id);

CREATE TABLE IF NOT EXISTS segments (
    task_id       TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    item_index    INTEGER NOT NULL,
    segment_id    TEXT NOT NULL,
    position      INTEGER NOT NULL,
    start_seconds REAL NOT NULL,
    end_seconds   REAL NOT NULL,
    text          TEXT NOT NULL,
    original_text TEXT,
    confidence    REAL,
    language      TEXT,
    speaker       TEXT,
    is_highlight  INTEGER NOT NULL DEFAULT 0,
    edited        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (task_id, item_index, segment_id)
);

CREATE INDEX IF NOT EXISTS idx_segments_lookup
    ON segments(task_id, item_index, start_seconds);

CREATE TABLE IF NOT EXISTS findings (
    task_id      TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    item_index   INTEGER NOT NULL,
    finding_id   TEXT NOT NULL,
    position     INTEGER NOT NULL,
    topic        TEXT NOT NULL,
    summary      TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '[]',
    status       TEXT NOT NULL DEFAULT 'found',
    inference    INTEGER NOT NULL DEFAULT 0,
    category     TEXT NOT NULL DEFAULT '',
    confidence   REAL,
    PRIMARY KEY (task_id, item_index, finding_id)
);

CREATE INDEX IF NOT EXISTS idx_findings_task ON findings(task_id, item_index);

CREATE TABLE IF NOT EXISTS exports (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id        TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    format         TEXT NOT NULL,
    path           TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    schema_version TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_exports_task ON exports(task_id);

-- Internal audit trail for state changes; never contains media or document text.
CREATE TABLE IF NOT EXISTS task_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    event      TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
