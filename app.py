"""PM Copilot: Streamlit front end. Run with: uv run streamlit run app.py

One guided flow, Proposal -> Plan -> Team -> Meeting -> Board -> Client update, laid out as a marked-up contract.
All text from the LLM, the transcript or the SOW is escaped: ui.h() in HTML, plain() in markdown.
"""

import os
from datetime import date

import pandas as pd
import streamlit as st

import ui
from pmcopilot import comms, config, db, delivery, project, proposal, report, scope, team, teams
from pmcopilot.demo import SAMPLE_UPDATE
from pmcopilot.graph import MEETING_GRAPH, SETUP_GRAPH, UPDATE_GRAPH
from pmcopilot.safe import plain
from pmcopilot.schedule import compute, get_risks
from ui import h, money, raw

st.set_page_config(page_title="PM Copilot", page_icon="🧭", layout="wide", initial_sidebar_state="collapsed")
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


def sign_and_start(version: int) -> None:
    """Callback, so it can move to the plan step before the step bar is drawn."""
    proposal.sign(get_conn(), version)
    st.session_state.step = "plan"


def use_sample_sow() -> None:
    """Skip the proposal: start from the signed sample SOW."""
    project.load_sample(get_conn())
    st.session_state.step = "plan"


conn = get_conn()
pending = st.session_state.pop("pending_sow", None)
if pending and not db.rows(conn, "SELECT id FROM projects LIMIT 1"):
    project.load_sow(conn, pending)
found = db.rows(conn, "SELECT * FROM projects ORDER BY id LIMIT 1")
proj = found[0] if found else None  # no project until a scope is signed
pid = proj["id"] if proj else None

# A restart in any browser session wipes the database. Results this session still holds belong to the old one.
first = db.rows(conn, "SELECT created_at FROM audit_log ORDER BY id LIMIT 1")
generation = first[0]["created_at"] if first else "empty"
if st.session_state.get("generation") != generation:
    for k in [k for k in st.session_state if k in ("setup", "meeting", "meeting_id", "update", "report", "owner_overrides")
              or k.startswith(("cr_", "update_sent"))]:
        del st.session_state[k]
    st.session_state.generation = generation

clauses = db.rows(conn, "SELECT clause_no, type, text FROM sow_clauses WHERE project_id = ? ORDER BY id", (pid,)) if proj else []
sow_full = db.rows(conn, "SELECT clause_no, type, text, section FROM sow_clauses WHERE project_id = ? ORDER BY id",
                   (pid,)) if proj else []
tasks = delivery.load_tasks(conn, pid) if proj else []
margin = report.margin(conn, pid) if proj else None
versions = proposal.versions(conn)


def go(step: str) -> None:
    st.session_state.step = step


def next_button(label: str, step: str, key: str) -> None:
    st.write("")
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


# ---------- sidebar: settings only (collapsed by default) ----------
with st.sidebar:
    st.markdown("### Settings")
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
              help="Clears everything and starts again from the discovery call. Saved agent answers are kept.")

# ---------- letterhead and steps ----------
if proj:
    ui.letterhead(proj, margin)
else:
    ui.letterhead_draft(versions[-1]["proposal"] if versions else None)

meeting_saved = bool(proj) and bool(db.rows(conn, "SELECT id FROM meetings WHERE project_id = ? LIMIT 1", (pid,)))
update_applied = bool(db.rows(conn, "SELECT id FROM audit_log WHERE action = 'plan.update_applied' LIMIT 1"))
client_updated = bool(db.rows(conn, "SELECT id FROM client_log WHERE kind = 'status_update' LIMIT 1"))
done = {"proposal": bool(proj), "plan": bool(tasks), "team": bool(tasks) and all(t.owner for t in tasks),
        "meeting": meeting_saved or "meeting" in st.session_state, "board": update_applied, "update": client_updated}
STEPS = {"proposal": "1. Proposal", "plan": "2. Plan", "team": "3. Team", "meeting": "4. Meeting", "board": "5. Board",
         "update": "6. Client update", "audit": "Audit log"}
st.session_state.setdefault("step", "plan" if proj else "proposal")
st.segmented_control("Step", options=list(STEPS), key="step", label_visibility="collapsed",
                     format_func=lambda s: STEPS[s] + (" ✓" if done.get(s) else ""))
step = st.session_state.step or ("plan" if proj else "proposal")

# ---------- 1. Proposal ----------
if step == "proposal":
    st.session_state.setdefault("discovery_text", (config.SAMPLE_DIR / "discovery.txt").read_text())
    call = st.session_state.discovery_text
    latest = versions[-1] if versions else None
    if err := st.session_state.pop("proposal_error", None):
        st.error(plain(err))

    if not latest:
        raw('<p class="lede"><span class="who-amber">Scope Guard</span> drafts the proposed scope from your discovery '
            'call. Every line must quote what was said, so nothing is promised by accident.</p>')
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown("#### The discovery call, Wed 2 Dec")
            raw(ui.transcript_html(call))
            with st.expander("Edit the transcript"):
                st.text_area("Discovery call", height=260, label_visibility="collapsed", key="discovery_text")
        with right:
            raw('<p class="muted">You review the draft before anything goes to the client.</p>')
            if st.button("Draft the proposed scope", type="primary"):
                with st.status("Scope Guard is drafting the scope", expanded=True) as status:
                    try:
                        proposal.save_version(conn, proposal.draft(call))
                        st.write("✓ Drafted the scope and quoted the call for every line")
                        status.update(label="Proposal drafted", state="complete")
                    except Exception as e:
                        st.session_state.proposal_error = ui.friendly_error(e)
                        status.update(label="Stopped", state="error")
                st.rerun()
            st.write("")
            st.markdown("#### Already have a signed SOW?")
            st.button("Use the signed sample SOW", on_click=use_sample_sow,
                      help="Skips the proposal and starts from the sample Knowledge Base Copilot SOW.")
            with st.expander("Upload a signed SOW"):
                st.caption("A markdown or text file with lines like “Start date: 2027-01-04” and “Go-live date: 2027-01-15”, "
                           "then numbered clauses under “## 2. In scope” and “## 3. Exclusions”.")
                up = st.file_uploader("SOW file", type=["md", "txt"], label_visibility="collapsed")
                if up is not None:
                    text = up.getvalue().decode("utf-8", errors="replace")
                    problems = project.check_sow(text)
                    if problems:
                        st.error("This file can't be used yet. " + " ".join(problems))
                    else:
                        st.button("Start the project from this SOW", on_click=reset_project, args=(text,))
    else:
        v, p, status = latest["version"], latest["proposal"], latest["status"]
        prev = versions[-2]["proposal"] if len(versions) > 1 else None
        sources = [call] + [x["client_reply"] for x in versions if x["client_reply"]]
        chk = proposal.check(p, sources)
        changes = proposal.diff(prev, p) if prev else None
        left, right = st.columns([3, 2], gap="large")
        with left:
            raw(ui.proposal_doc(p, v, status, changes, chk["ungrounded"], proposal.go_live(p)))
        with right:
            for w in chk["warnings"]:
                st.warning(plain(w))
            if status == "draft":
                raw(f'<p class="lede">Check version {h(v)}. When it’s right, approve the email to '
                    f'{h(p.client_contact)}.</p>')
                subject, body = proposal.email(p, v, changes)
                with st.expander("Read the email first"):
                    st.code(body, language=None, wrap_lines=True)
                if st.button("Approve and send to the client", type="primary",
                             help="The demo logs the email as sent; it does not send real email."):
                    proposal.send(conn, v, subject, body)
                    st.rerun()
            elif status == "sent":
                raw(f'<p class="lede">Version {h(v)} is with {h(p.client_contact)}. Record their reply.</p>')
                samples = proposal.sample_replies()
                labels = [x["label"] for x in samples] + ["Paste a reply"]
                choice = st.selectbox("Client's reply", labels, index=0 if v == 1 else min(1, len(samples) - 1),
                                      key=f"reply_choice_{v}")
                default = next((x["text"] for x in samples if x["label"] == choice), "")
                reply = st.text_area("Reply", value=default, height=140, key=f"reply_text_{v}_{choice}")
                approving = next((x["approve"] for x in samples if x["label"] == choice), True)
                a, b = st.columns(2)
                if a.button("Client approved", type="primary" if approving else "secondary", key=f"approve_{v}"):
                    proposal.record_reply(conn, v, reply or "Approved.", approved=True)
                    st.rerun()
                if b.button("Client asked for changes", type="secondary" if approving else "primary", key=f"changes_{v}"):
                    if not reply.strip():
                        st.error("Paste the client's reply first, so Scope Guard knows what to change.")
                    else:
                        proposal.record_reply(conn, v, reply, approved=False)
                        with st.status("Scope Guard is revising the scope", expanded=True) as st_:
                            try:
                                proposal.save_version(conn, proposal.revise(p, reply, call))
                                st.write("✓ Changed only what the client asked for")
                                st_.update(label="Revised scope ready", state="complete")
                            except Exception as e:
                                st.session_state.proposal_error = ui.friendly_error(e)
                                st_.update(label="Stopped", state="error")
                        st.rerun()
            elif status == "revision_requested":
                raw('<p class="lede">The client asked for changes, but the revision didn’t finish.</p>')
                if st.button("Revise the scope", type="primary"):
                    try:
                        proposal.save_version(conn, proposal.revise(p, latest["client_reply"], call))
                    except Exception as e:
                        st.session_state.proposal_error = ui.friendly_error(e)
                    st.rerun()
            elif not proj:
                raw('<p class="lede">The client approved it. Sign it to turn it into the Statement of Work the '
                    'plan, the team and Scope Guard all work from.</p>')
                st.button("Sign and start the project", type="primary", on_click=sign_and_start, args=(v,))
            else:
                raw('<p class="pen green">Signed. This is now the Statement of Work.</p>')
                next_button("Continue to the plan", "plan", "next_proposal")
            with st.expander(f"History: {len(versions)} version(s)"):
                for x in versions:
                    st.markdown(f"**v{x['version']}**: {x['status'].replace('_', ' ')}"
                                + (f". Client said: “{plain(x['client_reply'])}”" if x["client_reply"] else ""))

elif not proj and step != "audit":
    raw('<p class="empty">No signed scope yet. Start with the proposal: the plan, the team and Scope Guard all work '
        'from the signed Statement of Work.</p>')
    st.button("Go to the proposal", on_click=go, args=("proposal",))

# ---------- 2. Plan ----------
elif step == "plan":
    in_scope = sum(c["type"] == "in_scope" for c in clauses)
    excluded = sum(c["type"] == "exclusion" for c in clauses)
    result = st.session_state.get("setup")

    if not tasks and not result:
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(f"#### The Statement of Work")
            st.caption(f"{len(clauses)} clauses: {in_scope} in scope, {excluded} excluded")
            raw(ui.sow_document(sow_full))
        with right:
            raw('<p class="lede">The <span class="who-blue">Delivery Agent</span> reads the in-scope clauses and drafts '
                'a plan. Code then checks it and works out the dates and the critical path.</p>')
            raw('<p class="muted">Nothing is saved until you approve it.</p>')
            if st.button("Draft the plan", type="primary"):
                st.session_state.setup = ui.run_graph(
                    SETUP_GRAPH, {"project": proj, "clauses": clauses, "trace": []},
                    {"draft_plan": "Drafted tasks from the in-scope clauses",
                     "check_plan": "Checked the plan in code and found the critical path",
                     "revise_plan": "Revised the plan using the scheduler's feedback"},
                    "Delivery Agent is drafting the plan", "Plan drafted and checked")
                st.rerun()
            st.write("")
            with st.expander("Rate card for extra work"):
                st.dataframe(pd.DataFrame(db.rows(conn, "SELECT description AS work, min_hours, max_hours, role, "
                                                        "hourly_rate FROM rate_card")), hide_index=True, width="stretch")

    elif tasks:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))
        st.markdown(f"### Approved plan: {len(tasks)} tasks, go-live {ui.fmt_day(sched.end_date)}")
        raw('<p class="muted">Blue bars are the critical path: a day lost on any of them moves go-live. '
            'Outlined bars have slack.</p>')
        st.altair_chart(ui.gantt(tasks, sched, date.fromisoformat(proj["current_deadline"])), width="stretch")
        next_button("Continue to the team", "team", "next_plan")

    elif result.get("error"):
        st.error(plain(ui.friendly_error(result["error"])))
        why_panel(result.get("trace", []))
        if st.button("Try again"):
            del st.session_state["setup"]
            st.rerun()

    else:
        draft, sched = result["draft"], result["schedule"]
        plan_tasks = delivery.to_tasks(draft)
        st.markdown(f"### Draft plan: {len(plan_tasks)} tasks over {sched.project_days} working days, "
                    f"go-live {ui.fmt_day(sched.end_date)}")
        raw('<p class="muted">Blue bars are the critical path: a day lost on any of them moves go-live. '
            'Dates and the critical path are calculated in code, not by the model.</p>')
        st.altair_chart(ui.gantt(plan_tasks, sched, date.fromisoformat(proj["original_deadline"])), width="stretch")
        for w in result.get("warnings", []):
            st.warning(plain(w))
        left, right = st.columns([3, 2], gap="large")
        with left:
            if draft.assumptions:
                st.markdown("#### Assumptions to confirm with the client")
                raw('<ul class="agenda">' + "".join(f"<li>{h(a)}</li>" for a in draft.assumptions) + "</ul>")
            if result.get("revisions"):
                raw(f'<p class="pen graphite">Revised {h(result["revisions"])} time(s) after the code checks.</p>')
        with right:
            raw('<p class="muted">Approving puts the plan on the board. You can still change tasks later.</p>')
            if st.button("Approve plan", type="primary"):
                delivery.approve_plan(conn, pid, draft)
                st.rerun()
        with st.expander("Task details"):
            st.dataframe(pd.DataFrame([{
                "Task": t.id, "Name": t.name, "Role": t.role, "Days": t.estimate_days,
                "After": ", ".join(t.depends_on), "Start": sched.times[t.id].start_date,
                "End": sched.times[t.id].end_date, "Slack (days)": sched.times[t.id].slack, "SOW": t.sow_clause,
            } for t in draft.tasks]), hide_index=True, width="stretch")
        why_panel(result.get("trace", []))

# ---------- 3. Team ----------
elif step == "team":
    if not tasks:
        raw('<p class="empty">Approve a plan first; then the Delivery Agent can give each task an owner.</p>')
        st.button("Go to the plan", on_click=go, args=("plan",))
    else:
        people = team.roster(conn)
        start = date.fromisoformat(proj["start_date"])
        deadline = date.fromisoformat(proj["current_deadline"])
        saved = {t.id: t.owner for t in tasks if t.owner}
        overrides = st.session_state.get("owner_overrides") or ({} if len(saved) < len(tasks) else saved)
        res = team.assign(tasks, people, start, fixed=overrides)
        raw('<p class="lede">The <span class="who-blue">Delivery Agent</span> gives each task to someone with the right '
            'role who can finish it earliest, allowing for part-time days and work already on their plate. '
            'Change any owner before you approve.</p>')

        left, right = st.columns([2, 3], gap="large")
        with left:
            st.markdown("#### The team")
            raw('<ul class="agenda">' + "".join(
                f'<li><b>{h(p.name)}</b>, {h(p.role)}, {h(p.days_per_week)} days a week'
                f'<span class="muted"> · {h(f"{res["load"].get(p.name, 0):g}")} days of work</span></li>' for p in people)
                + "</ul>")
            on_time = res["end"] <= deadline
            raw(f'<p class="pen {"green" if on_time else ""}">With this team, go-live is {h(ui.fmt_day(res["end"]))}'
                + ("." if on_time else f": {h((res['end'] - deadline).days)} days after the agreed date.") + "</p>")
            if res["unassigned"]:
                st.warning("Nobody on the team can take " + ", ".join(res["unassigned"]) + ". Add someone with that role.")
        with right:
            st.markdown("#### Who does what")
            names = [p.name for p in people]
            table = pd.DataFrame([{"Task": t.id, "Name": t.name, "Role": t.role,
                                   "Owner": res["tasks"].get(t.id, {}).get("owner"),
                                   "Dates": (f'{ui.fmt_day(res["tasks"][t.id]["start"])} to '
                                             f'{ui.fmt_day(res["tasks"][t.id]["end"])}') if t.id in res["tasks"] else ""}
                                  for t in sorted(tasks, key=lambda t: res["tasks"].get(t.id, {}).get("start_slot", 0))])
            edited = st.data_editor(table, hide_index=True, width="stretch", disabled=["Task", "Name", "Role", "Dates"],
                                    column_config={"Owner": st.column_config.SelectboxColumn("Owner", options=names)},
                                    key="owner_editor")
            picked = {r["Task"]: r["Owner"] for _, r in edited.iterrows() if r["Owner"]}
            if picked != {tid: a["owner"] for tid, a in res["tasks"].items()}:
                st.session_state.owner_overrides = picked
                st.rerun()
        st.altair_chart(ui.team_chart(res, tasks, start, deadline), width="stretch")

        if saved and saved == {tid: a["owner"] for tid, a in res["tasks"].items()}:
            raw('<p class="pen green">Assignments approved. Owners now show on the board.</p>')
            next_button("Continue to the client meeting", "meeting", "next_team")
        elif st.button("Approve assignments", type="primary"):
            team.save(conn, pid, {tid: a["owner"] for tid, a in res["tasks"].items()})
            st.session_state.pop("owner_overrides", None)
            st.rerun()

# ---------- 4. Meeting ----------
elif step == "meeting":
    if not tasks:
        raw('<p class="empty">Approve a plan first. Scope Guard needs it to work out what extra work does to go-live.</p>')
        st.button("Go to the plan", on_click=go, args=("plan",))
    else:
        mt = st.session_state.get("meeting")
        transcript_default = (config.SAMPLE_DIR / "transcript.txt").read_text()
        st.session_state.setdefault("transcript_text", transcript_default)
        transcript = st.session_state.transcript_text

        if not mt:
            raw('<p class="lede"><span class="who-amber">Scope Guard</span> reads the client meeting, writes the minutes '
                'and checks every request against the SOW. For extra work it asks the '
                '<span class="who-blue">Delivery Agent</span> what happens to go-live.</p>')
            bf = report.meeting_brief(conn, pid, config.TODAY)
            left, right = st.columns([2, 3], gap="large")
            with left:
                st.markdown("#### Before the call")
                raw(f'<p class="muted">Your brief from the Delivery Agent. Status {h(bf["rag"])}: go-live agreed '
                    f'{h(ui.fmt_day(bf["deadline"]))}, projected {h(ui.fmt_day(bf["projected_end"]))}.</p>')
                raw('<ol class="agenda">' + "".join(f"<li>{h(item)}</li>" for item in bf["agenda"]) + "</ol>")
            with right:
                st.markdown("#### The meeting: weekly check-in, Wed 9 Dec")
                raw(ui.transcript_html(transcript))
                with st.expander("Edit the transcript"):
                    transcript = st.text_area("Transcript", height=260, label_visibility="collapsed", key="transcript_text")
            if st.button("Run Scope Guard on this meeting", type="primary"):
                st.session_state.meeting = ui.run_graph(
                    MEETING_GRAPH, {
                        "project": proj, "transcript": transcript, "tasks": tasks, "clauses": sow_full,
                        "rate_card": db.rows(conn, "SELECT * FROM rate_card"), "trace": []},
                    {"extract_meeting": "Wrote the minutes and listed the client's requests",
                     "check_scope": "Checked each request against the SOW and verified the quoted clauses",
                     "estimate": "Estimated extra work from the rate card",
                     "delivery_schedule_impact": "Asked the Delivery Agent what each extra does to go-live",
                     "draft_change_requests": "Drafted the change request emails"},
                    "Scope Guard is working through the meeting", "Meeting processed")
                st.session_state.meeting_transcript = transcript
                st.session_state.pop("meeting_id", None)
                st.rerun()

        elif mt.get("error"):
            st.error(plain(ui.friendly_error(mt["error"])))
            why_panel(mt.get("trace", []))
            if st.button("Try again"):
                del st.session_state["meeting"]
                st.rerun()

        else:
            ex, results = mt["extraction"], mt["results"]
            used_transcript = st.session_state.get("meeting_transcript", transcript)

            def ensure_minutes_saved() -> None:
                if "meeting_id" not in st.session_state:
                    st.session_state.meeting_id = scope.save_meeting(conn, pid, str(config.TODAY), used_transcript, ex, results)

            counts = {v: sum(r["final_verdict"] == v for r in results) for v in ui.STAMP}
            st.markdown(f"### Scope Guard found {len(results)} requests in the meeting")
            raw('<div class="tally">' + "".join(f'<span>{ui.stamp(v)}<span class="n">{n}</span></span>'
                                               for v, n in counts.items() if n) + "</div>")

            for i, r in enumerate(results):
                fv = r["final_verdict"]
                main = [f'<div class="said">“{h(r["source_quote"])}”<span class="who">{h(r["speaker"])}, client</span></div>',
                        f'<div class="ask">Asks for: {h(r["text"])}</div>']
                if r.get("clause"):
                    main.append(ui.clause_html(r["clause"]["clause_no"], r["clause"]["text"], r.get("clause_quote"),
                                               r["clause"]["type"]))
                main.append(f'<div class="reason">{h(r["reason"])}</div>')
                side = [ui.stamp(fv, delay_ms=150 * i)]
                if fv != r["verdict"]:
                    side.append(f'<div class="pen graphite">The agent said {h(r["verdict"].replace("_", " "))}, but a code '
                                f'check failed. Your call.</div>')
                elif fv == "unclear":
                    side.append('<div class="pen graphite">The SOW doesn’t settle this. Agree it with the client.</div>')
                elif fv == "in_scope":
                    side.append('<div class="pen green">Covered. No change request needed.</div>')
                if r.get("impact"):
                    est, imp = r["estimate"], r["impact"]
                    side.append(f'<div class="pen"><b>+{h(imp["days_added"])} working days</b><br>'
                                f'go-live {h(ui.fmt_day(imp["new_end_date"]))}<br>'
                                f'{h(f"{est["hours_min"]:g}–{est["hours_max"]:g} h")}, '
                                f'{h(f"${money(est["cost_min"])}–{money(est["cost_max"])}")}</div>')
                    main.append(f'<div class="handoff-line"><span class="who-amber">Scope Guard</span> asked the '
                                f'<span class="who-blue">Delivery Agent</span> what this does to go-live:</div>')
                    main.append(ui.slip_ruler(proj["start_date"], proj["current_deadline"], imp["new_end_date"]))
                elif fv == "out_of_scope":
                    side.append('<div class="pen">No rate-card match. Estimate this one yourself.</div>')
                raw(f'<div class="req"><div>{"".join(main)}</div><div class="side">{"".join(side)}</div></div>')

                if r.get("email"):
                    key = f"cr_{r['id']}"
                    if st.session_state.get(key):
                        raw('<p class="pen green">Change request approved and sent.</p>')
                    else:
                        a, b = st.columns([2, 3])
                        with a:
                            if st.button("Approve and send change request", key=f"btn_{key}", type="primary",
                                         help="Nothing goes to the client without your approval. The demo marks it as sent."):
                                ensure_minutes_saved()
                                scope.save_change_request(conn, pid, r)
                                st.session_state[key] = True
                                st.rerun()
                        with b:
                            with st.expander(f"Read the email first"):
                                st.code(r["email"], language=None, wrap_lines=True)
                with st.expander("Checks behind this verdict"):
                    for chk in r["checks"]:
                        st.markdown(f"- {plain(chk)}")

            st.write("")
            st.markdown("### Minutes")
            left, right = st.columns([3, 2], gap="large")
            with left:
                raw(f'<p class="lede" style="font-size:18px">{h(ex.summary)}</p>')
                for d in ex.decisions:
                    raw(f'<p><b>Decision:</b> {h(d)}</p>')
            with right:
                st.markdown("#### Action items")
                raw('<ul class="agenda">' + "".join(
                    f'<li>{h(a.text)} <span class="muted">({h(a.owner)}, {h(a.owner_side)}'
                    f'{", due " + h(a.due) if a.due else ""})</span></li>' for a in ex.action_items) + "</ul>")
                if "meeting_id" in st.session_state:
                    st.caption("Minutes saved.")
                elif st.button("Save minutes"):
                    ensure_minutes_saved()
                    st.rerun()
            why_panel(mt.get("trace", []))
            next_button("Continue to the board", "board", "next_meeting")

# ---------- 5. Board ----------
elif step == "board":
    if not tasks:
        raw('<p class="empty">No approved plan yet, so there is no board.</p>')
        st.button("Go to the plan", on_click=go, args=("plan",))
    else:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))
        raw('<p class="lede">Tell the <span class="who-blue">Delivery Agent</span> what changed, in one sentence. '
            'You see the changes before they reach the board.</p>')
        update_text = st.text_input("What changed?", SAMPLE_UPDATE)
        upd = st.session_state.get("update")
        if not upd and st.button("Update the board", type="primary"):
            st.session_state.update = ui.run_graph(
                UPDATE_GRAPH, {"text": update_text, "project": proj, "tasks": tasks, "today": config.TODAY,
                               "team": [p.name for p in team.roster(conn)], "trace": []},
                {"interpret_update": "Turned the sentence into task changes",
                 "preview_update": "Recalculated the schedule and risks"},
                "Delivery Agent is reading your update", "Changes ready to review")
            st.rerun()
        if upd and upd.get("error"):
            st.error(plain(ui.friendly_error(upd["error"])))
            if st.button("Try again"):
                del st.session_state["update"]
                st.rerun()
        elif upd:
            pv = upd["preview"]
            moved = "Go-live unchanged." if pv["end_after"] == pv["end_before"] else \
                f"Go-live moves from {ui.fmt_day(pv['end_before'])} to {ui.fmt_day(pv['end_after'])}."
            notes = "".join(f"<li>{h(c)}</li>" for c in pv["changes"])
            notes += "".join(f'<li style="color:var(--red)">Rejected by the code checks: {h(r)}</li>' for r in pv["rejected"])
            raw(f'<div class="req" style="grid-template-columns:1fr"><div><h4>Proposed changes, not saved yet</h4>'
                f'<ul class="agenda">{notes}</ul><p class="muted">{h(moved)}</p>'
                + "".join(ui.risk_html(r["level"], "New: " + r["text"]) for r in pv["new_risks"]) + "</div></div>")
            a, b, _ = st.columns([1, 1, 3])
            if a.button("Apply to the board", type="primary"):
                delivery.save_update(conn, pid, update_text, upd["calls"], tasks, pv["plan"])
                del st.session_state["update"]
                st.rerun()
            if b.button("Discard"):
                del st.session_state["update"]
                st.rerun()
            why_panel(upd.get("trace", []))

        st.write("")
        st.markdown(f"### The board: go-live {ui.fmt_day(sched.end_date)}")
        cols = st.columns(4, gap="medium")
        for col, status in zip(cols, ["todo", "in_progress", "blocked", "done"]):
            items = [t for t in tasks if t.status == status]
            cards = [f'<div class="col-h">{h(status.replace("_", " ").capitalize())}<span class="n">{len(items)}</span></div>']
            for t in items:
                tt = sched.times[t.id]
                cls = status if status in ("done",) else ("crit" if tt.critical else "")
                stamp_html = ui.stamp_text("Blocked", ui.RED) if status == "blocked" else ""
                why = f'<div class="pen">{h(t.blocked_reason)}</div>' if t.blocked_reason else ""
                crit = ", critical path" if tt.critical and status != "done" else ""
                cards.append(f'<div class="card {cls}"><div class="id">{h(t.id)}</div>'
                             f'<div class="name">{h(t.name)}</div>'
                             f'<div class="muted" style="font-size:13px">{h(t.owner or "No owner yet")}</div>'
                             f'<div class="when">{h(ui.fmt_day(tt.start_date))} to {h(ui.fmt_day(tt.end_date))}{h(crit)}</div>'
                             f'{stamp_html}{why}</div>')
            if not items:
                cards.append('<p class="muted">Nothing here.</p>')
            with col:
                raw("".join(cards))

        risks = get_risks(tasks, sched, date.fromisoformat(proj["current_deadline"]), today=config.TODAY)
        st.markdown("### Risks")
        if not risks:
            raw('<p class="pen green">No risks right now.</p>')
        raw("".join(ui.risk_html(r["level"], r["text"]) for r in risks))
        if any(r["level"] == "HIGH" for r in risks):
            teams_button("Send the high risks to Teams", lambda: teams.risk_card(proj["name"], risks),
                         key="teams_risk", audit_action="teams.risk_alert_posted")
        next_button("Continue to the client update", "update", "next_board")

# ---------- 6. Client update ----------
elif step == "update":
    st.write("")
    cols = st.columns(4)
    nums = [
        (str(margin["requests_caught"]), "out-of-scope requests caught", ""),
        (f"${money(margin['value_min'])}–{money(margin['value_max'])}" if margin["change_requests"] else "$0",
         "unpaid work priced instead of given away", "green"),
        (f"{margin['hours_min']:g}–{margin['hours_max']:g}" if margin["change_requests"] else "0", "hours of extra work", ""),
        (f"{margin['approved']} of {margin['change_requests']}", "change requests the client approved", ""),
    ]
    for col, (v, label, cls) in zip(cols, nums):
        col.markdown(f'<div class="big-num {cls}">{h(v)}</div><div class="num-label">{h(label)}</div>',
                     unsafe_allow_html=True)

    crs = db.rows(conn, "SELECT c.*, r.text AS request FROM change_requests c LEFT JOIN requests r "
                        "ON r.id = json_extract(c.request_ids, '$[0]') WHERE c.project_id = ? ORDER BY c.id", (pid,))
    if crs:
        st.write("")
        st.markdown("### Change requests")
        for cr in crs:
            status = {"sent": ("Waiting for the client", ui.GRAPHITE), "approved": ("Client approved", ui.GREEN),
                      "declined": ("Client declined", ui.RED), "draft": ("Draft", ui.GRAPHITE)}[cr["status"]]
            left, right = st.columns([3, 2], gap="large")
            with left:
                raw(f'<div class="req" style="grid-template-columns:1fr;padding-bottom:6px"><div>'
                    f'<div class="ask"><b>CR-{h(cr["id"])}</b>: {h(cr["request"] or "")}</div>'
                    f'<div class="pen">${h(money(cr["cost_min"]))}–{h(money(cr["cost_max"]))}, '
                    f'+{h(cr["days_added"])} working days</div></div></div>')
            with right:
                st.write("")
                if cr["status"] == "sent":
                    raw(f'<p class="muted">{h(status[0])}. Record their answer:</p>')
                    x, y = st.columns(2)
                    if x.button("Client approved", key=f"cr_ok_{cr['id']}",
                                help="The Delivery Agent adds the work to the plan and moves the official go-live."):
                        res = delivery.client_decision(conn, pid, cr["id"], approved=True)
                        st.toast(f"Added {res['task']}. Go-live is now {ui.fmt_day(res['new_deadline'])}.")
                        st.rerun()
                    if y.button("Client declined", key=f"cr_no_{cr['id']}"):
                        delivery.client_decision(conn, pid, cr["id"], approved=False)
                        st.rerun()
                else:
                    raw(ui.stamp_text(status[0], status[1]))

    st.write("")
    st.markdown("### Weekly status report")
    rp = st.session_state.get("report")
    if not tasks:
        raw('<p class="empty">Approve a plan first; the report is written from the live plan.</p>')
    elif not rp:
        raw('<p class="lede">The <span class="who-blue">Delivery Agent</span> writes this week’s report from live '
            'project data. The status colour is set by rule, not by the model.</p>')
        if st.button("Write this week's report", type="primary"):
            trace: list = []
            facts = report.status_facts(conn, pid, config.TODAY)
            with st.status("Delivery Agent is writing the report", expanded=False) as s:
                try:
                    narrative, fallback = report.write_narrative(facts, trace=trace), None
                except Exception as e:  # the report must never fail: same facts, template wording
                    narrative, fallback = report.template_narrative(facts), ui.friendly_error(e)
                st.session_state.report = {"facts": facts, "narrative": narrative, "trace": trace, "fallback": fallback}
                s.update(label="Report written", state="complete")
            st.rerun()

    if rp and rp.get("error"):
        st.error(plain(ui.friendly_error(rp["error"])))
        if st.button("Try again"):
            del st.session_state["report"]
            st.rerun()
    elif rp:
        f, n = rp["facts"], rp["narrative"]
        if rp.get("fallback"):
            st.info("Written from a template with the same live data, because the model is unavailable. "
                    + plain(rp["fallback"]))
        rag_stamp = ui.stamp_text(f"Status {f['rag']}", ui.RAG[f["rag"]])
        doc = [f'<div class="memo"><div class="rag">{rag_stamp}</div>',
               f'<div class="head"><span>To</span><div>Client sponsor, {h(f["client"])}</div>'
               f'<span>From</span><div>Project manager, {h(f["project"])}</div>'
               f'<span>Date</span><div>{h(ui.fmt_day(f["today"]))}</div>'
               f'<span>Go-live</span><div>agreed {h(ui.fmt_day(f["deadline"]))}, projected {h(ui.fmt_day(f["projected_end"]))}. '
               f'{len(f["tasks"]["done"])} of {sum(len(v) for v in f["tasks"].values())} tasks done.</div></div>',
               f'<div class="headline">{h(n.headline)}</div><p>{h(n.summary)}</p>']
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

        st.write("")
        st.markdown("### Update the client")
        contact = comms.client_contact(conn)
        subject, body = comms.update_email(f, n, contact)
        sent_key = f"update_sent_{f['today']}"
        if st.session_state.get(sent_key):
            raw(f'<p class="pen green">Weekly update sent to {h(contact)}.</p>')
        else:
            raw(f'<p class="muted">Built from this report: the agent’s words, the app’s numbers. Check it, then send it '
                f'to {h(contact)}.</p>')
            st.code(body, language=None, wrap_lines=True)
            if st.button("Approve and send the update", type="primary",
                         help="The demo logs it as sent; it does not send real email."):
                comms.send_update(conn, subject, body)
                st.session_state[sent_key] = True
                st.rerun()

    st.write("")
    st.markdown("### Everything the client has heard from us")
    raw(ui.comms_log(comms.history(conn)))

# ---------- audit ----------
else:
    st.markdown("### Audit log")
    st.caption("Every agent action and every approval, newest first.")
    st.dataframe(pd.DataFrame(db.rows(conn, "SELECT created_at AS time, actor, action FROM audit_log ORDER BY id DESC")),
                 hide_index=True, width="stretch")
