"""PM Copilot: Streamlit front end. Run with: uv run streamlit run app.py

One guided flow, Plan -> Meeting -> Board -> Report, with the agents' work shown as it happens.
All text from the LLM, the transcript or the SOW is escaped: ui.h() in HTML, plain() in markdown.
"""

import os
from datetime import date

import pandas as pd
import streamlit as st

import ui
from pmcopilot import config, db, delivery, project, report, scope, teams
from pmcopilot.demo import SAMPLE_UPDATE
from pmcopilot.graph import MEETING_GRAPH, SETUP_GRAPH, UPDATE_GRAPH
from pmcopilot.safe import plain
from pmcopilot.schedule import compute, get_risks
from ui import h, money, raw

st.set_page_config(page_title="PM Copilot", page_icon="🧭", layout="wide")
ui.inject_css()


@st.cache_resource
def get_conn():
    return db.connect()


def reset_project(sow_text: str | None = None) -> None:
    """Wipe the demo database. The next run loads sow_text, or the sample SOW."""
    get_conn().close()
    get_conn.clear()
    if config.DB_PATH.exists():
        os.remove(config.DB_PATH)
    st.session_state.clear()
    if sow_text:
        st.session_state.pending_sow = sow_text


conn = get_conn()
if not db.rows(conn, "SELECT id FROM projects LIMIT 1"):
    pending = st.session_state.pop("pending_sow", None)
    project.load_sow(conn, pending) if pending else project.load_sample(conn)
proj = db.rows(conn, "SELECT * FROM projects ORDER BY id LIMIT 1")[0]
pid = proj["id"]

# A restart in any browser session makes a new project. Results this session still holds belong to the old one.
generation = db.rows(conn, "SELECT created_at FROM audit_log ORDER BY id LIMIT 1")[0]["created_at"]
if st.session_state.get("generation") != generation:
    for k in [k for k in st.session_state if k in ("setup", "meeting", "meeting_id", "update", "report") or k.startswith("cr_")]:
        del st.session_state[k]
    st.session_state.generation = generation
clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,))
tasks = delivery.load_tasks(conn, pid)
margin = report.margin(conn, pid)


def go(step: str) -> None:
    st.session_state.step = step


def next_button(label: str, step: str, key: str) -> None:
    st.button(label, on_click=go, args=(step,), key=key, type="primary")


def why_panel(trace: list[dict]) -> None:
    with st.expander("What the agent did, step by step"):
        for i, s in enumerate(trace, 1):
            if s["kind"] == "llm":
                st.markdown(f"{i}. **Model call** `{s['step']}` → `{s['schema']}` · {s['source']} · "
                            f"{s['attempts']} attempt(s) · {s['ms']} ms")
            elif s["kind"] == "tool_call":
                st.markdown(f"{i}. **Tool call** `{s['step']}` · {plain(s['args'])}")
            elif s["kind"] == "handoff":
                st.markdown(f"{i}. **Hand-off** {s['step']}")
                st.json({"request": s["request"], "response": s["response"]}, expanded=False)
            else:
                extra = {k: v for k, v in s.items() if k not in ("kind", "step", "ms")}
                st.markdown(f"{i}. **Code** `{s['step']}` · {s['ms']} ms · {plain(extra)}")


def teams_button(label: str, payload_fn, key: str, audit_action: str) -> None:
    """Posting to Teams is always a PM click. Without a webhook URL the app says how to turn it on."""
    if not config.TEAMS_WEBHOOK_URL:
        st.caption(f"{label}: add TEAMS_WEBHOOK_URL to .env to turn on Teams posts.")
        return
    if st.button(label, key=key):
        try:
            teams.post(payload_fn())
            db.audit(conn, "PM", audit_action)
            st.success("Posted to Teams.")
        except teams.TeamsError as e:
            st.error(plain(e))


# ---------- sidebar: settings only ----------
with st.sidebar:
    st.markdown("### PM Copilot")
    st.caption("Delivery Agent and Scope Guard")
    st.caption(f"Today in the demo: {ui.fmt_day(config.TODAY)}")
    config.SAFE_MODE = st.toggle("Demo safe mode", value=config.SAFE_MODE,
                                 help="Replays saved agent answers and never calls the model. Use it if the network fails.")
    if config.GEMINI_API_KEY:
        st.caption(f"Model: {config.GEMINI_MODEL}")
    else:
        st.error("Add GEMINI_API_KEY to .env, or turn on safe mode.")
    st.caption("Teams posts: on" if config.TEAMS_WEBHOOK_URL else "Teams posts: off")
    st.divider()
    st.button("Start the demo again", on_click=reset_project,
              help="Clears plans, meetings and reports and reloads the sample SOW. Saved agent answers are kept.")

# ---------- header and steps ----------
ui.header(proj, margin)

meeting_saved = bool(db.rows(conn, "SELECT id FROM meetings WHERE project_id = ? LIMIT 1", (pid,)))
update_applied = bool(db.rows(conn, "SELECT id FROM audit_log WHERE action = 'plan.update_applied' LIMIT 1"))
done = {"plan": bool(tasks), "meeting": meeting_saved or "meeting" in st.session_state,
        "board": update_applied, "report": "report" in st.session_state}
STEPS = {"plan": "1  Plan", "meeting": "2  Meeting", "board": "3  Board", "report": "4  Report", "audit": "Audit log"}
st.session_state.setdefault("step", "plan")
st.segmented_control("Step", options=list(STEPS), key="step", label_visibility="collapsed",
                     format_func=lambda s: STEPS[s] + ("  ✓" if done.get(s) else ""))
step = st.session_state.step or "plan"

# ---------- 1. Plan ----------
if step == "plan":
    in_scope = sum(c["type"] == "in_scope" for c in clauses)
    excluded = sum(c["type"] == "exclusion" for c in clauses)
    raw(f'<p class="muted"><span class="agent delivery">Delivery Agent</span>&nbsp; turns the Statement of Work '
        f'into a plan. You check it and approve it.</p>')

    with st.container(border=True):
        st.markdown(f"**Statement of Work:** {plain(proj['name'])}, {len(clauses)} clauses "
                    f"({in_scope} in scope, {excluded} excluded)")
        with st.expander("Read the SOW"):
            for c in clauses:
                raw(ui.highlight_clause(c["clause_no"], c["text"], None))
        with st.expander("Rate card for extra work"):
            st.dataframe(pd.DataFrame(db.rows(conn, "SELECT work_type, description, min_hours, max_hours, role, "
                                                    "hourly_rate FROM rate_card")), hide_index=True, width="stretch")
        with st.expander("Use a different SOW"):
            st.caption("A markdown or text file with lines like “Start date: 2027-01-04” and “Go-live date: 2027-01-15”, "
                       "then numbered clauses under “## 2. In scope” and “## 3. Exclusions”. Saved demo answers only "
                       "cover the sample SOW, so a new one needs the model online.")
            up = st.file_uploader("SOW file", type=["md", "txt"], label_visibility="collapsed")
            if up is not None:
                text = up.getvalue().decode("utf-8", errors="replace")
                problems = project.check_sow(text)
                if problems:
                    st.error("This file can't be used yet. " + " ".join(problems))
                else:
                    st.button("Replace the project with this SOW", on_click=reset_project, args=(text,),
                              help="Clears the current plan, meetings and reports.")

    result = st.session_state.get("setup")
    if not tasks and not result and st.button("Draft the plan", type="primary"):
        result = st.session_state.setup = ui.run_graph(
            SETUP_GRAPH, {"project": proj, "clauses": clauses, "trace": []},
            {"draft_plan": "Drafted tasks from the in-scope clauses",
             "check_plan": "Checked the plan in code and found the critical path",
             "revise_plan": "Revised the plan using the scheduler's feedback"},
            "Delivery Agent is drafting the plan", "Plan drafted and checked")

    if tasks:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))
        st.markdown(f"#### Approved plan: {len(tasks)} tasks, go-live {ui.fmt_day(sched.end_date)}")
        st.altair_chart(ui.gantt(tasks, sched, date.fromisoformat(proj["current_deadline"])), width="stretch")
        st.caption("Dark bars are the critical path: a day lost on any of them moves go-live.")
        next_button("Continue to the client meeting", "meeting", "next_plan")
    elif result and result.get("error"):
        st.error(plain(result["error"]))
        why_panel(result.get("trace", []))
    elif result:
        draft, sched = result["draft"], result["schedule"]
        plan_tasks = delivery.to_tasks(draft)
        st.markdown(f"#### Draft plan: {len(plan_tasks)} tasks over {sched.project_days} working days, "
                    f"go-live {ui.fmt_day(sched.end_date)}")
        st.altair_chart(ui.gantt(plan_tasks, sched, date.fromisoformat(proj["original_deadline"])), width="stretch")
        st.caption("Dark bars are the critical path: a day lost on any of them moves go-live. "
                   "Dates and the critical path are calculated in code, not by the model.")
        for w in result.get("warnings", []):
            st.warning(plain(w))
        if result.get("revisions"):
            st.info(f"The agent revised its first draft {result['revisions']} time(s) after the code checks.")
        if draft.assumptions:
            st.markdown("**Assumptions to confirm with the client**")
            for a in draft.assumptions:
                st.markdown(f"- {plain(a)}")
        with st.expander("Task details"):
            st.dataframe(pd.DataFrame([{
                "Task": t.id, "Name": t.name, "Role": t.role, "Days": t.estimate_days,
                "After": ", ".join(t.depends_on), "Start": sched.times[t.id].start_date,
                "End": sched.times[t.id].end_date, "Slack (days)": sched.times[t.id].slack, "SOW": t.sow_clause,
            } for t in draft.tasks]), hide_index=True, width="stretch")
        why_panel(result.get("trace", []))
        if st.button("Approve plan", type="primary", help="Nothing reaches the board until you approve."):
            delivery.approve_plan(conn, pid, draft)
            st.rerun()
    else:
        raw('<div class="empty">No plan yet. Draft one from the SOW: it takes a few seconds, and nothing is saved '
            'until you approve it.</div>')

# ---------- 2. Meeting ----------
elif step == "meeting":
    raw('<p class="muted"><span class="agent scope">Scope Guard</span>&nbsp; reads the client meeting, writes the '
        'minutes and checks every request against the SOW. For extra work it asks the '
        '<span class="agent delivery">Delivery Agent</span>&nbsp; what happens to go-live.</p>')
    if not tasks:
        raw('<div class="empty">Approve a plan first: Scope Guard needs it to work out the effect of extra work on '
            'go-live.</div>')
        st.button("Go to the plan", on_click=go, args=("plan",))
    else:
        bf = report.meeting_brief(conn, pid, config.TODAY)
        with st.expander(f"Before the call: your brief (status {bf['rag']})"):
            st.markdown(f"Go-live agreed {ui.fmt_day(bf['deadline'])}, projected {ui.fmt_day(bf['projected_end'])}.")
            st.markdown("**Suggested agenda**")
            for i, item in enumerate(bf["agenda"], 1):
                st.markdown(f"{i}\\. {plain(item)}")
            for r in bf["risks"]:
                raw(ui.risk_html(r["level"], r["text"]))

        with st.expander("Meeting transcript: weekly check-in, Wed 9 Dec"):
            transcript = st.text_area("Transcript", (config.SAMPLE_DIR / "transcript.txt").read_text(), height=300,
                                      label_visibility="collapsed")
        if "meeting" not in st.session_state and st.button("Run Scope Guard on this meeting", type="primary"):
            st.session_state.meeting = ui.run_graph(
                MEETING_GRAPH, {
                    "project": proj, "transcript": transcript, "tasks": tasks,
                    "clauses": db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses WHERE project_id = ?", (pid,)),
                    "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "trace": []},
                {"extract_meeting": "Wrote the minutes and listed the client's requests",
                 "check_scope": "Checked each request against the SOW and verified the quoted clauses",
                 "estimate": "Estimated extra work from the rate card",
                 "delivery_schedule_impact": "Asked the Delivery Agent what each extra does to go-live",
                 "draft_change_requests": "Drafted the change request emails"},
                "Scope Guard is working through the meeting", "Meeting processed")
            st.session_state.pop("meeting_id", None)
            st.rerun()  # refresh the step ticks; the results below come from session state

        mt = st.session_state.get("meeting")
        if mt and mt.get("error"):
            st.error(plain(mt["error"]))
            why_panel(mt.get("trace", []))
        elif mt:
            ex, results = mt["extraction"], mt["results"]

            def ensure_minutes_saved() -> None:
                if "meeting_id" not in st.session_state:
                    st.session_state.meeting_id = scope.save_meeting(conn, pid, str(config.TODAY), transcript, ex, results)

            counts = {v: sum(r["final_verdict"] == v for r in results) for v in ui.VERDICT}
            raw(f'<h4 style="margin:18px 0 6px">{len(results)} client requests</h4><p class="tally">'
                + "".join(f'<span>{ui.verdict_pill(v)} {n}</span>' for v, n in counts.items() if n) + "</p>")

            for r in results:
                fv = r["final_verdict"]
                color = ui.VERDICT[fv][1]
                card = [f'<div class="req" style="border-left-color:{color}">', ui.verdict_pill(fv),
                        f'<div class="what">{h(r["text"])}</div>',
                        f'<div class="said">“{h(r["source_quote"])}” <span class="who">{h(r["speaker"])}, client</span></div>']
                if r.get("clause"):
                    card.append(ui.highlight_clause(r["clause"]["clause_no"], r["clause"]["text"], r.get("clause_quote")))
                card.append(f'<div class="reason">{h(r["reason"])}</div>')
                if fv != r["verdict"]:
                    card.append(f'<div class="warn">The agent said {h(r["verdict"].replace("_", " "))}, but a code check '
                                f'failed, so this one is yours to decide.</div>')
                elif fv == "unclear":
                    card.append('<div class="warn" style="color:#8A5A00">The SOW does not settle this one, so it is '
                                'yours to decide.</div>')
                if r.get("impact"):
                    est, imp = r["estimate"], r["impact"]
                    late = "late" if imp["deadline_missed"] else ""
                    card.append(f"""<div class="handoff">
<div class="row"><span class="agent scope">Scope Guard</span> asked <span class="agent delivery">Delivery Agent</span>
what {h(f"{est['hours_min']:g}–{est['hours_max']:g}")} hours of {h(est['role'])} work does to go-live.</div>
<div class="nums">
<div><div class="k">Effort</div><div class="v">{h(f"{est['hours_min']:g}–{est['hours_max']:g} h")}</div></div>
<div><div class="k">Cost</div><div class="v">{h(f"${money(est['cost_min'])}–{money(est['cost_max'])}")}</div></div>
<div><div class="k">Go-live</div><div class="v {late}">{h(f"+{imp['days_added']} working days" if imp['days_added'] else "No change")}</div></div>
</div>
{ui.slip_track(proj['start_date'], proj['current_deadline'], imp['new_end_date'])}
</div>""")
                elif fv == "out_of_scope":
                    card.append('<div class="warn">No rate-card work type fits, so you need to estimate this one.</div>')
                card.append("</div>")
                raw("".join(card))

                if r.get("email"):
                    key = f"cr_{r['id']}"
                    if st.session_state.get(key):
                        st.success("Change request approved and marked as sent.")
                    else:
                        with st.expander(f"Review the change request email: {plain(r['email_subject'])}"):
                            st.code(r["email"], language=None, wrap_lines=True)
                        if st.button("Approve and send change request", key=f"btn_{key}", type="primary",
                                     help="Nothing goes to the client without your approval. The demo marks it as sent."):
                            ensure_minutes_saved()
                            scope.save_change_request(conn, pid, r)
                            st.session_state[key] = True
                            st.rerun()
                with st.expander("Checks behind this verdict"):
                    for chk in r["checks"]:
                        st.markdown(f"- {plain(chk)}")
                st.write("")

            st.markdown("#### Minutes")
            left, right = st.columns([3, 2], gap="large")
            with left:
                st.markdown(plain(ex.summary))
                for d in ex.decisions:
                    st.markdown(f"**Decision:** {plain(d)}")
            with right:
                st.markdown("**Action items**")
                for a in ex.action_items:
                    due = f", due {plain(a.due)}" if a.due else ""
                    st.markdown(f"- {plain(a.text)} ({plain(a.owner)}, {a.owner_side}{due})")
            if "meeting_id" in st.session_state:
                st.caption("Minutes saved.")
            elif st.button("Save minutes"):
                ensure_minutes_saved()
                st.rerun()
            why_panel(mt.get("trace", []))
            next_button("Continue to the board", "board", "next_meeting")

# ---------- 3. Board ----------
elif step == "board":
    raw('<p class="muted"><span class="agent delivery">Delivery Agent</span>&nbsp; updates the board from one sentence. '
        'You see the change before it is saved.</p>')
    if not tasks:
        raw('<div class="empty">No approved plan yet, so there is no board.</div>')
        st.button("Go to the plan", on_click=go, args=("plan",))
    else:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))
        update_text = st.text_input("Tell the Delivery Agent what changed", SAMPLE_UPDATE)
        if st.button("Update the board", type="primary"):
            st.session_state.update = ui.run_graph(
                UPDATE_GRAPH, {"text": update_text, "project": proj, "tasks": tasks, "today": config.TODAY, "trace": []},
                {"interpret_update": "Turned the sentence into task changes",
                 "preview_update": "Recalculated the schedule and risks"},
                "Delivery Agent is reading your update", "Changes ready to review")
        upd = st.session_state.get("update")
        if upd and upd.get("error"):
            st.error(plain(upd["error"]))
        elif upd:
            pv = upd["preview"]
            with st.container(border=True):
                st.markdown("**Proposed changes, not saved yet**")
                for c in pv["changes"]:
                    st.markdown(f"- {plain(c)}")
                for r in pv["rejected"]:
                    st.warning(f"Rejected by the code checks: {plain(r)}")
                moved = "unchanged" if pv["end_after"] == pv["end_before"] else \
                    f"{ui.fmt_day(pv['end_before'])} → {ui.fmt_day(pv['end_after'])}"
                st.markdown(f"Go-live: {moved}")
                for r in pv["new_risks"]:
                    raw(ui.risk_html(r["level"], "New: " + r["text"]))
                a, b, _ = st.columns([1, 1, 3])
                if a.button("Apply to the board", type="primary"):
                    delivery.save_update(conn, pid, update_text, upd["calls"], tasks, pv["plan"])
                    del st.session_state["update"]
                    st.rerun()
                if b.button("Discard"):
                    del st.session_state["update"]
                    st.rerun()
            why_panel(upd.get("trace", []))

        st.markdown(f"#### Board: go-live {ui.fmt_day(sched.end_date)}"
                    + ("" if sched.end_date <= date.fromisoformat(proj["current_deadline"])
                       else f", {plain(proj['current_deadline'])} agreed"))
        cols = st.columns(4, gap="small")
        for col, status in zip(cols, ["todo", "in_progress", "blocked", "done"]):
            items = [t for t in tasks if t.status == status]
            cards = [f'<div class="col-h">{h(status.replace("_", " ").capitalize())} <span class="n">{len(items)}</span></div>']
            for t in items:
                tt = sched.times[t.id]
                cls = "blocked" if status == "blocked" else ("crit" if tt.critical and status != "done" else "")
                why = f'<div class="why">{h(t.blocked_reason)}</div>' if t.blocked_reason else ""
                crit = ", critical path" if tt.critical and status != "done" else ""
                cards.append(f'<div class="task {cls}"><div class="id">{h(t.id)}</div><div class="name">{h(t.name)}</div>'
                             f'<div class="when">{h(ui.fmt_day(tt.start_date))} to {h(ui.fmt_day(tt.end_date))}{h(crit)}</div>{why}</div>')
            with col:
                raw("".join(cards))

        risks = get_risks(tasks, sched, date.fromisoformat(proj["current_deadline"]), today=config.TODAY)
        st.markdown("#### Risks")
        if not risks:
            st.caption("No risks right now.")
        for r in risks:
            raw(ui.risk_html(r["level"], r["text"]))
        if any(r["level"] == "HIGH" for r in risks):
            teams_button("Send the high risks to Teams", lambda: teams.risk_card(proj["name"], risks),
                         key="teams_risk", audit_action="teams.risk_alert_posted")
        next_button("Continue to the report", "report", "next_board")

# ---------- 4. Report ----------
elif step == "report":
    raw('<p class="muted"><span class="agent delivery">Delivery Agent</span>&nbsp; writes the weekly status report from '
        'live project data. The status colour is set by rule, not by the model.</p>')
    a, b, c, d = st.columns(4)
    a.metric("Requests caught", margin["requests_caught"], help="Out-of-scope client requests found in meetings")
    b.metric("Unpaid work priced", f"${money(margin['value_min'])}–{money(margin['value_max'])}"
             if margin["change_requests"] else "$0")
    c.metric("Hours", f"{margin['hours_min']:g}–{margin['hours_max']:g}" if margin["change_requests"] else "0")
    d.metric("Client approved", f"{margin['approved']} of {margin['change_requests']}")

    crs = db.rows(conn, "SELECT c.*, r.text AS request FROM change_requests c LEFT JOIN requests r "
                        "ON r.id = json_extract(c.request_ids, '$[0]') WHERE c.project_id = ? ORDER BY c.id", (pid,))
    if crs:
        st.markdown("#### Change requests")
        for cr in crs:
            with st.container(border=True):
                left, right = st.columns([3, 2])
                status = {"sent": "Waiting for the client", "approved": "Approved by the client",
                          "declined": "Declined by the client", "draft": "Draft"}[cr["status"]]
                left.markdown(f"**CR-{cr['id']}**: {plain(cr['request'] or '')}  \n"
                              f"${money(cr['cost_min'])}–{money(cr['cost_max'])}, +{cr['days_added']} working days. "
                              f"{status}.")
                if cr["status"] == "sent":
                    x, y = right.columns(2)
                    if x.button("Client approved", key=f"cr_ok_{cr['id']}",
                                help="The Delivery Agent adds the work to the plan and moves the official go-live."):
                        res = delivery.client_decision(conn, pid, cr["id"], approved=True)
                        st.toast(f"Added {res['task']}. Go-live is now {ui.fmt_day(res['new_deadline'])}.")
                        st.rerun()
                    if y.button("Client declined", key=f"cr_no_{cr['id']}"):
                        delivery.client_decision(conn, pid, cr["id"], approved=False)
                        st.rerun()

    st.markdown("#### Weekly status report")
    if not tasks:
        raw('<div class="empty">Approve a plan first; the report is written from the live plan.</div>')
    elif st.button("Write this week's report", type="primary"):
        trace: list = []
        facts = report.status_facts(conn, pid, config.TODAY)
        try:
            with st.status("Delivery Agent is writing the report", expanded=False) as s:
                st.session_state.report = {"facts": facts, "narrative": report.write_narrative(facts, trace=trace),
                                           "trace": trace}
                s.update(label="Report written", state="complete")
        except Exception as e:
            st.session_state.report = {"error": str(e), "trace": trace}
        st.rerun()

    rp = st.session_state.get("report")
    if rp and rp.get("error"):
        st.error(plain(rp["error"]))
    elif rp:
        f, n = rp["facts"], rp["narrative"]
        doc = [f'<div class="doc">{ui.rag_pill(f["rag"])}',
               f'<div class="headline">{h(n.headline)}</div><p>{h(n.summary)}</p>',
               f'<p class="muted">Go-live agreed {h(ui.fmt_day(f["deadline"]))}, projected '
               f'{h(ui.fmt_day(f["projected_end"]))}. {len(f["tasks"]["done"])} of '
               f'{sum(len(v) for v in f["tasks"].values())} tasks done.</p>']
        if f["risks"]:
            doc.append("<h4>Risks</h4>" + "".join(ui.risk_html(r["level"], r["text"]) for r in f["risks"]))
        if f["change_requests"]:
            doc.append("<h4>Change requests</h4><ul>" + "".join(
                f'<li>CR-{h(c["id"])}: {h(c["request"])}. {h(c["cost"])}, +{h(c["days_added"])} days, {h(c["status"])}.</li>'
                for c in f["change_requests"]) + "</ul>")
        if f["needs_pm_decision"]:
            doc.append("<h4>Open scope questions</h4><ul>" + "".join(
                f'<li>{h(u["text"])} (raised by {h(u["speaker"])})</li>' for u in f["needs_pm_decision"]) + "</ul>")
        doc.append("<h4>Next steps</h4><ul>" + "".join(f"<li>{h(x)}</li>" for x in n.next_steps) + "</ul>")
        if n.asks_of_client:
            doc.append("<h4>What we need from you</h4><ul>" + "".join(f"<li>{h(x)}</li>" for x in n.asks_of_client) + "</ul>")
        doc.append("</div>")
        raw("".join(doc))
        st.write("")
        x, y = st.columns([1, 3])
        with x:
            st.download_button("Download report", report.render_markdown(f, n),
                               file_name=f"status-{f['today']}.md", mime="text/markdown")
        with y:
            teams_button("Post the report to Teams", lambda: teams.status_card(f, n),
                         key="teams_report", audit_action="teams.status_report_posted")
        why_panel(rp.get("trace", []))

# ---------- audit ----------
else:
    st.markdown("#### Audit log")
    st.caption("Every agent action and every approval, newest first.")
    st.dataframe(pd.DataFrame(db.rows(conn, "SELECT created_at AS time, actor, action FROM audit_log ORDER BY id DESC")),
                 hide_index=True, width="stretch")
