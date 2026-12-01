"""LangGraph orchestrator. Both agents run as nodes over one shared project state.

Today: the setup flow (SOW -> plan draft -> code checks -> revise, at most MAX_REVISIONS times). Approval stays with the PM in the UI.
Next: the meeting flow (transcript -> minutes + requests -> scope verdicts -> estimates -> schedule impact -> change request).
"""

import time
from datetime import date
from typing import Any, Required, TypedDict

from langgraph.graph import END, START, StateGraph

from . import delivery
from .schedule import ScheduleError, compute


class SetupState(TypedDict, total=False):
    project: Required[dict]
    clauses: Required[list[dict]]
    draft: Any  # PlanDraft
    schedule: Any  # Schedule
    warnings: list[str]
    error: str
    revisions: int
    trace: list[dict]


MAX_REVISIONS = 2


def _tool(trace: list, name: str, started: float, **detail) -> None:
    trace.append({"kind": "tool", "step": name, "ms": round((time.perf_counter() - started) * 1000), **detail})


def draft_plan_node(state: SetupState) -> SetupState:
    trace = state.get("trace", [])
    try:
        draft = delivery.draft_plan(state["clauses"], state["project"], trace=trace)
    except Exception as e:  # surfaced in the UI, never swallowed
        return {"error": f"Plan drafting failed: {e}", "trace": trace}
    return {"draft": draft, "trace": trace}


def check_plan_node(state: SetupState) -> SetupState:
    trace = state.get("trace", [])
    started = time.perf_counter()
    try:
        sched, warnings = delivery.check_plan(state["draft"], state["clauses"], state["project"])
    except ScheduleError as e:
        _tool(trace, "critical_path", started, ok=False)
        return {"error": f"The drafted plan is not a valid task graph: {e}", "trace": trace}
    _tool(trace, "critical_path", started, ok=True, critical_path=sched.critical_path, end=str(sched.end_date))
    return {"schedule": sched, "warnings": warnings, "trace": trace}


def revise_plan_node(state: SetupState) -> SetupState:
    trace = state.get("trace", [])
    try:
        draft = delivery.revise_plan(state["clauses"], state["project"], state["draft"], state["schedule"],
                                     state["warnings"], trace=trace)
    except Exception as e:
        return {"error": f"Plan revision failed: {e}", "trace": trace}
    return {"draft": draft, "revisions": state.get("revisions", 0) + 1, "trace": trace}


def _after_draft(state: SetupState) -> str:
    return END if state.get("error") else "check_plan"


def _after_check(state: SetupState) -> str:
    if state.get("error") or not state.get("warnings") or state.get("revisions", 0) >= MAX_REVISIONS:
        return END  # remaining warnings go to the PM
    return "revise_plan"


def build_setup_graph():
    g = StateGraph(SetupState)
    g.add_node("draft_plan", draft_plan_node)
    g.add_node("check_plan", check_plan_node)
    g.add_edge(START, "draft_plan")
    g.add_node("revise_plan", revise_plan_node)
    g.add_conditional_edges("draft_plan", _after_draft, ["check_plan", END])
    g.add_conditional_edges("check_plan", _after_check, ["revise_plan", END])
    g.add_conditional_edges("revise_plan", _after_draft, ["check_plan", END])
    return g.compile()


SETUP_GRAPH = build_setup_graph()


# ---------- plain-English update flow: interpret (LLM tool calls) -> preview (code). The PM applies it in the UI. ----------

class UpdateState(TypedDict, total=False):
    text: Required[str]
    project: Required[dict]
    tasks: Required[list]  # list[Task]
    today: Required[Any]  # date
    calls: list[dict]
    preview: dict
    error: str
    trace: list[dict]


def interpret_update_node(state: UpdateState) -> UpdateState:
    trace = state.get("trace", [])
    sched = compute(state["tasks"], date.fromisoformat(state["project"]["start_date"]))
    try:
        calls = delivery.interpret_update(state["text"], state["tasks"], sched, state["today"], trace=trace)
    except Exception as e:
        return {"error": f"Could not interpret the update: {e}", "trace": trace}
    for c in calls:
        trace.append({"kind": "tool_call", "step": c["name"], "ms": 0, "args": c["args"]})
    return {"calls": calls, "trace": trace}


def preview_update_node(state: UpdateState) -> UpdateState:
    trace = state.get("trace", [])
    started = time.perf_counter()
    p = state["project"]
    preview = delivery.preview_update(state["tasks"], state.get("calls", []), date.fromisoformat(p["start_date"]),
                                      date.fromisoformat(p["current_deadline"]), state["today"])
    _tool(trace, "critical_path + get_risks", started, end_after=str(preview["end_after"]),
          new_risks=len(preview["new_risks"]), rejected=len(preview["rejected"]))
    return {"preview": preview, "trace": trace}


def _after_interpret(state: UpdateState) -> str:
    return END if state.get("error") else "preview_update"


def build_update_graph():
    g = StateGraph(UpdateState)
    g.add_node("interpret_update", interpret_update_node)
    g.add_node("preview_update", preview_update_node)
    g.add_edge(START, "interpret_update")
    g.add_conditional_edges("interpret_update", _after_interpret, ["preview_update", END])
    g.add_edge("preview_update", END)
    return g.compile()


UPDATE_GRAPH = build_update_graph()
