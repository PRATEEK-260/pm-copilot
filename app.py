"""PM Copilot: Streamlit front end. Run with: uv run streamlit run app.py"""

import os
from datetime import date

import pandas as pd
import streamlit as st

from pmcopilot import config, db, delivery, project
from pmcopilot.graph import SETUP_GRAPH
from pmcopilot.schedule import compute, get_risks

st.set_page_config(page_title="PM Copilot", page_icon="🧭", layout="wide")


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
    st.markdown(f"**{proj['name']}**  \n{proj['client']}")
    st.markdown(f"Start **{proj['start_date']}** · Go-live **{proj['current_deadline']}**")
    if proj["current_deadline"] != proj["original_deadline"]:
        st.warning(f"Moved from {proj['original_deadline']}")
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

tab_setup, tab_meeting, tab_board, tab_audit = st.tabs(["1 · Plan from SOW", "2 · Meeting", "3 · Board", "Audit log"])


def why_panel(trace: list[dict]):
    with st.expander("Why? — what the agent did"):
        for i, s in enumerate(trace, 1):
            if s["kind"] == "llm":
                st.markdown(f"{i}. **LLM** `{s['step']}` → schema `{s['schema']}` · {s['source']} · "
                            f"{s['attempts']} attempt(s) · {s['ms']} ms")
            else:
                extra = {k: v for k, v in s.items() if k not in ("kind", "step", "ms")}
                st.markdown(f"{i}. **Code** `{s['step']}` · {s['ms']} ms · {extra}")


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
            st.error(result["error"])
        else:
            draft, sched = result["draft"], result["schedule"]
            c1, c2, c3 = st.columns(3)
            c1.metric("Tasks", len(draft.tasks))
            c2.metric("Working days", sched.project_days)
            c3.metric("Go-live", str(sched.end_date))
            st.dataframe(plan_table(draft, sched), hide_index=True, width="stretch")
            st.markdown("**Critical path:** " + " → ".join(sched.critical_path))
            for w in result.get("warnings", []):
                st.warning(w)
            for a in draft.assumptions:
                st.info(f"Assumption: {a}")
            if st.button("✅ Approve plan", help="Nothing reaches the board until the PM approves."):
                delivery.approve_plan(conn, pid, draft)
                st.success("Plan approved and saved to the board.")
        why_panel(result.get("trace", []))

# ---------- 2. Meeting ----------
with tab_meeting:
    st.subheader("Client meeting transcript")
    transcript = st.text_area("Transcript", (config.SAMPLE_DIR / "transcript.txt").read_text(), height=360)
    st.info("Scope Guard (minutes, request extraction, scope verdicts, change requests) is next on the build plan.")

# ---------- 3. Board ----------
with tab_board:
    tasks = delivery.load_tasks(conn, pid)
    if not tasks:
        st.info("No approved plan yet. Draft and approve one in tab 1.")
    else:
        sched = compute(tasks, date.fromisoformat(proj["start_date"]))
        st.markdown(f"Projected go-live **{sched.end_date}** · deadline **{proj['current_deadline']}**")
        cols = st.columns(4)
        for col, status in zip(cols, ["todo", "in_progress", "blocked", "done"]):
            with col:
                st.markdown(f"**{status.replace('_', ' ').title()}**")
                for t in tasks:
                    if t.status == status:
                        crit = " · critical" if sched.times[t.id].critical else ""
                        st.markdown(f"`{t.id}` {t.name}  \n<small>{sched.times[t.id].start_date} → "
                                    f"{sched.times[t.id].end_date}{crit}</small>", unsafe_allow_html=True)
        risks = get_risks(tasks, sched, date.fromisoformat(proj["current_deadline"]), today=date.today())
        st.subheader("Risks")
        if not risks:
            st.success("No risks flagged.")
        for r in risks:
            (st.error if r["level"] == "HIGH" else st.warning)(f"**{r['level']}** · {r['text']}")

# ---------- audit ----------
with tab_audit:
    st.dataframe(pd.DataFrame(db.rows(conn, "SELECT created_at, actor, action FROM audit_log ORDER BY id DESC")),
                 hide_index=True, width="stretch")
