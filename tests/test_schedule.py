import json
from datetime import date

import pytest

from pmcopilot import config
from pmcopilot.schedule import (
    ScheduleError, Task, compute, get_risks, hours_to_days, insert_task, simulate_change, workday,
)

START, DEADLINE = date(2026, 12, 7), date(2026, 12, 18)


def reference_plan() -> list[Task]:
    data = json.loads((config.SAMPLE_DIR / "reference_plan.json").read_text())
    return [Task(**{k: t[k] for k in ("id", "name", "estimate_days", "depends_on", "phase", "role")}) for t in data["tasks"]]


def test_workday_skips_weekends():
    assert workday(date(2026, 12, 11), 1) == date(2026, 12, 14)  # Fri + 1 -> Mon
    assert workday(date(2026, 12, 12), 0) == date(2026, 12, 14)  # Sat start -> Mon


def test_reference_plan_fits_two_weeks():
    s = compute(reference_plan(), START)
    assert s.project_days == 10
    assert s.end_date == DEADLINE
    assert s.critical_path == ["T1", "T2", "T4", "T5", "T6", "T8"]
    assert s.times["T3"].slack == 2
    assert s.times["T7"].slack == 1


def test_cycle_and_unknown_dependency_rejected():
    with pytest.raises(ScheduleError):
        compute([Task("A", "a", 1, ["B"]), Task("B", "b", 1, ["A"])], START)
    with pytest.raises(ScheduleError):
        compute([Task("A", "a", 1, ["X"])], START)


def test_hours_to_days_rounds_up_to_half_days():
    assert hours_to_days(32) == 4
    assert hours_to_days(20) == 2.5
    assert hours_to_days(32, people=2) == 2


def test_insert_before_uat_rewires_dependencies():
    plan = insert_task(reference_plan(), Task("NEW", "ServiceNow", 4), "uat")
    by_id = {t.id: t for t in plan}
    assert by_id["NEW"].depends_on == ["T5"]
    assert by_id["T6"].depends_on == ["T5", "NEW"]


def test_servicenow_change_breaks_the_deadline():
    r = simulate_change(reference_plan(), START, DEADLINE, name="ServiceNow integration",
                        hours=32, role="developer", insert_before_phase="uat")
    assert r["days_added"] == 4
    assert r["new_end_date"] == "2026-12-24"
    assert r["on_critical_path"] is True
    assert r["deadline_missed"] is True
    assert r["working_days_late"] == 4
    assert set(r["affected_tasks"]) == {"T6", "T8"}


def test_small_change_absorbed_by_slack_adds_nothing():
    plan = reference_plan()
    plan.append(Task("T9", "Optional polish", 1, ["T2"], phase="polish"))
    r = simulate_change(plan, START, DEADLINE, name="Tiny", hours=4, role="developer", insert_before_phase="polish")
    assert r["days_added"] == 0 and r["deadline_missed"] is False


def test_blocked_critical_task_is_high_risk():
    plan = reference_plan()
    plan[3].status, plan[3].blocked_reason = "blocked", "Waiting for content"
    plan[2].status = "blocked"
    s = compute(plan, START)
    risks = get_risks(plan, s, DEADLINE, today=START)
    assert [(r["level"], r["task"]) for r in risks] == [("HIGH", "T4"), ("MEDIUM", "T3")]
