CREATE TABLE sources (
    name TEXT PRIMARY KEY,
    contract TEXT NOT NULL,
    cursor INTEGER NOT NULL DEFAULT 0 CHECK (cursor >= 0),
    checked_at TEXT,
    success_at TEXT,
    failure TEXT,
    batches INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0
) STRICT;

CREATE TABLE observations (
    receipt INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL REFERENCES sources(name),
    position INTEGER NOT NULL CHECK (position > 0),
    event_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    entity TEXT NOT NULL,
    effective TEXT NOT NULL,
    recorded TEXT NOT NULL,
    rank INTEGER NOT NULL,
    data TEXT NOT NULL,
    original TEXT NOT NULL,
    UNIQUE (source, event_id),
    UNIQUE (source, position)
) STRICT;

CREATE INDEX observation_state ON observations
    (kind, entity, effective DESC, rank DESC, source, position DESC);

CREATE TABLE quarantine (
    source TEXT NOT NULL REFERENCES sources(name),
    position INTEGER NOT NULL,
    reason TEXT NOT NULL,
    digest TEXT NOT NULL,
    recorded TEXT NOT NULL,
    PRIMARY KEY (source, position)
) STRICT;

CREATE TABLE users (
    name TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('viewer','analyst','approver','admin')),
    salt BLOB NOT NULL,
    password BLOB NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
) STRICT;

CREATE TABLE sessions (
    digest TEXT PRIMARY KEY,
    user TEXT NOT NULL REFERENCES users(name),
    csrf TEXT NOT NULL,
    expires INTEGER NOT NULL
) STRICT;
CREATE INDEX session_expiry ON sessions(expires);

CREATE TABLE cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_key TEXT NOT NULL,
    title TEXT NOT NULL,
    owner TEXT NOT NULL REFERENCES users(name),
    status TEXT NOT NULL CHECK (status IN ('open','pending','approved','resolved')),
    version INTEGER NOT NULL DEFAULT 1,
    proposed_by TEXT REFERENCES users(name),
    pinned TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE UNIQUE INDEX current_case ON cases(alert_key) WHERE status != 'resolved';

CREATE TABLE decisions (
    case_id INTEGER NOT NULL REFERENCES cases(id),
    version INTEGER NOT NULL,
    actor TEXT NOT NULL REFERENCES users(name),
    action TEXT NOT NULL,
    note TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (case_id,version)
) STRICT;
