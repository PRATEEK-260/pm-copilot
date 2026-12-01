"""PM Copilot: Streamlit front end. Run with: uv run streamlit run app.py"""

import os
from datetime import date

import pandas as pd
import streamlit as st

from pmcopilot import config, db, delivery, project, report, scope, teams
from pmcopilot.demo import SAMPLE_UPDATE
from pmcopilot.safe import plain
from pmcopilot.graph import MEETING_GRAPH, SETUP_GRAPH, UPDATE_GRAPH
from pmcopilot.schedule import compute, get_risks

st.set_page_config(page_title="PM Copilot", page_icon="🧭", layout="wide")


def money(v: float) -> str:
    return f"{v:,.0f}" if v < 1000 else f"{v / 1000:.1f}k"


@st.cache_resource
def get_conn():
    conn = db.connect()
    if not db.rows(conn, "SELECT id FROM projects LIMIT 1"):
        project.load_sample(conn)
    return conn


conn = get_conn()
proj = db.rows(conn, "SELECT * FROM projects ORDER BY id LIMIT 1")[0]
pid = proj["id"]
clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,))

# ---------- sidebar ----------
with st.sidebar:
    st.title("PM Copilot")
    st.caption("Delivery Agent + Scope Guard")
    st.markdown(f"**{plain(proj['name'])}**  \n{plain(proj['client'])}")
    st.markdown(f"Start **{plain(proj['start_date'])}** · Go-live **{plain(proj['current_deadline'])}**")
    st.caption(f"Today: {config.TODAY}")
    if proj["current_deadline"] != proj["original_deadline"]:
        st.warning(f"Moved from {plain(proj['original_deadline'])}")
    mg = report.margin(conn, pid)
    st.metric("Margin protected", f"${money(mg['value_min'])}–{money(mg['value_max'])}" if mg["change_requests"] else "$0",
              help="Out-of-scope work caught and priced in change requests, at the project's rates.")
    st.divider()
    safe = st.toggle("Demo safe mode", value=config.SAFE_MODE, help="Replay saved agent outputs; never call the API.")
    config.SAFE_MODE = safe
    if config.GEMINI_API_KEY:
        st.success(f"Model: {config.GEMINI_MODEL}", icon="✅")
    else:
        st.error("No GEMINI_API_KEY in .env", icon="🔑")
    st.divider()
    if st.button("Reset demo data", help="Wipe the database and reload the sample SOW. Cached LLM outputs are kept."):
        conn.close()
        get_conn.clear()
        if config.DB_PATH.exists():
            os.remove(config.DB_PATH)
        st.session_state.clear()
        st.rerun()

tab_setup, tab_meeting, tab_board, tab_status, tab_audit = st.tabs(
    ["1 · Plan from SOW", "2 · Meeting", "3 · Board", "4 · Status", "Audit log"])


def why_panel(trace: list[dict]):
    with st.expander("Why? — what the agent did"):
        for i, s in enumerate(trace, 1):
            if s["kind"] == "llm":
                st.markdown(f"{i}. **LLM** `{s['step']}` → `{s['schema']}` · {s['source']} · "
                            f"{s['attempts']} attempt(s) · {s['ms']} ms")
            elif s["kind"] == "tool_call":
                st.markdown(f"{i}. **Tool call** `{s['step']}` · {plain(s['args'])}")
            elif s["kind"] == "handoff":
                st.markdown(f"{i}. **Hand-off** {s['step']}")
                st.json({"request": s["request"], "response": s["response"]}, expanded=False)
            else:
                extra = {k: v for k, v in s.items() if k not in ("kind", "step", "ms")}
                st.markdown(f"{i}. **Code** `{s['step']}` · {s['ms']} ms · {plain(extra)}")


def teams_button(label: str, payload_fn, key: str, audit_action: str):
    """Posting to Teams is always a PM click. Without a webhook URL the button explains how to set one."""
    if not config.TEAMS_WEBHOOK_URL:
        st.caption(f"{label}: set TEAMS_WEBHOOK_URL in .env to enable Teams alerts.")
        return
    if st.button(label, key=key):
        try:
            teams.post(payload_fn())
            db.audit(conn, "PM", audit_action)
            st.success("Posted to Teams.")
        except teams.TeamsError as e:
            st.error(plain(e))


def plan_table(draft, sched) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ID": t.id, "Task": t.name, "Role": t.role, "Phase": t.phase, "Days": t.estimate_days,
                "Depends on": ", ".join(t.depends_on), "Start": sched.times[t.id].start_date,
                "End": sched.times[t.id].end_date, "Slack": sched.times[t.id].slack,
                "Critical": "●" if sched.times[t.id].critical else "", "SOW": t.sow_clause,
            }
            for t in draft.tasks
        ]
    )


# ---------- 1. Plan from SOW ----------
with tab_setup:
    left, right = st.columns([1, 1])
    with left:
        st.subheader("Statement of Work")
        df = pd.DataFrame(clauses)
        st.dataframe(df, hide_index=True, width="stretch", height=420,
                     column_config={"text": st.column_config.TextColumn("Clause", width="large")})
    with right:
        st.subheader("Rate card")
        st.dataframe(pd.DataFrame(db.rows(conn, "SELECT work_type, min_hours, max_hours, role, hourly_rate, insert_before FROM rate_card")),
                     hide_index=True, width="stretch")

    st.divider()
    st.subheader("Delivery Agent: draft the plan")
    if st.button("Draft plan from SOW", type="primary"):
        with st.spinner("Delivery Agent is reading the SOW..."):
            st.session_state.setup = SETUP_GRAPH.invoke({"project": proj, "clauses": clauses, "trace": []})

    result = st.session_state.get("setup")
    if result:
        if result.get("error"):
            st.error(plain(result["error"]))
        else:
            draft, sched = result["draft"], result["schedule"]
            c1, c2, c3 = st.columns(3)
            c1.metric("Tasks", len(draft.tasks))
            c2.metric("Working days", sched.project_days)
            c3.metric("Go-live", str(sched.end_date))
            st.dataframe(plan_table(draft, sched), hide_index=True, width="stretch")
            st.markdown("**Critical path:** " + " → ".join(plain(t) for t in sched.critical_path))
            for w in result.get("warnings", []):
                st.warning(plain(w))
            for a in draft.assumptions:
                st.info(f"Assumption: {plain(a)}")
            if st.button("✅ Approve plan", help="Nothing reaches the board until the PM approves."):
                delivery.approve_plan(conn, pid, draft)
                st.success("Plan approved and saved to the board.")
        why_panel(result.get("trace", []))

# ---------- 2. Meeting ----------
VERDICT_LABEL = {"in_scope": "🟢 In scope", "out_of_scope": "🔴 Out of scope", "unclear": "🟡 Unclear: PM decides"}

with tab_meeting:
    st.subheader("Scope Guard: client meeting")
    if delivery.load_tasks(conn, pid):
        bf = report.meeting_brief(conn, pid, config.TODAY)
        with st.expander(f"Before the meeting: brief from the Delivery Agent · {bf['rag']}"):
            st.markdown(f"Go-live agreed **{bf['deadline']}**, projected **{bf['projected_end']}**")
            st.markdown("**Suggested agenda**")
            for i, item in enumerate(bf["agenda"], 1):
                st.markdown(f"{i}\\. {plain(item)}")
            for r in bf["risks"]:
                (st.error if r["level"] == "HIGH" else st.warning)(f"**{r['level']}** · {plain(r['text'])}")
            if bf["awaiting_client"]:
                st.markdown("**Change requests awaiting client sign-off**")
                st.dataframe(pd.DataFrame(bf["awaiting_client"]), hide_index=True, width="stretch")
    transcript = st.text_area("Transcript", (config.SAMPLE_DIR / "transcript.txt").read_text(), height=260)
    approved = delivery.load_tasks(conn, pid)
    if not approved:
        st.info("Approve a plan in tab 1 first: Scope Guard asks the Delivery Agent for schedule impact.")
    elif st.button("Run Scope Guard", type="primary"):
        with st.spinner("Scope Guard is reading the transcript and checking the SOW..."):
            st.session_state.meeting = MEETING_GRAPH.invoke({
                "project": proj, "transcript": transcript, "tasks": approved,
                "clauses": db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses WHERE project_id = ?", (pid,)),
                "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "trace": []})
            st.session_state.pop("meeting_id", None)

    mt = st.session_state.get("meeting")
    if mt and mt.get("error"):
        st.error(plain(mt["error"]))
    elif mt:
        ex, results = mt["extraction"], mt["results"]

        def ensure_minutes_saved() -> None:
            if "meeting_id" not in st.session_state:
                st.session_state.meeting_id = scope.save_meeting(conn, pid, str(config.TODAY), transcript, ex, results)

        left, right = st.columns([3, 2])
        with left:
            st.markdown("#### Minutes")
            st.markdown(plain(ex.summary))
            if ex.decisions:
                st.markdown("**Decisions**")
                for d in ex.decisions:
                    st.markdown(f"- {plain(d)}")
        with right:
            st.markdown("#### Action items")
            st.dataframe(pd.DataFrame([a.model_dump() for a in ex.action_items]), hide_index=True, width="stretch")
            if "meeting_id" in st.session_state:
                st.success("Minutes saved.")
            elif st.button("Save minutes"):
                ensure_minutes_saved()
                st.rerun()

        counts = {v: sum(r["final_verdict"] == v for r in results) for v in VERDICT_LABEL}
        st.markdown(f"#### Client requests: {len(results)} found · " + " · ".join(
            f"{VERDICT_LABEL[v]} {n}" for v, n in counts.items()))

        for r in results:
            with st.container(border=True):
                st.markdown(f"**{VERDICT_LABEL[r['final_verdict']]}** · {plain(r['text'])}")
                st.caption(f"{plain(r['speaker'])} said: “{plain(r['source_quote'])}”")
                if r.get("clause"):
                    st.markdown(f"SOW **{plain(r['clause']['clause_no'])}**: “{plain(r.get('clause_quote') or '')}”  \n"
                                f"{plain(r['reason'])}")
                if r["final_verdict"] != r["verdict"]:
                    st.warning(f"The agent said {plain(r['verdict'])}, but a code check failed, so a PM must decide.")
                if r.get("impact"):
                    est, imp = r["estimate"], r["impact"]
                    a, b, c = st.columns(3)
                    a.metric("Effort", f"{est['hours_min']:g}–{est['hours_max']:g} h")
                    b.metric("Cost", f"${money(est['cost_min'])}–{money(est['cost_max'])}")
                    c.metric("Go-live", date.fromisoformat(imp["new_end_date"]).strftime("%b %d"),
                             f"+{imp['days_added']} days" if imp["days_added"] else "no change", delta_color="inverse")
                    if imp["deadline_missed"]:
                        st.error(f"Breaks the {plain(proj['current_deadline'])} deadline: on the critical path, "
                                 f"pushes {', '.join(plain(t) for t in imp['affected_tasks'])}.")
                    if r.get("email"):
                        with st.expander(f"Draft change request: {plain(r['email_subject'])}"):
                            st.code(r["email"], language=None, wrap_lines=True)
                            key = f"cr_{r['id']}"
                            if st.session_state.get(key):
                                st.success("Approved and marked as sent.")
                            elif st.button("✅ Approve change request", key=f"btn_{key}",
                                           help="Nothing goes to the client without the PM's approval."):
                                ensure_minutes_saved()
                                scope.save_change_request(conn, pid, r)
                                st.session_state[key] = True
                                st.rerun()
                elif r["final_verdict"] == "out_of_scope":
                    st.info("No rate-card work type fits: the PM needs to estimate this one.")
                if r["final_verdict"] == "unclear":
                    st.info("Sent to the PM: the SOW does not decide this one.")
                with st.expander("Checks"):
                    for chk in r["checks"]:
                        st.markdown(f"- {plain(chk)}")
        why_panel(mt.get("trace", []))

# ---------- 3. Board ----------
with tab_board:
    tasks = delivery.load_tasks(conn, pid)
    if not tasks:
        st.info("No approved plan yet. Draft and approve one in tab 1.")
    else:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))

        st.subheader("Delivery Agent: plain-English update")
        update_text = st.text_input("What changed?", SAMPLE_UPDATE)
        if st.button("Send update", type="primary"):
            with st.spinner("Delivery Agent is updating the plan..."):
                st.session_state.update = UPDATE_GRAPH.invoke(
                    {"text": update_text, "project": proj, "tasks": tasks, "today": config.TODAY, "trace": []})
        upd = st.session_state.get("update")
        if upd:
            if upd.get("error"):
                st.error(plain(upd["error"]))
            else:
                pv = upd["preview"]
                with st.container(border=True):
                    st.markdown("**Proposed changes** (not saved yet)")
                    for c in pv["changes"]:
                        st.markdown(f"- {plain(c)}")
                    for r in pv["rejected"]:
                        st.warning(f"Rejected by code checks: {plain(r)}")
                    moved = "unchanged" if pv["end_after"] == pv["end_before"] else f"{pv['end_before']} → **{pv['end_after']}**"
                    st.markdown(f"Projected go-live: {moved}")
                    for r in pv["new_risks"]:
                        (st.error if r["level"] == "HIGH" else st.warning)(f"New risk · **{r['level']}** · {plain(r["text"])}")
                    a, b = st.columns(2)
                    if a.button("✅ Apply to board"):
                        delivery.save_update(conn, pid, update_text, upd["calls"], tasks, pv["plan"])
                        del st.session_state["update"]
                        st.rerun()
                    if b.button("Discard"):
                        del st.session_state["update"]
                        st.rerun()
            why_panel(upd.get("trace", []))

        st.divider()
        st.markdown(f"Projected go-live **{sched.end_date}** · deadline **{plain(proj['current_deadline'])}**")
        cols = st.columns(4)
        for col, status in zip(cols, ["todo", "in_progress", "blocked", "done"]):
            with col:
                st.markdown(f"**{status.replace('_', ' ').title()}**")
                for t in tasks:
                    if t.status == status:
                        crit = " · critical" if sched.times[t.id].critical else ""
                        # Task names can come from LLM output: render as plain text, never markdown or HTML.
                        st.text(f"{t.id} {t.name}")
                        st.caption(f"{sched.times[t.id].start_date} → {sched.times[t.id].end_date}{crit}")
        risks = get_risks(tasks, sched, date.fromisoformat(proj["current_deadline"]), today=config.TODAY)
        st.subheader("Risks")
        if not risks:
            st.success("No risks flagged.")
        for r in risks:
            (st.error if r["level"] == "HIGH" else st.warning)(f"**{r['level']}** · {plain(r["text"])}")
        if any(r["level"] == "HIGH" for r in risks):
            teams_button("Send HIGH risk alert to Teams", lambda: teams.risk_card(proj["name"], risks),
                         key="teams_risk", audit_action="teams.risk_alert_posted")

# ---------- 4. Status ----------
RAG_ICON = {"Red": "🔴", "Amber": "🟠", "Green": "🟢"}

with tab_status:
    mg = report.margin(conn, pid)
    st.subheader("Margin protected")
    a, b = st.columns(2)
    a.metric("Requests caught", mg["requests_caught"], help="Out-of-scope client requests found in meetings")
    b.metric("Value priced", f"${money(mg['value_min'])}–{money(mg['value_max'])}" if mg["change_requests"] else "$0",
             help="Unpaid work that went into change requests instead")
    c, d = st.columns(2)
    c.metric("Hours", f"{mg['hours_min']:g}–{mg['hours_max']:g}" if mg["change_requests"] else "0")
    d.metric("Client approved", f"{mg['approved']} of {mg['change_requests']}")

    crs = db.rows(conn, "SELECT c.*, r.text AS request FROM change_requests c LEFT JOIN requests r "
                        "ON r.id = json_extract(c.request_ids, '$[0]') WHERE c.project_id = ? ORDER BY c.id", (pid,))
    if crs:
        st.markdown("#### Change requests")
        for cr in crs:
            with st.container(border=True):
                left, right = st.columns([3, 2])
                left.markdown(f"**CR-{cr['id']}** · {plain(cr['request'] or '')}  \n"
                              f"${money(cr['cost_min'])}–{money(cr['cost_max'])} · +{cr['days_added']} days · "
                              f"status **{cr['status']}**")
                if cr["status"] == "sent":
                    x, y = right.columns(2)
                    if x.button("Client approved", key=f"cr_ok_{cr['id']}",
                                help="The Delivery Agent adds the work to the plan and moves the official deadline."):
                        res = delivery.client_decision(conn, pid, cr["id"], approved=True)
                        st.toast(f"Added {res['task']}; go-live is now {res['new_deadline']}")
                        st.rerun()
                    if y.button("Client declined", key=f"cr_no_{cr['id']}"):
                        delivery.client_decision(conn, pid, cr["id"], approved=False)
                        st.rerun()

    st.divider()
    st.subheader("Delivery Agent: weekly status report")
    if not delivery.load_tasks(conn, pid):
        st.info("Approve a plan in tab 1 first.")
    elif st.button("Generate status report", type="primary"):
        trace: list = []
        facts = report.status_facts(conn, pid, config.TODAY)
        try:
            with st.spinner("Delivery Agent is writing the report..."):
                st.session_state.report = {"facts": facts, "narrative": report.write_narrative(facts, trace=trace),
                                           "trace": trace}
        except Exception as e:
            st.session_state.report = {"error": str(e), "trace": trace}

    rp = st.session_state.get("report")
    if rp and rp.get("error"):
        st.error(plain(rp["error"]))
    elif rp:
        f, n = rp["facts"], rp["narrative"]
        with st.container(border=True):
            st.markdown(f"### {RAG_ICON[f['rag']]} {f['rag']} · {plain(n.headline)}")
            st.markdown(plain(n.summary))
            a, b, c = st.columns(3)
            a.metric("Go-live (agreed)", f["deadline"])
            b.metric("Go-live (projected)", f["projected_end"])
            c.metric("Tasks done", f"{len(f['tasks']['done'])} of {sum(len(v) for v in f['tasks'].values())}")
            for r in f["risks"]:
                (st.error if r["level"] == "HIGH" else st.warning)(f"**{r['level']}** · {plain(r['text'])}")
            if f["change_requests"]:
                st.markdown("**Change requests**")
                st.dataframe(pd.DataFrame(f["change_requests"]), hide_index=True, width="stretch")
            if f["needs_pm_decision"]:
                st.markdown("**Open scope questions**")
                for u in f["needs_pm_decision"]:
                    st.markdown(f"- {plain(u['text'])} (raised by {plain(u['speaker'])})")
            st.markdown("**Next steps**")
            for x in n.next_steps:
                st.markdown(f"- {plain(x)}")
            if n.asks_of_client:
                st.markdown("**What we need from the client**")
                for x in n.asks_of_client:
                    st.markdown(f"- {plain(x)}")
        st.download_button("Download report (.md)", report.render_markdown(f, n),
                           file_name=f"status-{f['today']}.md", mime="text/markdown")
        teams_button("Post status report to Teams", lambda: teams.status_card(f, n),
                     key="teams_report", audit_action="teams.status_report_posted")
        why_panel(rp.get("trace", []))

# ---------- audit ----------
with tab_audit:
    st.dataframe(pd.DataFrame(db.rows(conn, "SELECT created_at, actor, action FROM audit_log ORDER BY id DESC")),
                 hide_index=True, width="stretch")
