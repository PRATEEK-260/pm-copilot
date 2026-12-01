"""The scripted demo path. Run it the day before to save every agent output, then prove safe mode replays it:

    uv run python -m pmcopilot.demo

Saved outputs only replay if the live demo follows this same path with the same inputs:
approve plan -> run Scope Guard -> approve the ServiceNow change request -> send SAMPLE_UPDATE -> generate status report.
"""

import sys
import tempfile
from pathlib import Path

from . import config, db, delivery, graph, project, report, scope

SAMPLE_UPDATE = "Kickoff and environment setup are done. SharePoint access is blocked until the client's IT approves permissions."
DEMO_CR_WORK_TYPE = "ticketing_integration"  # the change request opened and approved in the demo


def run(conn) -> dict:
    pid = project.load_sample(conn)
    proj = db.rows(conn, "SELECT * FROM projects WHERE id = ?", (pid,))[0]

    plan_clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,))
    setup = graph.SETUP_GRAPH.invoke({"project": proj, "clauses": plan_clauses, "trace": []})
    if setup.get("error"):
        raise RuntimeError(setup["error"])
    delivery.approve_plan(conn, pid, setup["draft"])

    transcript = (config.SAMPLE_DIR / "transcript.txt").read_text()
    meeting = graph.MEETING_GRAPH.invoke({
        "project": proj, "transcript": transcript, "tasks": delivery.load_tasks(conn, pid),
        "clauses": db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses WHERE project_id = ?", (pid,)),
        "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "trace": []})
    if meeting.get("error"):
        raise RuntimeError(meeting["error"])
    results = meeting["results"]
    scope.save_meeting(conn, pid, str(config.TODAY), transcript, meeting["extraction"], results)
    cr = next(r for r in results if (r.get("estimate") or {}).get("work_type") == DEMO_CR_WORK_TYPE and r.get("email"))
    scope.save_change_request(conn, pid, cr)

    tasks = delivery.load_tasks(conn, pid)
    upd = graph.UPDATE_GRAPH.invoke({"text": SAMPLE_UPDATE, "project": proj, "tasks": tasks, "today": config.TODAY, "trace": []})
    if upd.get("error"):
        raise RuntimeError(upd["error"])
    delivery.save_update(conn, pid, SAMPLE_UPDATE, upd["calls"], tasks, upd["preview"]["plan"])

    facts = report.status_facts(conn, pid, config.TODAY)
    narrative = report.write_narrative(facts)
    return {
        "plan_end": str(setup["schedule"].end_date),
        "verdicts": [r["final_verdict"] for r in results],
        "cr_new_go_live": cr["impact"]["new_end_date"],
        "update_risks": [r["rule"] for r in upd["preview"]["new_risks"]],
        "rag": facts["rag"],
        "headline": narrative.headline,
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
