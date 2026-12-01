"""Team assignment and levelling (pure code)."""

from datetime import date

from pmcopilot import db, delivery, project, team
from pmcopilot.schedule import Task
from tests.test_schedule import START, reference_plan
from tests.test_setup_flow import reference_draft


def people():
    return [team.Person("Vikram", "developer"), team.Person("Arjun", "developer", 3),
            team.Person("Neha", "consultant"), team.Person("Rohan", "consultant")]


def test_everyone_gets_role_matched_work_and_nobody_is_double_booked():
    plan = reference_plan()
    r = team.assign(plan, people(), START)
    roles = {p.name: p.role for p in people()}
    assert r["unassigned"] == []
    for t in plan:
        assert roles[r["tasks"][t.id]["owner"]] == t.role
    seen = {}
    for tid, a in r["tasks"].items():
        for s in a["slots"]:
            assert (a["owner"], s) not in seen, f"{a['owner']} double-booked"
            seen[(a["owner"], s)] = tid


def test_dependencies_are_respected():
    plan = reference_plan()
    r = team.assign(plan, people(), START)["tasks"]
    for t in plan:
        for d in t.depends_on:
            assert r[t.id]["start_slot"] >= r[d]["end_slot"]


def test_parallel_work_for_one_role_spreads_across_people():
    r = team.assign(reference_plan(), people(), START)
    assert r["tasks"]["T4"]["owner"] != r["tasks"]["T7"]["owner"]  # topics and docs overlap, so two consultants
    assert r["end"] == date(2026, 12, 18)


def test_one_person_for_everything_stretches_the_dates():
    solo = [team.Person("Sam", "consultant"), team.Person("Dev", "developer")]
    r = team.assign(reference_plan(), solo, START)
    assert r["end"] > date(2026, 12, 18)  # docs can no longer run alongside topics


def test_part_timer_only_works_their_days():
    plan = [Task("A", "Build", 3, [], "build", "developer")]
    r = team.assign(plan, [team.Person("Arjun", "developer", 3)], START)  # Mon-Wed
    days = {row["day"].weekday() for row in team.workload_rows(r, START)}
    assert days <= {0, 1, 2} and r["tasks"]["A"]["end"] == date(2026, 12, 9)


def test_pinned_owner_is_kept_and_assignments_saved():
    r = team.assign(reference_plan(), people(), START, fixed={"T3": "Arjun"})
    assert r["tasks"]["T3"]["owner"] == "Arjun"
    conn = db.connect(":memory:")
    pid = project.load_sample(conn)
    delivery.approve_plan(conn, pid, reference_draft())
    assert len(team.roster(conn)) == 4
    team.save(conn, pid, {tid: a["owner"] for tid, a in r["tasks"].items()})
    assert {t.id: t.owner for t in delivery.load_tasks(conn, pid)}["T3"] == "Arjun"
