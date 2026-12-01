"""Everything said to and heard from the client, in one log, and the weekly client update email.

The demo never sends real email: an approved message is logged as sent, which is what the PM would then send.
"""

import sqlite3

from . import config, db


def log_client(conn: sqlite3.Connection, kind: str, direction: str, subject: str, body: str) -> None:
    conn.execute("INSERT INTO client_log (kind, direction, subject, body, created_at) VALUES (?,?,?,?,?)",
                 (kind, direction, subject, body, db.now()))
    conn.commit()


def history(conn: sqlite3.Connection) -> list[dict]:
    return db.rows(conn, "SELECT * FROM client_log ORDER BY id")


def client_contact(conn: sqlite3.Connection) -> str:
    """Who we write to: the contact from the signed proposal, if there is one."""
    from .proposal import versions  # local import: proposal imports this module
    signed = [v for v in versions(conn) if v["status"] == "approved"]
    return signed[-1]["proposal"].client_contact if signed else "team"


def update_email(facts: dict, narrative, contact: str) -> tuple[str, str]:
    """The weekly client update, built by code from the status report: the model's words, code's numbers."""
    tasks = facts["tasks"]
    done, total = len(tasks["done"]), sum(len(v) for v in tasks.values())
    pending = [c for c in facts["change_requests"] if c["status"] == "sent"]
    parts = [f"Hi {contact},", "", narrative.headline, "", narrative.summary, "",
             f"Where we are: {done} of {total} tasks done. Go-live agreed {facts['deadline']}, "
             f"projected {facts['projected_end']}.", ""]
    if facts["risks"]:
        parts += ["Risks:"] + [f"  • {r['text']}" for r in facts["risks"]] + [""]
    if pending:
        parts += ["Waiting for your decision:"] + [
            f"  • CR-{c['id']}: {c['request']} ({c['cost']}, +{c['days_added']} working days)" for c in pending] + [""]
    if narrative.asks_of_client:
        parts += ["What we need from you:"] + [f"  • {a}" for a in narrative.asks_of_client] + [""]
    parts += ["Next steps:"] + [f"  • {s}" for s in narrative.next_steps] + ["", "Best regards,", config.PM_NAME, config.SUPPLIER]
    return f"Weekly update: {facts['project']} ({facts['today']})", "\n".join(parts)


def send_update(conn: sqlite3.Connection, subject: str, body: str, approved_by: str = "PM") -> None:
    log_client(conn, "status_update", "to_client", subject, body)
    db.audit(conn, approved_by, "client_update.sent", after={"subject": subject})
