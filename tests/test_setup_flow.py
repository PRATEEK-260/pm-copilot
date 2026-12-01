"""Setup flow without calling the API: the LLM step is replaced by the reference plan."""

import json

from pmcopilot import config, db, delivery, graph, project, sow
from pmcopilot.schemas import PlanDraft


def reference_draft() -> PlanDraft:
    return PlanDraft.model_validate(json.loads((config.SAMPLE_DIR / "reference_plan.json").read_text()))


def test_sow_parsing():
    meta, clauses = sow.parse_sow((config.SAMPLE_DIR / "sow.md").read_text())
    assert meta["go-live date"] == "2026-12-18"
    types = {c.clause_no: c.type for c in clauses}
    assert types["2.3"] == "in_scope" and types["3.1"] == "exclusion" and types["4.1"] == "assumption"


def test_quote_must_appear_in_clause():
    clause = "Integration with ServiceNow or any other ticketing or IT service management system."
    assert sow.quote_in_clause("integration with  ServiceNow", clause)
    assert not sow.quote_in_clause("ServiceNow integration is excluded", clause)
    assert not sow.quote_in_clause("ServiceNow", clause)  # too short to count as a citation


def test_setup_graph_and_approval(monkeypatch):
    conn = db.connect(":memory:")
    pid = project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses")
    monkeypatch.setattr(delivery, "draft_plan", lambda *a, **k: reference_draft())

    out = graph.SETUP_GRAPH.invoke({"project": proj, "clauses": clauses, "trace": []})
    assert "error" not in out
    assert out["warnings"] == []
    assert str(out["schedule"].end_date) == "2026-12-18"
    assert out["trace"][-1]["step"] == "critical_path"

    delivery.approve_plan(conn, pid, out["draft"])
    assert len(delivery.load_tasks(conn, pid)) == 8
    assert db.rows(conn, "SELECT action FROM audit_log")[-1]["action"] == "plan.approved"


def test_plan_citing_excluded_clause_is_flagged():
    conn = db.connect(":memory:")
    project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses")
    draft = reference_draft()
    draft.tasks[2].sow_clause = "3.1"
    _, warnings = delivery.check_plan(draft, clauses, proj)
    assert any("excluded clause 3.1" in w for w in warnings)


def test_overlong_plan_is_revised_until_it_fits(monkeypatch):
    conn = db.connect(":memory:")
    project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses")
    too_long = reference_draft()
    too_long.tasks[3].estimate_days = 7  # T4 on the critical path -> 13 days
    calls = []
    monkeypatch.setattr(delivery, "draft_plan", lambda *a, **k: too_long)
    monkeypatch.setattr(delivery, "revise_plan", lambda *a, **k: calls.append(a[4]) or reference_draft())

    out = graph.SETUP_GRAPH.invoke({"project": proj, "clauses": clauses, "trace": []})
    assert out["revisions"] == 1 and out["warnings"] == []
    assert any("after the SOW go-live date" in w for w in calls[0])


def test_revision_loop_stops_after_max(monkeypatch):
    conn = db.connect(":memory:")
    project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses")
    bad = reference_draft()
    bad.tasks[3].estimate_days = 7
    monkeypatch.setattr(delivery, "draft_plan", lambda *a, **k: bad)
    monkeypatch.setattr(delivery, "revise_plan", lambda *a, **k: bad)

    out = graph.SETUP_GRAPH.invoke({"project": proj, "clauses": clauses, "trace": []})
    assert out["revisions"] == graph.MAX_REVISIONS
    assert out["warnings"]  # left for the PM to see


def test_plan_with_bad_or_duplicate_task_ids_is_rejected():
    import pytest
    from pmcopilot.schedule import ScheduleError

    conn = db.connect(":memory:")
    project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses")
    for bad_id in ["![x](http://evil.example/p.png)", "T1"]:  # markdown payload, then a duplicate of T1
        draft = reference_draft()
        draft.tasks[1].id = bad_id
        draft.tasks[2].depends_on = [bad_id]
        with pytest.raises(ScheduleError):
            delivery.check_plan(draft, clauses, proj)
