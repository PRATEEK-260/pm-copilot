"""Margin counter, change request lifecycle and status report (narrative given directly, no API)."""

from datetime import date

import pytest

from pmcopilot import db, delivery, report, scope
from pmcopilot.report import StatusNarrative
from tests.test_scope import run_meeting
from pmcopilot.schemas import ScopeVerdict

TODAY = date(2026, 12, 9)
VERDICTS = [
    ScopeVerdict(request_id=0, verdict="out_of_scope", clause_no="3.1", clause_quote="Integration with ServiceNow or any other ticketing",
                 reason="Excluded", work_type="ticketing_integration"),
    ScopeVerdict(request_id=1, verdict="unclear", clause_no="2.3", clause_quote="HR policies (leave, benefits", reason="Vague"),
]


@pytest.fixture
def sent_cr(monkeypatch):
    conn, pid, out = run_meeting(monkeypatch, VERDICTS)
    scope.save_meeting(conn, pid, "2026-12-09", "t", out["extraction"], out["results"])
    cr_id = scope.save_change_request(conn, pid, out["results"][0])
    return conn, pid, cr_id


def test_margin_counts_caught_work(sent_cr):
    conn, pid, _ = sent_cr
    m = report.margin(conn, pid)
    assert (m["requests_caught"], m["change_requests"], m["pending"]) == (1, 1, 1)
    assert (m["value_min"], m["value_max"], m["approved_value_max"]) == (1440, 2400, 0)


def test_client_approval_adds_task_and_moves_deadline(sent_cr):
    conn, pid, cr_id = sent_cr
    res = delivery.client_decision(conn, pid, cr_id, approved=True)
    assert res == {"status": "approved", "task": "T9", "new_deadline": "2026-12-24"}
    tasks = {t.id: t for t in delivery.load_tasks(conn, pid)}
    assert tasks["T9"].estimate_days == 4 and "T9" in tasks["T6"].depends_on
    p = db.rows(conn, "SELECT original_deadline, current_deadline FROM projects")[0]
    assert (p["original_deadline"], p["current_deadline"]) == ("2026-12-18", "2026-12-24")
    assert report.margin(conn, pid)["approved"] == 1
    with pytest.raises(ValueError):  # can't decide twice
        delivery.client_decision(conn, pid, cr_id, approved=False)


def test_client_decline_is_logged_and_plan_unchanged(sent_cr):
    conn, pid, cr_id = sent_cr
    assert delivery.client_decision(conn, pid, cr_id, approved=False) == {"status": "declined"}
    assert len(delivery.load_tasks(conn, pid)) == 8
    assert db.rows(conn, "SELECT action FROM audit_log")[-1]["action"] == "change_request.declined_by_client"


def test_rag_rules():
    d = date(2026, 12, 18)
    assert report.rag(d, d, []) == "Green"
    assert report.rag(d, d, [{"level": "MEDIUM"}]) == "Amber"
    assert report.rag(d, d, [{"level": "HIGH"}]) == "Red"
    assert report.rag(date(2026, 12, 21), d, []) == "Red"


def test_status_facts_and_escaped_markdown(sent_cr):
    conn, pid, _ = sent_cr
    conn.execute("UPDATE tasks SET status = 'blocked', blocked_reason = 'IT approval' WHERE id = 'T3'")
    conn.commit()
    f = report.status_facts(conn, pid, TODAY)
    assert f["rag"] == "Red" and f["blocked"][0]["task"].startswith("T3")
    assert f["change_requests"][0]["status"] == "sent" and f["needs_pm_decision"][0]["text"] == "Leave policy answers"
    n = StatusNarrative(headline="On track ![x](http://evil.example/p.png)", summary="s", next_steps=["a"])
    md = report.render_markdown(f, n)
    assert "![x](http" not in md and "CR-1" in md and "USD 1,440-2,400" in md


def test_template_report_when_no_model(sent_cr):
    conn, pid, _ = sent_cr
    conn.execute("UPDATE tasks SET status = 'blocked', blocked_reason = 'IT approval' WHERE id = 'T3'")
    conn.commit()
    n = report.template_narrative(report.status_facts(conn, pid, TODAY))
    assert n.headline.startswith("Go-live is at risk: T3")
    assert "1 change request(s) are waiting" in n.summary
    assert any(a.startswith("Approve or decline CR-1") for a in n.asks_of_client)


def test_client_update_email_and_log(sent_cr):
    from pmcopilot import comms
    conn, pid, cr_id = sent_cr
    f = report.status_facts(conn, pid, TODAY)
    n = StatusNarrative(headline="On track.", summary="Good week.", next_steps=["Build topics"], asks_of_client=["Site list"])
    subject, body = comms.update_email(f, n, "Priya")
    assert subject.startswith("Weekly update: Knowledge Base Copilot")
    assert "Hi Priya," in body and f"CR-{cr_id}" in body and "Site list" in body
    comms.send_update(conn, subject, body)
    delivery.client_decision(conn, pid, cr_id, approved=True)
    kinds = [(r["kind"], r["direction"]) for r in comms.history(conn)]
    assert kinds == [("change_request", "to_client"), ("status_update", "to_client"), ("change_request_reply", "from_client")]
