"""Presentation helpers for app.py: styles, escaped HTML pieces, the timeline chart and live agent progress.

Every dynamic value that goes into HTML passes through h() (html.escape). Text from the LLM, the transcript or the
SOW is untrusted, so nothing here interpolates it raw.
"""

import html
import re
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

INK, PAPER, COBALT, OCHRE = "#172033", "#F3F5F8", "#2B59C3", "#A86A12"
VERDICT = {  # colour plus a word, never colour alone
    "in_scope": ("In scope", "#1F7A5A", "#E3F2EC"),
    "out_of_scope": ("Out of scope", "#B42318", "#FBE9E7"),
    "unclear": ("Needs your decision", "#8A5A00", "#FFF4D6"),
}
RISK = {"HIGH": ("#B42318", "#FBE9E7"), "MEDIUM": ("#8A5A00", "#FFF4D6"), "LOW": ("#46506A", "#E6EAF1")}
RAG = {"Red": ("#B42318", "#FBE9E7"), "Amber": ("#8A5A00", "#FFF4D6"), "Green": ("#1F7A5A", "#E3F2EC")}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:ital,wght@0,400;0,500;1,400&display=swap');
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], button, input, textarea, select,
.stMarkdown, .stText, [data-testid="stMetricValue"], [data-testid="stMetricLabel"] {
  font-family: 'IBM Plex Sans', 'Segoe UI', Arial, sans-serif;
}
.block-container { max-width: 1180px; padding-top: 1.6rem; }
h1, h2, h3 { font-weight: 600 !important; letter-spacing: -0.01em; color: #172033; }

/* header */
.pmc-head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 16px 32px;
  padding-bottom: 18px; border-bottom: 1px solid #D5DBE6; margin-bottom: 6px; }
.pmc-title { font-size: 30px; font-weight: 600; line-height: 1.15; color: #172033; }
.pmc-sub { font-size: 15px; color: #4A5468; margin-top: 4px; }
.pmc-facts { display: flex; gap: 28px; flex-wrap: wrap; }
.pmc-fact .k { font-size: 13px; color: #4A5468; }
.pmc-fact .v { font-size: 22px; font-weight: 600; color: #172033; font-variant-numeric: tabular-nums; }
.pmc-fact .v.moved { color: #B42318; }
.pmc-fact .note { font-size: 13px; color: #B42318; }
.pmc-fact .v.margin { color: #1F7A5A; }

/* agents */
.agent { display: inline-block; font-size: 13px; font-weight: 600; padding: 2px 9px; border-radius: 4px; }
.agent.delivery { color: #FFFFFF; background: #2B59C3; }
.agent.scope { color: #FFFFFF; background: #A86A12; }

/* contract text: serif, quoted words highlighted like a marked-up SOW */
.clause { font-family: 'IBM Plex Serif', Georgia, serif; font-size: 17px; line-height: 1.6; color: #24304A;
  background: #FCFDFE; border-left: 3px solid #C3CBD9; padding: 10px 16px; margin: 8px 0; border-radius: 0 6px 6px 0; }
.clause .no { font-family: 'IBM Plex Sans', Arial, sans-serif; font-weight: 600; font-size: 13px; color: #4A5468;
  margin-right: 8px; }
.clause mark { background: #FFE07A; color: inherit; padding: 1px 2px; border-radius: 2px; }
.said { font-family: 'IBM Plex Serif', Georgia, serif; font-style: italic; font-size: 17px; color: #24304A; margin: 6px 0; }
.said .who { font-family: 'IBM Plex Sans', Arial, sans-serif; font-style: normal; font-size: 13px; color: #4A5468; }

/* request cards: the left rule and the verdict word carry the result */
.req { background: #FCFDFE; border: 1px solid #D5DBE6; border-left-width: 6px; border-radius: 8px; padding: 16px 20px 12px; }
.verdict { font-size: 14px; font-weight: 600; padding: 3px 10px; border-radius: 999px; display: inline-block; }
.tally { display: flex; gap: 18px; flex-wrap: wrap; font-size: 15px; color: #172033; }
.req .what { font-size: 19px; font-weight: 600; color: #172033; margin: 8px 0 2px; }
.req .reason { font-size: 15px; color: #4A5468; }
.req .warn { font-size: 14px; color: #B42318; margin-top: 6px; }

/* the hand-off: Scope Guard asked, Delivery Agent answered, with the slip drawn to scale */
.handoff { margin-top: 12px; padding: 14px 16px; border-radius: 8px; background: #F3F5F8; }
.handoff .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 14px; color: #24304A; }
.handoff .nums { display: flex; gap: 28px; flex-wrap: wrap; margin: 10px 0 12px; }
.handoff .nums .k { font-size: 13px; color: #4A5468; }
.handoff .nums .v { font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; color: #172033; }
.handoff .nums .v.late { color: #B42318; }
.track { position: relative; height: 14px; border-radius: 7px; background: #DCE2EC; }
.track .plan { position: absolute; left: 0; top: 0; bottom: 0; background: #2B59C3; border-radius: 7px 0 0 7px; }
.track .slip { position: absolute; top: 0; bottom: 0; border-radius: 0 7px 7px 0;
  background: repeating-linear-gradient(135deg, #A86A12 0 6px, #C98C33 6px 12px); }
.track .dl { position: absolute; top: -6px; bottom: -6px; width: 2px; background: #172033; }
.track-labels { position: relative; height: 20px; font-size: 12px; color: #4A5468; margin-top: 4px; }
.track-labels span { position: absolute; white-space: nowrap; }

/* board */
.col-h { font-size: 15px; font-weight: 600; color: #172033; margin-bottom: 6px; }
.col-h .n { color: #4A5468; font-weight: 400; }
.task { background: #FCFDFE; border: 1px solid #D5DBE6; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; }
.task.crit { border-left: 4px solid #2B59C3; }
.task.blocked { border-left: 4px solid #B42318; background: #FFF8F7; }
.task .id { font-size: 12px; color: #4A5468; font-weight: 600; }
.task .name { font-size: 15px; color: #172033; margin: 2px 0; }
.task .when { font-size: 12px; color: #4A5468; }
.task .why { font-size: 13px; color: #B42318; margin-top: 4px; }

/* risks and status */
.risk { border-radius: 6px; padding: 10px 14px; margin: 6px 0; font-size: 15px; }
.risk b { margin-right: 6px; }
.rag { display: inline-block; font-weight: 600; font-size: 15px; padding: 4px 12px; border-radius: 999px; }
.doc { background: #FCFDFE; border: 1px solid #D5DBE6; border-radius: 10px; padding: 28px 32px; }
.doc .headline { font-size: 24px; font-weight: 600; color: #172033; line-height: 1.3; margin: 12px 0 8px; }
.doc p, .doc li { font-size: 16px; color: #24304A; line-height: 1.55; }
.doc h4 { font-size: 15px; font-weight: 600; color: #172033; margin: 18px 0 4px; }

.muted { color: #4A5468; font-size: 14px; }
.empty { border: 1px dashed #C3CBD9; border-radius: 8px; padding: 18px 20px; color: #4A5468; font-size: 15px; }
[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }
</style>
"""


def h(x) -> str:
    return html.escape(str(x), quote=True)


def raw(markup: str) -> None:
    """Render HTML built in this module. Callers pass dynamic values through h() first."""
    st.markdown(markup, unsafe_allow_html=True)


def inject_css() -> None:
    raw(CSS)


def fmt_day(iso: str | date) -> str:
    d = date.fromisoformat(iso) if isinstance(iso, str) else iso
    return d.strftime("%a %d %b").replace(" 0", " ")


def money(v: float) -> str:
    return f"{v:,.0f}" if v < 1000 else f"{v / 1000:.1f}k"


def header(proj: dict, margin: dict) -> None:
    moved = proj["current_deadline"] != proj["original_deadline"]
    golive = (f'<div class="v moved">{h(fmt_day(proj["current_deadline"]))}</div>'
              f'<div class="note">moved from {h(fmt_day(proj["original_deadline"]))}</div>') if moved \
        else f'<div class="v">{h(fmt_day(proj["current_deadline"]))}</div>'
    value = f"${money(margin['value_min'])}–{money(margin['value_max'])}" if margin["change_requests"] else "$0"
    raw(f"""<div class="pmc-head">
<div><div class="pmc-title">{h(proj['name'])}</div>
<div class="pmc-sub">{h(proj['client'])}, fixed fee, starts {h(fmt_day(proj['start_date']))}</div></div>
<div class="pmc-facts">
<div class="pmc-fact"><div class="k">Go-live</div>{golive}</div>
<div class="pmc-fact"><div class="k">Margin protected</div><div class="v margin">{h(value)}</div></div>
</div></div>""")


def highlight_clause(clause_no: str, text: str, quote: str | None) -> str:
    """The clause in serif with the words the verdict relies on marked. Matching ignores case and spacing."""
    body = h(text)
    words = (quote or "").strip().strip(".\"'“”").split()
    if words:
        pattern = r"\s+".join(re.escape(w) for w in words)
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if m:
            body = f"{h(text[:m.start()])}<mark>{h(text[m.start():m.end()])}</mark>{h(text[m.end():])}"
    return f'<div class="clause"><span class="no">SOW {h(clause_no)}</span>{body}</div>'


def verdict_pill(v: str) -> str:
    word, fg, bg = VERDICT[v]
    return f'<span class="verdict" style="color:{fg};background:{bg}">{h(word)}</span>'


def slip_track(start: str, deadline: str, new_end: str) -> str:
    """Plan from start to deadline in cobalt, the extra work as an ochre slip, the deadline as a rule. To scale."""
    s, d, n = (date.fromisoformat(x) for x in (start, deadline, new_end))
    total = max((max(n, d) - s).days + 1, 1)
    plan_w = ((d - s).days + 1) / total * 100
    slip_w = max(((n - d).days) / total * 100, 0)
    return f"""<div class="track" role="img" aria-label="Go-live moves from {h(fmt_day(d))} to {h(fmt_day(n))}">
<div class="plan" style="width:{plan_w:.1f}%"></div>
<div class="slip" style="left:{plan_w:.1f}%;width:{slip_w:.1f}%"></div>
<div class="dl" style="left:calc({plan_w:.1f}% - 1px)"></div></div>
<div class="track-labels"><span style="left:0">{h(fmt_day(s))}</span>
<span style="left:{plan_w:.1f}%;transform:translateX(-100%);padding-right:6px">agreed {h(fmt_day(d))}</span>
<span style="right:0">new {h(fmt_day(n))}</span></div>"""


def risk_html(level: str, text: str) -> str:
    fg, bg = RISK.get(level, RISK["LOW"])
    word = {"HIGH": "High risk", "MEDIUM": "Medium risk", "LOW": "Low risk"}.get(level, level)
    return f'<div class="risk" style="background:{bg};color:{fg}"><b>{h(word)}</b>{h(text)}</div>'


def rag_pill(rag: str) -> str:
    fg, bg = RAG[rag]
    return f'<span class="rag" style="color:{fg};background:{bg}">Status: {h(rag)}</span>'


def gantt(tasks, sched, deadline: date) -> alt.Chart:
    """The plan as a timeline: critical path in cobalt, slack tasks pale, go-live as a rule."""
    rows = []
    for t in sorted(tasks, key=lambda t: (sched.times[t.id].start_date, t.id)):
        tt = sched.times[t.id]
        rows.append({
            "task": f"{t.id}  {t.name}"[:48], "start": pd.Timestamp(tt.start_date),
            "end": pd.Timestamp(tt.end_date + timedelta(days=1)),
            "kind": "Critical path" if tt.critical else "Has slack",
            "days": f"{t.estimate_days:g} day(s)", "dates": f"{fmt_day(tt.start_date)} to {fmt_day(tt.end_date)}",
            "status": t.status.replace("_", " "),
        })
    df = pd.DataFrame(rows)
    order = list(df["task"])
    bars = alt.Chart(df).mark_bar(cornerRadius=3, height=18).encode(
        x=alt.X("start:T", title=None, axis=alt.Axis(format="%a %d", labelColor="#4A5468", tickCount="day",
                                                       grid=True, gridColor="#E1E6EE")),
        x2="end:T",
        y=alt.Y("task:N", sort=order, title=None, axis=alt.Axis(labelLimit=320, labelColor="#24304A", labelFontSize=12)),
        color=alt.Color("kind:N", scale=alt.Scale(domain=["Critical path", "Has slack"], range=[COBALT, "#A9BBE6"]),
                        legend=alt.Legend(title=None, orient="top", labelColor="#24304A")),
        tooltip=["task", "dates", "days", "kind", "status"],
    )
    deadline_rule = alt.Chart(pd.DataFrame({"x": [pd.Timestamp(deadline + timedelta(days=1))],
                                            "label": [f"Go-live {fmt_day(deadline)}"]})).mark_rule(
        color=INK, strokeWidth=2, strokeDash=[5, 3]).encode(x="x:T")
    label = deadline_rule.mark_text(align="right", dx=-6, dy=-6, color=INK, fontSize=12, fontWeight=600).encode(
        text="label:N", y=alt.value(0))
    return (bars + deadline_rule + label).properties(height=34 * len(df) + 40).configure_view(stroke=None).configure(
        font="IBM Plex Sans")


def run_graph(graph, state: dict, labels: dict[str, str], working: str, done: str) -> dict:
    """Run a LangGraph flow and show each agent step as it finishes. Returns the final state."""
    final = dict(state)
    with st.status(working, expanded=True) as status:
        for chunk in graph.stream(state, stream_mode="updates"):
            for node, update in chunk.items():
                if update:
                    final.update(update)
                st.write(f"✓ {labels.get(node, node)}")  # labels are fixed strings from app.py
        failed = bool(final.get("error"))
        status.update(label="Stopped: see the message below" if failed else done,
                      state="error" if failed else "complete", expanded=False)
    return final
