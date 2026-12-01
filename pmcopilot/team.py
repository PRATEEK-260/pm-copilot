"""The Delivery Agent's team tools: who does each task, and what that does to the dates.

Assignment is plain code (one right answer for the rules): tasks go in plan order to the person with the right role
who can finish them earliest, given dependencies, part-time days and what they already have on. Work is counted in
half days. Unlike the critical path, this schedule respects how many people you actually have.
"""

import math
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from . import db
from .schedule import Task, compute, workday

MAX_SLOTS = 2 * 120  # half-day slots looked at before giving up (six months of working days)


@dataclass
class Person:
    name: str
    role: str
    days_per_week: int = 5
    busy: set[int] = field(default_factory=set)

    def works_on(self, d: date) -> bool:
        return d.weekday() < self.days_per_week  # part-timers work the first days of the week


def roster(conn: sqlite3.Connection) -> list[Person]:
    return [Person(r["name"], r["role"], r["days_per_week"]) for r in db.rows(conn, "SELECT * FROM team ORDER BY id")]


def _day(start: date, slot: int) -> date:
    return workday(start, slot // 2)


def assign(tasks: list[Task], people: list[Person], start: date, fixed: dict[str, str] | None = None) -> dict:
    """Owners and team-aware dates for every task. `fixed` pins owners the PM chose by hand.

    Returns {"tasks": {id: {owner, start, end, start_slot, end_slot}}, "end": date, "load": {name: half-days},
             "unassigned": [ids with nobody able to do them]}.
    """
    fixed = fixed or {}
    for p in people:
        p.busy = set()
    sched = compute(tasks, start)  # also rejects cycles and unknown dependencies
    # Every task starts after its dependencies finish, so earliest-start order is a valid order; critical tasks first.
    order = sorted(tasks, key=lambda t: (sched.times[t.id].es, sched.times[t.id].slack, t.id))
    out, unassigned = {}, []
    for t in order:
        need = max(1, math.ceil(t.estimate_days * 2))
        earliest = max((out[d]["end_slot"] for d in t.depends_on if d in out), default=0)
        if t.id in fixed:
            candidates = [p for p in people if p.name == fixed[t.id]]
        else:
            candidates = [p for p in people if p.role == t.role] or [p for p in people if p.role != "pm"]
        best = None
        for p in candidates:
            slots, s = [], earliest
            while len(slots) < need and s < earliest + MAX_SLOTS:
                if s not in p.busy and p.works_on(_day(start, s)):
                    slots.append(s)
                s += 1
            if len(slots) < need:
                continue
            key = (slots[-1] + 1, len(p.busy), p.name)  # finish earliest, then least loaded
            if best is None or key < best[0]:
                best = (key, p, slots)
        if best is None:
            unassigned.append(t.id)
            continue
        _, p, slots = best
        p.busy.update(slots)
        out[t.id] = {"owner": p.name, "start_slot": slots[0], "end_slot": slots[-1] + 1, "slots": slots,
                     "start": _day(start, slots[0]), "end": _day(start, slots[-1])}
    end = max((v["end"] for v in out.values()), default=start)
    return {"tasks": out, "end": end, "load": {p.name: len(p.busy) / 2 for p in people}, "unassigned": unassigned}


def workload_rows(result: dict, start: date) -> list[dict]:
    """One row per person per working day on a task, for the team chart."""
    rows = []
    for tid, a in result["tasks"].items():
        days = sorted({_day(start, s) for s in a["slots"]})
        for d in days:
            rows.append({"person": a["owner"], "task": tid, "day": d})
    return rows


def save(conn: sqlite3.Connection, project_id: int, owners: dict[str, str], approved_by: str = "PM") -> None:
    for tid, name in owners.items():
        conn.execute("UPDATE tasks SET owner = ? WHERE project_id = ? AND id = ?", (name, project_id, tid))
    conn.commit()
    db.audit(conn, approved_by, "team.assignments_approved", after=owners)
