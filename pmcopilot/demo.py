"""The scripted demo path. Run it the day before to save every agent output, then prove safe mode replays it:

    uv run python -m pmcopilot.demo

Saved outputs only replay if the live demo follows this same path with the same inputs:
draft proposal -> send -> "Asks for changes" sample reply -> send v2 -> "Approves" -> sign -> draft and approve plan ->
approve team assignments -> run Scope Guard -> approve the ServiceNow change request -> send SAMPLE_UPDATE ->
write the report -> send the client update.
"""

import sys
import tempfile
from pathlib import Path

from . import comms, config, db, delivery, graph, proposal, report, scope, team

SAMPLE_UPDATE = "Kickoff and environment setup are done. SharePoint access is blocked until the client's IT approves permissions."
DEMO_CR_WORK_TYPE = "ticketing_integration"  # the change request opened and approved in the demo


def run(conn) -> dict:
    call = (config.SAMPLE_DIR / "discovery.txt").read_text()
    replies = proposal.sample_replies()

    # 1. Proposal: draft, send, client asks for changes, revise, send, client approves, sign.
    proposal.save_version(conn, proposal.draft(call))
    v1 = proposal.versions(conn)[-1]["proposal"]  # read back from the store, as the app does
    proposal.send(conn, 1, *proposal.email(v1, 1))
    proposal.record_reply(conn, 1, replies[0]["text"], approved=False)
    proposal.save_version(conn, proposal.revise(v1, replies[0]["text"], call))
    v2 = proposal.versions(conn)[-1]["proposal"]
    proposal.send(conn, 2, *proposal.email(v2, 2, proposal.diff(v1, v2)))
    proposal.record_reply(conn, 2, replies[1]["text"], approved=True)
    pid = proposal.sign(conn, 2)
    proj = db.rows(conn, "SELECT * FROM projects WHERE id = ?", (pid,))[0]

    # 2. Plan.
    plan_clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,))
    setup = graph.SETUP_GRAPH.invoke({"project": proj, "clauses": plan_clauses, "trace": []})
    if setup.get("error"):
        raise RuntimeError(setup["error"])
    delivery.approve_plan(conn, pid, setup["draft"])

    # 3. Team.
    from datetime import date
    assigned = team.assign(delivery.load_tasks(conn, pid), team.roster(conn), date.fromisoformat(proj["start_date"]))
    team.save(conn, pid, {tid: a["owner"] for tid, a in assigned["tasks"].items()})

    # 4. Meeting.
    transcript = (config.SAMPLE_DIR / "transcript.txt").read_text()
    meeting = graph.MEETING_GRAPH.invoke({
        "project": proj, "transcript": transcript, "tasks": delivery.load_tasks(conn, pid),
        "clauses": db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,)),
        "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "trace": []})
    if meeting.get("error"):
        raise RuntimeError(meeting["error"])
    results = meeting["results"]
    scope.save_meeting(conn, pid, str(config.TODAY), transcript, meeting["extraction"], results)
    cr = next((r for r in results if (r.get("estimate") or {}).get("work_type") == DEMO_CR_WORK_TYPE and r.get("email")), None)
    if cr is None:
        raise RuntimeError("Scope Guard did not produce a ServiceNow change request on this SOW; check the verdicts.")
    scope.save_change_request(conn, pid, cr)

    # 5. Board update.
    tasks = delivery.load_tasks(conn, pid)
    upd = graph.UPDATE_GRAPH.invoke({"text": SAMPLE_UPDATE, "project": proj, "tasks": tasks, "today": config.TODAY,
                                     "team": [p.name for p in team.roster(conn)], "trace": []})
    if upd.get("error"):
        raise RuntimeError(upd["error"])
    delivery.save_update(conn, pid, SAMPLE_UPDATE, upd["calls"], tasks, upd["preview"]["plan"])

    # 6. Report and client update.
    facts = report.status_facts(conn, pid, config.TODAY)
    narrative = report.write_narrative(facts)
    comms.send_update(conn, *comms.update_email(facts, narrative, comms.client_contact(conn)))
    return {
        "proposal_changes": proposal.diff(v1, v2)["in_scope"],
        "go_live": proj["original_deadline"],
        "plan_end": str(setup["schedule"].end_date),
        "team_end": str(assigned["end"]),
        "verdicts": [(r["text"][:40], r["final_verdict"]) for r in results],
        "cr_new_go_live": cr["impact"]["new_end_date"],
        "update_risks": [r["rule"] for r in upd["preview"]["new_risks"]],
        "rag": facts["rag"],
        "headline": narrative.headline,
        "client_log": [r["kind"] for r in comms.history(conn)],
    }


def main() -> int:
    print(f"Model {config.GEMINI_MODEL} (fallback {config.GEMINI_FALLBACK_MODEL}), demo date {config.TODAY}")
    if str(config.TODAY) != "2026-12-09":
        print("WARNING: PMC_TODAY is not 2026-12-09; set it in .env so the live demo matches these saved outputs.")
    print("1/2 Online run: fills data/cache with every agent output (slow if Gemini is busy)...")
    try:
        online = run(db.connect(":memory:"))
    except Exception as e:
        print(f"FAIL: {type(e).__name__}: {str(e)[:300]}")
        print("Outputs saved so far are kept. Run this again; it picks up where it stopped.")
        return 1
    for k, v in online.items():
        print(f"    {k}: {v}")

    print("2/2 Offline replay: safe mode, no API key, empty vector store...")
    config.SAFE_MODE, config.GEMINI_API_KEY = True, ""
    config.CHROMA_DIR = Path(tempfile.mkdtemp())
    offline = run(db.connect(":memory:"))
    if offline != online:
        print("FAIL: safe-mode replay differs from the online run:", offline)
        return 1
    print("OK: the whole demo replays offline. Keep data/cache with the app.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
