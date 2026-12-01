"""Plain-English updates without the API: the LLM's tool calls are given directly."""

from datetime import date

from pmcopilot import db, delivery, graph, project
from tests.test_schedule import DEADLINE, START, reference_plan
from tests.test_setup_flow import reference_draft

TODAY = date(2026, 12, 9)
BLOCK_T4 = [{"name": "update_task", "args": {"task_id": "T4", "status": "blocked", "blocked_reason": "Waiting for content owner"}}]


def test_blocking_a_critical_task_adds_high_risk():
    pv = delivery.preview_update(reference_plan(), BLOCK_T4, START, DEADLINE, TODAY)
    assert pv["rejected"] == []
    assert pv["changes"][0].startswith("T4 Build HR and IT topics: todo → blocked")
    assert [(r["level"], r["rule"], r["task"]) for r in pv["new_risks"]] == [("HIGH", "blocked_on_critical_path", "T4")]
    assert pv["end_after"] == pv["end_before"]


def test_unknown_task_and_dependency_are_rejected_by_code():
    calls = [
        {"name": "update_task", "args": {"task_id": "T99", "status": "done"}},
        {"name": "add_task", "args": {"name": "X", "role": "developer", "estimate_days": 1, "depends_on": ["T42"], "phase": "build"}},
    ]
    pv = delivery.preview_update(reference_plan(), calls, START, DEADLINE, TODAY)
    assert len(pv["rejected"]) == 2 and len(pv["plan"]) == 8


def test_new_estimate_and_new_task_move_go_live():
    calls = [
        {"name": "update_task", "args": {"task_id": "T4", "estimate_days": 6}},
        {"name": "add_task", "args": {"name": "Extra review", "role": "consultant", "estimate_days": 1, "depends_on": ["T8"], "phase": "go_live"}},
    ]
    pv = delivery.preview_update(reference_plan(), calls, START, DEADLINE, TODAY)
    assert pv["plan"][-1].id == "T9"
    assert pv["end_after"] == date(2026, 12, 23)  # +2 days on T4, +1 day after go-live
    assert any(r["rule"] == "projected_end_after_deadline" for r in pv["new_risks"])


def test_preview_saves_nothing_and_apply_saves(monkeypatch):
    conn = db.connect(":memory:")
    pid = project.load_sample(conn)
    delivery.approve_plan(conn, pid, reference_draft())
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    tasks = delivery.load_tasks(conn, pid)
    monkeypatch.setattr(delivery, "interpret_update", lambda *a, **k: BLOCK_T4)

    out = graph.UPDATE_GRAPH.invoke({"text": "content is late", "project": proj, "tasks": tasks, "today": TODAY, "trace": []})
    assert [s["kind"] for s in out["trace"]] == ["tool_call", "tool"]
    assert all(t.status == "todo" for t in delivery.load_tasks(conn, pid))  # preview only

    delivery.save_update(conn, pid, "content is late", out["calls"], tasks, out["preview"]["plan"])
    t4 = next(t for t in delivery.load_tasks(conn, pid) if t.id == "T4")
    assert (t4.status, t4.blocked_reason) == ("blocked", "Waiting for content owner")
    assert db.rows(conn, "SELECT action FROM audit_log")[-1]["action"] == "plan.update_applied"
    assert db.rows(conn, "SELECT status FROM proposals")[0]["status"] == "approved"


def test_add_task_with_markup_or_bad_fields_is_rejected():
    base = {"estimate_days": 1, "depends_on": ["T8"]}
    calls = [
        {"name": "add_task", "args": {**base, "name": "<img src=x onerror=alert(1)>", "role": "developer", "phase": "build"}},
        {"name": "add_task", "args": {**base, "name": "x" * 200, "role": "developer", "phase": "build"}},
        {"name": "add_task", "args": {**base, "name": "Extra review", "role": "hacker", "phase": "build"}},
        {"name": "add_task", "args": {**base, "name": "Extra review", "role": "consultant", "phase": "later"}},
    ]
    pv = delivery.preview_update(reference_plan(), calls, START, DEADLINE, TODAY)
    assert len(pv["rejected"]) == 4 and len(pv["plan"]) == 8


def test_assign_task_checks_the_team():
    calls = [{"name": "assign_task", "args": {"task_id": "T4", "owner": "Rohan Iyer"}},
             {"name": "assign_task", "args": {"task_id": "T5", "owner": "Someone New"}}]
    pv = delivery.preview_update(reference_plan(), calls, START, DEADLINE, TODAY, team=["Rohan Iyer", "Neha Kapoor"])
    assert [t.owner for t in pv["plan"] if t.id == "T4"] == ["Rohan Iyer"]
    assert pv["rejected"] == ["assign_task: Someone New is not on the team"]
