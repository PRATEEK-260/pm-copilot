"""Load a SOW + rate card into the store. Code only, no LLM."""

import csv
import re
import sqlite3
from datetime import date
from pathlib import Path

from . import config, db
from .sow import parse_sow


def load_rate_card(conn: sqlite3.Connection, path: Path = config.SAMPLE_DIR / "rate_card.csv") -> int:
    with open(path, newline="") as f:
        items = list(csv.DictReader(f))
    conn.executemany(
        "INSERT OR REPLACE INTO rate_card VALUES (:work_type,:description,:min_hours,:max_hours,:role,:hourly_rate,:insert_before)",
        items,
    )
    conn.commit()
    return len(items)


def sow_title(sow_text: str) -> str:
    """'# Statement of Work: Knowledge Base Copilot' -> 'Knowledge Base Copilot'."""
    first = next((l.strip() for l in sow_text.splitlines() if l.startswith("# ")), "# Project")
    return first[2:].split(":", 1)[-1].strip()[:80] or "Project"


def create_project_from_sow(conn: sqlite3.Connection, sow_text: str) -> int:
    meta, clauses = parse_sow(sow_text)
    m = re.search(r"\d+(?:\.\d+)?", meta.get("blended rate for changes", ""))
    rate = float(m.group()) if m else 60.0
    cur = conn.execute(
        "INSERT INTO projects (name, client, start_date, original_deadline, current_deadline, hourly_rate) VALUES (?,?,?,?,?,?)",
        (
            sow_title(sow_text),
            meta.get("client", ""),
            meta["start date"],
            meta["go-live date"],
            meta["go-live date"],
            rate,
        ),
    )
    pid = cur.lastrowid
    assert pid is not None
    conn.executemany(
        "INSERT INTO sow_clauses (project_id, clause_no, text, type, section) VALUES (?,?,?,?,?)",
        [(pid, c.clause_no, c.text, c.type, c.section) for c in clauses],
    )
    conn.commit()
    db.audit(conn, "system", "project.created_from_sow", after={"project_id": pid, "clauses": len(clauses)})
    return pid


def load_team(conn: sqlite3.Connection, path: Path = config.SAMPLE_DIR / "team.csv") -> int:
    with open(path, newline="") as f:
        people = list(csv.DictReader(f))
    conn.executemany("INSERT OR REPLACE INTO team (name, role, days_per_week) VALUES (:name, :role, :days_per_week)", people)
    conn.commit()
    return len(people)


def load_sample(conn: sqlite3.Connection) -> int:
    load_rate_card(conn)
    load_team(conn)
    return create_project_from_sow(conn, (config.SAMPLE_DIR / "sow.md").read_text())


def check_sow(sow_text: str) -> list[str]:
    """Problems that stop an uploaded SOW from becoming a project. Empty list = usable."""
    meta, clauses = parse_sow(sow_text)
    problems = []
    for key in ("start date", "go-live date"):
        try:
            date.fromisoformat(meta.get(key, ""))
        except ValueError:
            problems.append(f'Add a line "{key.capitalize()}: YYYY-MM-DD" above the first section.')
    if not any(c.type == "in_scope" for c in clauses):
        problems.append('Add an "In scope" section with numbered clauses like "2.1 ...".')
    return problems


def load_sow(conn: sqlite3.Connection, sow_text: str) -> int:
    problems = check_sow(sow_text)
    if problems:
        raise ValueError(" ".join(problems))
    load_rate_card(conn)
    load_team(conn)
    return create_project_from_sow(conn, sow_text)
