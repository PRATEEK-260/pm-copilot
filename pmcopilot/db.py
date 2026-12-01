"""SQLite project store. Every write that matters goes through audit()."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    client TEXT,
    start_date TEXT NOT NULL,
    original_deadline TEXT NOT NULL,
    current_deadline TEXT NOT NULL,
    hourly_rate REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sow_clauses (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    clause_no TEXT NOT NULL,
    text TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('in_scope','exclusion','assumption','other')),
    section TEXT
);
CREATE TABLE IF NOT EXISTS rate_card (
    work_type TEXT PRIMARY KEY,
    description TEXT,
    min_hours REAL NOT NULL,
    max_hours REAL NOT NULL,
    role TEXT NOT NULL,
    hourly_rate REAL NOT NULL,
    insert_before TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT NOT NULL,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL,
    role TEXT,
    owner TEXT,
    phase TEXT,
    estimate_days REAL NOT NULL,
    sow_clause TEXT,
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','blocked','done')),
    blocked_reason TEXT,
    PRIMARY KEY (project_id, id)
);
CREATE TABLE IF NOT EXISTS dependencies (
    project_id INTEGER NOT NULL,
    task_id TEXT NOT NULL,
    depends_on_id TEXT NOT NULL,
    PRIMARY KEY (project_id, task_id, depends_on_id)
);
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    date TEXT,
    transcript TEXT NOT NULL,
    minutes_json TEXT
);
CREATE TABLE IF NOT EXISTS action_items (
    id INTEGER PRIMARY KEY,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    text TEXT NOT NULL,
    owner TEXT,
    owner_side TEXT CHECK (owner_side IN ('client','supplier')),
    due TEXT,
    linked_task_id TEXT
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    speaker TEXT,
    source_quote TEXT NOT NULL,
    text TEXT NOT NULL,
    verdict TEXT CHECK (verdict IN ('in_scope','out_of_scope','unclear')),
    clause_no TEXT,
    clause_quote TEXT,
    reason TEXT,
    retrieval_score REAL,
    work_type TEXT,
    est_hours_min REAL,
    est_hours_max REAL
);
CREATE TABLE IF NOT EXISTS change_requests (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    request_ids TEXT NOT NULL,
    hours_min REAL, hours_max REAL,
    cost_min REAL, cost_max REAL,
    days_added INTEGER,
    new_end_date TEXT,
    email_draft TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent','approved','declined'))
);
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL,
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    change_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
    approved_by TEXT
);
CREATE TABLE IF NOT EXISTS scope_versions (
    id INTEGER PRIMARY KEY,
    version INTEGER NOT NULL,
    proposal_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent','revision_requested','approved')),
    client_reply TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS client_log (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('to_client','from_client')),
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS team (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL,
    days_per_week INTEGER NOT NULL DEFAULT 5 CHECK (days_per_week BETWEEN 1 AND 5)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    before TEXT,
    after TEXT,
    created_at TEXT NOT NULL
);
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def audit(conn: sqlite3.Connection, actor: str, action: str, before=None, after=None) -> None:
    """Append-only history of every agent action and PM approval."""
    conn.execute(
        "INSERT INTO audit_log (actor, action, before, after, created_at) VALUES (?,?,?,?,?)",
        (actor, action, _dump(before), _dump(after), datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()


def _dump(v) -> str | None:
    return None if v is None else json.dumps(v, default=str)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def rows(conn: sqlite3.Connection, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]
