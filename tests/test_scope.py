"""Scope Guard without the API: LLM and embedding steps are replaced by fixed outputs."""

from pmcopilot import config, db, delivery, graph, project, retrieval, scope
from pmcopilot.schemas import (
    ChangeRequestDrafts, ChangeRequestText, ClientRequest, MeetingExtraction, ScheduleImpactRequest, ScopeVerdict,
    ScopeVerdicts,
)
from tests.test_setup_flow import reference_draft

TRANSCRIPT = (config.SAMPLE_DIR / "transcript.txt").read_text()
SN = {"clause_no": "3.1", "type": "exclusion", "score": 0.78,
      "text": "Integration with ServiceNow or any other ticketing or IT service management system, including raising, updating or tracking tickets."}
TOPICS = {"clause_no": "2.3", "type": "in_scope", "score": 0.79,
          "text": "Build up to 25 topics covering HR policies (leave, benefits, onboarding of new joiners) and IT help."}
COMMERCIALS = {"clause_no": "5.1", "type": "other", "score": 0.6, "text": "Fixed fee for the scope in section 2. Any work outside section 2 requires a signed change request."}
TYPES = {"ticketing_integration"}


def verdict(v, clause_no, quote, work_type=None):
    return {"request_id": 0, "verdict": v, "clause_no": clause_no, "clause_quote": quote, "reason": "r", "work_type": work_type}


def test_good_out_of_scope_verdict_passes():
    r = scope.check_verdict(verdict("out_of_scope", "3.1", "Integration with ServiceNow or any other ticketing", "ticketing_integration"), [SN, TOPICS], TYPES)
    assert r["final_verdict"] == "out_of_scope"


def test_made_up_quote_becomes_unclear():
    r = scope.check_verdict(verdict("out_of_scope", "3.1", "ServiceNow work is never included", "ticketing_integration"), [SN], TYPES)
    assert r["final_verdict"] == "unclear" and any("not in clause" in c for c in r["checks"])


def test_clause_not_retrieved_becomes_unclear():
    r = scope.check_verdict(verdict("out_of_scope", "9.9", "anything at all here"), [SN], TYPES)
    assert r["final_verdict"] == "unclear"


def test_in_scope_citing_exclusion_is_a_contradiction():
    r = scope.check_verdict(verdict("in_scope", "3.1", "Integration with ServiceNow or any other ticketing"), [SN], TYPES)
    assert r["final_verdict"] == "unclear"


def test_out_of_scope_must_cite_exclusion_or_scope_limit():
    r = scope.check_verdict(verdict("out_of_scope", "5.1", "Any work outside section 2"), [COMMERCIALS], TYPES)
    assert r["final_verdict"] == "unclear"
    r = scope.check_verdict(verdict("out_of_scope", "2.3", "Build up to 25 topics"), [TOPICS], TYPES)
    assert r["final_verdict"] == "out_of_scope"  # beyond a limit in an in-scope clause


def test_weak_retrieval_becomes_unclear():
    weak = {**SN, "score": 0.4}
    r = scope.check_verdict(verdict("out_of_scope", "3.1", "Integration with ServiceNow or any other ticketing"), [weak], TYPES)
    assert r["final_verdict"] == "unclear"


def test_quote_must_be_in_transcript():
    assert scope.quote_in_transcript("can it also raise a ticket in ServiceNow for them?", TRANSCRIPT)
    assert not scope.quote_in_transcript("please build us a mobile app", TRANSCRIPT)


def test_estimate_from_rate_card_and_facts_table():
    card = {"ticketing_integration": {"work_type": "ticketing_integration", "min_hours": "24", "max_hours": "40",
                                      "role": "developer", "hourly_rate": "60", "insert_before": "uat"}}
    est = scope.estimate("ticketing_integration", card)
    assert (est["hours_planned"], est["cost_min"], est["cost_max"]) == (32, 1440, 2400)
    assert scope.estimate("made_up_type", card) is None


def run_meeting(monkeypatch, verdicts):
    conn = db.connect(":memory:")
    pid = project.load_sample(conn)
    delivery.approve_plan(conn, pid, reference_draft())
    proj = db.rows(conn, "SELECT * FROM projects")[0]
    requests = [
        ClientRequest(speaker="Rahul", source_quote="can it also raise a ticket in ServiceNow for them?",
                      text="Raise ServiceNow tickets", scope_query="ServiceNow ticketing integration"),
        ClientRequest(speaker="Priya", source_quote="Can it also answer questions about our leave policy",
                      text="Leave policy answers", scope_query="HR topics: leave policy"),
    ]
    monkeypatch.setattr(scope, "extract_meeting", lambda *a, **k: MeetingExtraction(summary="s", requests=requests))
    monkeypatch.setattr(retrieval, "index_sow", lambda *a, **k: 18)
    monkeypatch.setattr(retrieval, "candidates", lambda *a, **k: [[SN, TOPICS], [TOPICS, SN]])
    monkeypatch.setattr(scope, "judge_scope", lambda *a, **k: ScopeVerdicts(verdicts=verdicts))
    monkeypatch.setattr(scope, "draft_change_requests", lambda *a, **k: ChangeRequestDrafts(
        drafts=[ChangeRequestText(request_id=0, subject="CR: ServiceNow", body="Hi Rahul, this is outside scope.")]))
    out = graph.MEETING_GRAPH.invoke({
        "project": proj, "clauses": db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses"),
        "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "tasks": delivery.load_tasks(conn, pid),
        "transcript": TRANSCRIPT, "trace": []})
    return conn, pid, out


def test_meeting_flow_hands_off_and_drafts_change_request(monkeypatch):
    conn, pid, out = run_meeting(monkeypatch, [
        ScopeVerdict(request_id=0, verdict="out_of_scope", clause_no="3.1",
                     clause_quote="Integration with ServiceNow or any other ticketing", reason="Excluded",
                     work_type="ticketing_integration"),
        ScopeVerdict(request_id=1, verdict="in_scope", clause_no="2.3", clause_quote="HR policies (leave, benefits",
                     reason="Covered"),
    ])
    assert "error" not in out
    sn, leave = out["results"]
    assert (sn["final_verdict"], leave["final_verdict"]) == ("out_of_scope", "in_scope")
    assert sn["impact"]["new_end_date"] == "2026-12-24" and sn["impact"]["deadline_missed"]
    assert "USD 1,440–2,400" in sn["email"] and "2026-12-18 → 2026-12-24" in sn["email"]
    assert "impact" not in leave
    handoffs = [t for t in out["trace"] if t["kind"] == "handoff"]
    assert handoffs[0]["request"]["estimated_hours"] == 32 and handoffs[0]["response"]["days_added"] == 4

    scope.save_meeting(conn, pid, "2026-12-09", TRANSCRIPT, out["extraction"], out["results"])
    scope.save_change_request(conn, pid, sn)
    assert db.rows(conn, "SELECT verdict FROM requests ORDER BY id") == [{"verdict": "out_of_scope"}, {"verdict": "in_scope"}]
    assert db.rows(conn, "SELECT status, days_added FROM change_requests") == [{"status": "sent", "days_added": 4}]


def test_missing_verdict_is_unclear_and_gets_no_change_request(monkeypatch):
    _, _, out = run_meeting(monkeypatch, [])
    assert [r["final_verdict"] for r in out["results"]] == ["unclear", "unclear"]
    assert not any(r.get("email") for r in out["results"])


def test_delivery_agent_answers_typed_message():
    resp = delivery.ask_schedule_impact(
        delivery.to_tasks(reference_draft()),
        {"start_date": "2026-12-07", "current_deadline": "2026-12-18"},
        ScheduleImpactRequest(request="Hindi", estimated_hours=24, role_needed="developer", insert_before_phase="uat"),
    )
    assert (resp.days_added, resp.new_end_date, resp.on_critical_path) == (3, "2026-12-23", True)
