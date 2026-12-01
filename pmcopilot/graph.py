"""LangGraph orchestrator. Both agents run as nodes over one shared project state.

- Setup: SOW -> plan draft -> code checks -> revise, at most MAX_REVISIONS times.
- Update: plain-English update -> tool calls -> preview (nothing saved).
- Meeting: transcript -> minutes + requests -> scope verdicts -> estimates -> schedule impact (hand-off) -> change request.
Approval stays with the PM in the UI. See docs/architecture.md.
"""

import time
from datetime import date
from typing import Any, Required, TypedDict

from langgraph.graph import END, START, StateGraph

from . import delivery, retrieval, scope
from .schedule import ScheduleError, compute
from .schemas import ScheduleImpactResponse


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
    team: list[str]  # names the agent may assign to; empty = no assign checks
    calls: list[dict]
    preview: dict
    error: str
    trace: list[dict]


def interpret_update_node(state: UpdateState) -> UpdateState:
    trace = state.get("trace", [])
    sched = compute(state["tasks"], date.fromisoformat(state["project"]["start_date"]))
    try:
        calls = delivery.interpret_update(state["text"], state["tasks"], sched, state["today"], trace=trace,
                                          team=state.get("team"))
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
                                      date.fromisoformat(p["current_deadline"]), state["today"], state.get("team"))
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


# ---------- meeting flow: Scope Guard, with one hand-off to the Delivery Agent ----------
# extract_meeting -> check_scope -> estimate -> delivery_schedule_impact -> draft_change_requests

class MeetingState(TypedDict, total=False):
    project: Required[dict]
    clauses: Required[list[dict]]
    rate_card: Required[list[dict]]
    tasks: Required[list]  # approved plan, list[Task]
    transcript: Required[str]
    extraction: Any  # MeetingExtraction
    results: list[dict]  # one per client request
    error: str
    trace: list[dict]


def extract_meeting_node(state: MeetingState) -> MeetingState:
    trace = state.get("trace", [])
    try:
        ex = scope.extract_meeting(state["transcript"], trace=trace)
    except Exception as e:
        return {"error": f"Could not read the transcript: {e}", "trace": trace}
    started = time.perf_counter()
    results = []
    for i, r in enumerate(ex.requests):
        found = scope.quote_in_transcript(r.source_quote, state["transcript"])
        results.append({"id": i, **r.model_dump(), "quote_found": found})
    _tool(trace, "verify_quotes_in_transcript", started, found=sum(r["quote_found"] for r in results), of=len(results))
    return {"extraction": ex, "results": results, "trace": trace}


def check_scope_node(state: MeetingState) -> MeetingState:
    trace = state.get("trace", [])
    results = state.get("results", [])
    if not results:
        return {"results": [], "trace": trace}
    pid = state["project"]["id"]
    try:
        started = time.perf_counter()
        retrieval.index_sow(pid, state["clauses"], trace=trace)
        exclusions = [c for c in state["clauses"] if c["type"] == "exclusion"]
        cands = retrieval.candidates(pid, [r["scope_query"] for r in results], exclusions, trace=trace)
        _tool(trace, "search_sow", started, top=[[c["clause_no"] for c in cs[:3]] for cs in cands])
        verdicts = {v.request_id: v.model_dump() for v in scope.judge_scope(results, cands, state["rate_card"], trace=trace).verdicts}
    except Exception as e:
        return {"error": f"Scope check failed: {e}", "trace": trace}
    started = time.perf_counter()
    types = {w["work_type"] for w in state["rate_card"]}
    checked = []
    for r, cs in zip(results, cands):
        v = verdicts.get(r["id"]) or {"verdict": "unclear", "reason": "No verdict returned for this request."}
        res = {**r, **scope.check_verdict({**v, "request_id": r["id"]}, cs, types), "candidates": cs}
        if not r["quote_found"]:
            res["checks"].append("✗ client quote not found in transcript")
            res["final_verdict"] = "unclear"
        checked.append(res)
    _tool(trace, "check_citations_and_rules", started,
          verdicts={r["id"]: r["final_verdict"] for r in checked})
    return {"results": checked, "trace": trace}


def estimate_node(state: MeetingState) -> MeetingState:
    trace = state.get("trace", [])
    started = time.perf_counter()
    card = {w["work_type"]: w for w in state["rate_card"]}
    results = [
        {**r, "estimate": scope.estimate(r.get("work_type"), card) if r["final_verdict"] == "out_of_scope" else None}
        for r in state.get("results", [])
    ]
    _tool(trace, "estimate_effort (rate card)", started,
          hours={r["id"]: [r["estimate"]["hours_min"], r["estimate"]["hours_max"]] for r in results if r["estimate"]})
    return {"results": results, "trace": trace}


def delivery_schedule_impact_node(state: MeetingState) -> MeetingState:
    """The hand-off. Scope Guard sends a ScheduleImpactRequest; the Delivery Agent answers with a ScheduleImpactResponse."""
    trace = state.get("trace", [])
    results = []
    for r in state.get("results", []):
        if not r.get("estimate"):
            results.append(r)
            continue
        req = scope.impact_request(r["text"], r["estimate"])
        started = time.perf_counter()
        try:
            resp = delivery.ask_schedule_impact(state["tasks"], state["project"], req)
        except ValueError as e:
            return {"error": str(e), "trace": trace}
        trace.append({"kind": "handoff", "step": "Scope Guard → Delivery Agent: ask_schedule_impact",
                      "ms": round((time.perf_counter() - started) * 1000),
                      "request": req.model_dump(), "response": resp.model_dump()})
        results.append({**r, "impact": resp.model_dump()})
    return {"results": results, "trace": trace}


def draft_change_requests_node(state: MeetingState) -> MeetingState:
    trace = state.get("trace", [])
    items = [r for r in state.get("results", []) if r.get("impact")]
    if not items:
        return {"trace": trace}
    try:
        drafts = {d.request_id: d for d in scope.draft_change_requests(items, state["project"], trace=trace).drafts}
    except Exception as e:
        return {"error": f"Change request drafting failed: {e}", "trace": trace}
    results = []
    for r in state.get("results", []):
        d = drafts.get(r["id"])
        if r.get("impact") and d:
            table = scope.facts_table(r["estimate"], ScheduleImpactResponse(**r["impact"]), state["project"])
            r = {**r, "email_subject": d.subject, "email": f"{d.body}\n\n{table}"}
        results.append(r)
    return {"results": results, "trace": trace}


def _stop_on_error(next_node: str):
    return lambda state: END if state.get("error") else next_node


def build_meeting_graph():
    g = StateGraph(MeetingState)
    steps = ["extract_meeting", "check_scope", "estimate", "delivery_schedule_impact", "draft_change_requests"]
    fns = [extract_meeting_node, check_scope_node, estimate_node, delivery_schedule_impact_node, draft_change_requests_node]
    for name, fn in zip(steps, fns):
        g.add_node(name, fn)
    g.add_edge(START, steps[0])
    for a, b in zip(steps, steps[1:]):
        g.add_conditional_edges(a, _stop_on_error(b), [b, END])
    g.add_edge(steps[-1], END)
    return g.compile()


MEETING_GRAPH = build_meeting_graph()
