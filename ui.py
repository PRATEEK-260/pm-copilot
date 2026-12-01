"""Presentation for app.py: a marked-up contract on a desk. Paper sheet, red proofreader's pen, blue ink for the
Delivery Agent, rubber stamps for scope verdicts, handwritten margin notes for what changes.

Every dynamic value that goes into HTML passes through h() (html.escape). Text from the LLM, the transcript or the
SOW is untrusted, so nothing here interpolates it raw.
"""

import html
import re
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

INK, PAPER, BLUE, RED, GREEN, GRAPHITE, MARKER = "#1D2433", "#FBFBF8", "#1F4FBF", "#C8102E", "#1E6B52", "#5B6270", "#FFE45C"
STAMP = {  # the word is always on the stamp; colour never carries the verdict alone
    "in_scope": ("In scope", GREEN),
    "out_of_scope": ("Out of scope", RED),
    "unclear": ("Your call", GRAPHITE),
}
RISK = {"HIGH": ("High risk", RED), "MEDIUM": ("Medium risk", "#8A5A00"), "LOW": ("Low risk", GRAPHITE)}
RAG = {"Red": RED, "Amber": "#8A5A00", "Green": GREEN}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400..700;1,6..72,400&family=Public+Sans:wght@400;600;800&family=Kalam:wght@400;700&display=swap');

:root { --ink:#1D2433; --ink-2:#465066; --paper:#FBFBF8; --rule:#EEF1F6; --desk:#D5DCE5; --blue:#1F4FBF;
        --red:#C8102E; --green:#1E6B52; --graphite:#5B6270; --marker:#FFE45C; --margin:#E9A9B0; }

/* the desk and the sheet of paper */
[data-testid="stAppViewContainer"] { background: radial-gradient(1200px 600px at 50% -10%, #E4E9EF 0%, var(--desk) 60%, #C9D1DC 100%); }
[data-testid="stHeader"] { background: transparent; }
/* hide Deploy and the menu, but keep the toolbar: it holds the button that opens the settings sidebar */
[data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stMainMenu"],
[data-testid="stDecoration"] { display: none !important; }
[data-testid="stToolbar"] { background: transparent; }
.block-container {
  max-width: 1160px; margin: 28px auto 64px; padding: 44px 56px 56px 104px !important;
  background:
    linear-gradient(90deg, transparent 72px, var(--margin) 72px, var(--margin) 74px, transparent 74px),
    repeating-linear-gradient(180deg, var(--paper) 0 35px, var(--rule) 35px 36px);
  box-shadow: 0 1px 0 #fff inset, 0 18px 40px -18px rgba(29,36,51,.45), 0 2px 6px rgba(29,36,51,.12);
  border-radius: 2px;
}
@media (max-width: 700px) {
  .block-container { margin: 8px 0 32px; padding: 28px 18px 36px 34px !important;
    background: linear-gradient(90deg, transparent 18px, var(--margin) 18px, var(--margin) 19px, transparent 19px),
                repeating-linear-gradient(180deg, var(--paper) 0 35px, var(--rule) 35px 36px); }
}
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], button, input, textarea, select,
.stMarkdown, [data-testid="stMetricValue"], [data-testid="stMetricLabel"] { font-family: 'Public Sans', 'Segoe UI', sans-serif; color: var(--ink); }
h1, h2, h3, h4, .serif { font-family: 'Newsreader', Georgia, serif !important; font-weight: 600 !important; color: var(--ink); letter-spacing: -0.01em; }
[data-testid="stSidebar"] { background: #EEF1F5; }

/* buttons: blue ink for the action you take, outlined for everything else */
[data-testid="stBaseButton-primary"] { background: var(--blue) !important; border: 0 !important; border-radius: 3px !important;
  font-weight: 600 !important; padding: 10px 20px !important; box-shadow: 0 2px 0 #163a8f; }
[data-testid="stBaseButton-primary"]:hover { background: #1A43A3 !important; }
[data-testid="stBaseButton-secondary"] { border-radius: 3px !important; border: 1.5px solid var(--ink) !important; background: transparent !important;
  font-weight: 600 !important; color: var(--ink) !important; }
button:focus-visible { outline: 3px solid var(--marker) !important; outline-offset: 2px; }

/* steps as folder tabs along the top of the sheet */
[data-testid="stButtonGroup"] [role="radiogroup"] { gap: 6px; border-bottom: 2px solid var(--ink); }
[data-testid="stButtonGroup"] button { border: 1.5px solid #B8C1CF !important; border-bottom: 0 !important; border-radius: 6px 6px 0 0 !important;
  background: #E9EDF3 !important; padding: 8px 18px !important; font-family: 'Newsreader', Georgia, serif !important; font-size: 17px !important;
  margin-bottom: -2px; color: var(--ink-2) !important; }
[data-testid="stButtonGroup"] button[data-selected="true"] { background: var(--paper) !important; border-color: var(--ink) !important;
  border-width: 2px !important; color: var(--ink) !important; font-weight: 600 !important; box-shadow: 0 2px 0 var(--paper); }

/* expanders read as quiet document sections, not grey boxes */
[data-testid="stExpander"] details { border: 0 !important; border-top: 1px dashed #B8C1CF !important; border-radius: 0 !important; background: transparent !important; }
[data-testid="stExpander"] summary { padding-left: 0 !important; font-weight: 600; }

/* letterhead */
.letterhead { display: grid; grid-template-columns: 1fr auto; gap: 12px 40px; align-items: end; margin-bottom: 18px; }
.letterhead .brand { font-size: 14px; color: var(--ink-2); font-weight: 600; }
.letterhead .brand b { color: var(--blue); }
.letterhead h1 { font-size: 46px !important; line-height: 1.05; margin: 4px 0 6px !important; padding: 0 !important; }
.letterhead .client { font-size: 16px; color: var(--ink-2); }
.dates { display: flex; gap: 36px; text-align: right; }
.dates .k { font-size: 13px; color: var(--ink-2); }
.dates .v { font-family: 'Newsreader', Georgia, serif; font-size: 30px; font-weight: 600; line-height: 1.1; }
.dates .v s { text-decoration-color: var(--red); text-decoration-thickness: 3px; color: var(--ink-2); font-weight: 400; }
.dates .hand { font-family: 'Kalam', cursive; color: var(--red); font-size: 26px; display: block; transform: rotate(-3deg); }
.dates .margin-v { color: var(--green); }
@media (max-width: 700px) { .letterhead { grid-template-columns: 1fr; } .dates { text-align: left; } .letterhead h1 { font-size: 34px !important; } }

/* agents named in ink */
.who-blue, .who-amber { font-weight: 800; font-size: 14px; }
.who-blue { color: var(--blue); } .who-amber { color: #9A5B00; }
.lede { font-family: 'Newsreader', Georgia, serif; font-size: 21px; line-height: 1.5; color: var(--ink); max-width: 60ch; margin: 6px 0 14px; }

/* contract text */
.sow-doc { max-height: 460px; overflow-y: auto; padding-right: 12px; }
.sow-doc h5 { font-family: 'Public Sans', sans-serif; font-size: 13px; font-weight: 800; color: var(--ink-2); margin: 16px 0 4px; }
.clause { font-family: 'Newsreader', Georgia, serif; font-size: 18px; line-height: 1.55; color: var(--ink); margin: 4px 0; }
.clause .no { font-family: 'Public Sans', sans-serif; font-weight: 800; font-size: 13px; color: var(--ink-2); margin-right: 8px; }
.clause.excl { color: #6B3A41; }
.clause mark { background: linear-gradient(180deg, transparent 18%, var(--marker) 18%, var(--marker) 88%, transparent 88%); color: inherit; padding: 0 2px; }

/* a client request, annotated: the excerpt on the sheet, the stamp and the pen note in the margin */
.req { display: grid; grid-template-columns: minmax(0, 1fr) 270px; gap: 8px 36px; padding: 22px 0 18px; border-top: 2px solid var(--ink); position: relative; }
.req .said { font-family: 'Newsreader', Georgia, serif; font-style: italic; font-size: 22px; line-height: 1.4; color: var(--ink); }
.req .said .who { font-family: 'Public Sans', sans-serif; font-style: normal; font-size: 13px; color: var(--ink-2); display: block; margin-top: 4px; }
.req .ask { font-size: 15px; color: var(--ink-2); margin: 8px 0 10px; }
.req .side { position: relative; }
.stamp { display: inline-block; font-family: 'Public Sans', sans-serif; font-weight: 800; font-size: 20px; text-transform: uppercase;
  letter-spacing: 2px; padding: 6px 14px; border: 3px double currentColor; border-radius: 4px; transform: rotate(-6deg);
  opacity: .9; mix-blend-mode: multiply; animation: thunk .45s cubic-bezier(.2,1.6,.4,1) both; }
@keyframes thunk { from { transform: rotate(-14deg) scale(1.6); opacity: 0; } to { transform: rotate(-6deg) scale(1); opacity: .9; } }
@media (prefers-reduced-motion: reduce) { .stamp { animation: none; } }
.pen { font-family: 'Kalam', cursive; color: var(--red); font-size: 20px; line-height: 1.3; margin-top: 12px; }
.pen.graphite { color: var(--graphite); }
.pen.green { color: var(--green); }
.pen b { font-weight: 700; }
.reason { font-size: 15px; color: var(--ink-2); margin-top: 8px; }
@media (max-width: 800px) { .req { grid-template-columns: 1fr; } }

/* the slip, measured on a ruler of working days */
.ruler { margin-top: 14px; }
.ruler .days { display: flex; gap: 3px; }
.ruler .d { flex: 1; height: 16px; background: #E4E8EE; border-radius: 1px; }
.ruler .d.plan { background: var(--blue); }
.ruler .d.slip { background: repeating-linear-gradient(135deg, var(--red) 0 4px, #F2B7BF 4px 8px); }
.ruler .d.deadline { box-shadow: 4px 0 0 -1px var(--ink); }
.ruler .lab { position: relative; display: flex; justify-content: space-between; font-size: 12px; color: var(--ink-2); margin-top: 5px; }
.ruler .lab .late { color: var(--red); font-weight: 600; }
.handoff-line { font-size: 14px; color: var(--ink); margin-top: 14px; }

/* tally of verdicts */
.tally { display: flex; gap: 28px; flex-wrap: wrap; align-items: center; margin: 10px 0 18px; }
.tally .stamp { font-size: 14px; padding: 3px 9px; animation: none; }
.tally .n { font-family: 'Newsreader', Georgia, serif; font-size: 26px; font-weight: 600; margin-left: 6px; }

/* index cards on the board */
.col-h { font-family: 'Newsreader', Georgia, serif; font-size: 20px; font-weight: 600; border-bottom: 2px solid var(--ink); margin-bottom: 10px; padding-bottom: 2px; }
.col-h .n { font-family: 'Public Sans', sans-serif; font-size: 14px; color: var(--ink-2); font-weight: 400; margin-left: 4px; }
.card { background: #FFFFFE; border: 1px solid #D4DAE3; box-shadow: 0 1px 2px rgba(29,36,51,.12); padding: 10px 12px 10px 14px; margin-bottom: 10px;
  background-image: linear-gradient(180deg, transparent 30px, #F3C6CB 30px, #F3C6CB 31px, transparent 31px); position: relative; }
.card .id { font-weight: 800; font-size: 13px; color: var(--ink-2); }
.card .name { font-family: 'Newsreader', Georgia, serif; font-size: 17px; line-height: 1.3; margin: 6px 0 4px; }
.card .when { font-size: 12px; color: var(--ink-2); }
.card.crit { border-left: 4px solid var(--blue); }
.card.done { opacity: .72; }
.card.done .name { text-decoration: line-through; text-decoration-color: var(--green); text-decoration-thickness: 2px; }
.card .stamp { font-size: 12px; padding: 2px 6px; animation: none; margin: 8px 0 2px; transform: rotate(-4deg); }
.card .pen { font-size: 16px; margin-top: 6px; }

/* risks as pen notes against a red rule */
.risk { border-left: 4px solid currentColor; padding: 6px 0 6px 14px; margin: 8px 0; font-size: 15px; color: var(--ink); }
.risk b { font-weight: 800; margin-right: 6px; }

/* the status report as a memo */
.memo { background: #FFFFFE; border: 1px solid #D4DAE3; box-shadow: 0 10px 24px -14px rgba(29,36,51,.5); padding: 32px 40px; position: relative; }
.memo .head { display: grid; grid-template-columns: 90px 1fr; row-gap: 4px; font-size: 15px; border-bottom: 2px solid var(--ink); padding-bottom: 12px; margin-bottom: 16px; }
.memo .head span { color: var(--ink-2); font-weight: 600; }
.memo .rag { position: absolute; right: 36px; top: 26px; font-size: 22px; }
.memo .headline { font-family: 'Newsreader', Georgia, serif; font-size: 26px; font-weight: 600; line-height: 1.3; margin: 4px 0 10px; max-width: 30ch; }
.memo p, .memo li { font-family: 'Newsreader', Georgia, serif; font-size: 18px; line-height: 1.55; max-width: 66ch; }
.memo h4 { font-family: 'Public Sans', sans-serif !important; font-size: 14px !important; font-weight: 800 !important; margin: 18px 0 4px !important; color: var(--ink-2) !important; }
@media (max-width: 700px) { .memo { padding: 22px 18px; } .memo .rag { position: static; display: inline-block; margin-bottom: 10px; } }

.agenda li { font-family: 'Newsreader', Georgia, serif; font-size: 17px; line-height: 1.45; }
.transcript { max-height: 300px; overflow-y: auto; font-size: 15px; line-height: 1.55; padding-right: 10px; }
.transcript p { margin: 0 0 6px; }
.transcript .sp { font-weight: 800; }
.muted { color: var(--ink-2); font-size: 14px; }
.empty { font-family: 'Kalam', cursive; color: var(--graphite); font-size: 21px; padding: 8px 0; }
.big-num { font-family: 'Newsreader', Georgia, serif; font-size: 44px; font-weight: 600; line-height: 1; }
.big-num.green { color: var(--green); }
.num-label { font-size: 13px; color: var(--ink-2); margin-top: 4px; }
</style>
"""


def h(x) -> str:
    return html.escape(str(x), quote=True)


def raw(markup: str) -> None:
    """Render HTML built in this module or app.py. Callers pass dynamic values through h() first."""
    st.markdown(markup, unsafe_allow_html=True)


def inject_css() -> None:
    raw(CSS)


def fmt_day(iso: str | date) -> str:
    d = date.fromisoformat(iso) if isinstance(iso, str) else iso
    return d.strftime("%a %d %b").replace(" 0", " ")


def money(v: float) -> str:
    return f"{v:,.0f}" if v < 1000 else f"{v / 1000:.1f}k"


def letterhead(proj: dict, margin: dict) -> None:
    moved = proj["current_deadline"] != proj["original_deadline"]
    golive = (f'<s>{h(fmt_day(proj["original_deadline"]))}</s><span class="hand">{h(fmt_day(proj["current_deadline"]))}</span>'
              if moved else h(fmt_day(proj["current_deadline"])))
    value = f"${money(margin['value_min'])}–{money(margin['value_max'])}" if margin["change_requests"] else "$0"
    raw(f"""<div class="letterhead">
<div><div class="brand"><b>PM Copilot</b>, Delivery Agent and Scope Guard</div>
<h1>{h(proj['name'])}</h1>
<div class="client">{h(proj['client'])}. Fixed fee, starts {h(fmt_day(proj['start_date']))}.</div></div>
<div class="dates">
<div><div class="k">Go-live</div><div class="v">{golive}</div></div>
<div><div class="k">Margin protected</div><div class="v margin-v">{h(value)}</div></div>
</div></div>""")


def clause_html(clause_no: str, text: str, quote: str | None = None, kind: str = "") -> str:
    """A clause in contract type, with the words a verdict relies on marked. Matching ignores case and spacing."""
    body = h(text)
    words = (quote or "").strip().strip(".\"'“”").split()
    if words:
        m = re.search(r"\s+".join(re.escape(w) for w in words), text, flags=re.IGNORECASE)
        if m:
            body = f"{h(text[:m.start()])}<mark>{h(text[m.start():m.end()])}</mark>{h(text[m.end():])}"
    cls = "clause excl" if kind == "exclusion" else "clause"
    return f'<div class="{cls}"><span class="no">{h(clause_no)}</span>{body}</div>'


def sow_document(clauses: list[dict]) -> str:
    """The whole SOW as a readable document, grouped by its sections."""
    parts, section = ['<div class="sow-doc">'], None
    for c in clauses:
        if c.get("section") != section:
            section = c.get("section")
            parts.append(f"<h5>{h(section or '')}</h5>")
        parts.append(clause_html(c["clause_no"], c["text"], kind=c["type"]))
    parts.append("</div>")
    return "".join(parts)


def stamp_text(word: str, color: str, delay_ms: int = 0) -> str:
    return f'<span class="stamp" style="color:{color};animation-delay:{delay_ms}ms">{h(word)}</span>'


def stamp(verdict: str, delay_ms: int = 0) -> str:
    word, color = STAMP[verdict]
    return stamp_text(word, color, delay_ms)


def slip_ruler(start: str, deadline: str, new_end: str) -> str:
    """Working days from start to the new go-live: agreed plan in blue ink, the slip hatched in red, deadline marked."""
    s, d, n = (date.fromisoformat(x) for x in (start, deadline, new_end))
    days, cur = [], s
    while cur <= max(d, n):
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    cells = []
    for day in days:
        cls = "plan" if day <= d else "slip"
        if day == d:
            cls += " deadline"
        cells.append(f'<div class="d {cls}" title="{h(fmt_day(day))}"></div>')
    late = len([x for x in days if x > d])
    at = (len(days) - late) / max(len(days), 1) * 100  # where the agreed go-live falls on the ruler
    return (f'<div class="ruler" role="img" aria-label="{late} working days past the agreed go-live">'
            f'<div class="days">{"".join(cells)}</div>'
            f'<div class="lab"><span>{h(fmt_day(s))}</span>'
            f'<span style="position:absolute;left:{at:.1f}%;transform:translateX(-100%);padding-right:4px">'
            f'agreed {h(fmt_day(d))}</span><span class="late">new {h(fmt_day(n))}</span></div></div>')


def risk_html(level: str, text: str) -> str:
    word, color = RISK.get(level, RISK["LOW"])
    return f'<div class="risk" style="color:{color}"><b>{h(word)}</b><span style="color:var(--ink)">{h(text)}</span></div>'


def transcript_html(text: str) -> str:
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        who, sep, said = line.partition(":")
        rows.append(f'<p><span class="sp">{h(who)}:</span>{h(said)}</p>' if sep and len(who) < 30 else f"<p>{h(line)}</p>")
    return f'<div class="transcript">{"".join(rows)}</div>'


def gantt(tasks, sched, deadline: date) -> alt.Chart:
    """The plan as a timeline in ink: critical path solid blue, slack tasks outlined, weekends shaded, go-live in red."""
    rows = []
    for t in sorted(tasks, key=lambda t: (sched.times[t.id].start_date, t.id)):
        tt = sched.times[t.id]
        rows.append({
            "task": f"{t.id}  {t.name}"[:52], "start": pd.Timestamp(tt.start_date),
            "end": pd.Timestamp(tt.end_date + timedelta(days=1)),
            "kind": "Critical path" if tt.critical else "Has slack",
            "days": f"{t.estimate_days:g} day(s)", "dates": f"{fmt_day(tt.start_date)} to {fmt_day(tt.end_date)}",
        })
    df = pd.DataFrame(rows)
    first, last = df["start"].min(), max(df["end"].max(), pd.Timestamp(deadline + timedelta(days=1)))
    weekends = pd.DataFrame([{"a": d, "b": d + pd.Timedelta(days=1)} for d in pd.date_range(first, last) if d.weekday() >= 5])
    order = list(df["task"])
    x = alt.X("start:T", title=None, scale=alt.Scale(domain=[first, last]),
              axis=alt.Axis(format="%a %d", labelColor=GRAPHITE, tickCount="day", grid=False, domainColor=INK, labelFontSize=12))
    shade = alt.Chart(weekends).mark_rect(color="#E9EDF3").encode(x=alt.X("a:T", scale=alt.Scale(domain=[first, last])), x2="b:T")
    bars = alt.Chart(df).mark_bar(height=16, cornerRadius=1, strokeWidth=1.5).encode(
        x=x, x2="end:T",
        y=alt.Y("task:N", sort=order, title=None,
                axis=alt.Axis(labelLimit=360, labelColor=INK, labelFontSize=14, labelFont="Newsreader", domain=False, ticks=False)),
        color=alt.Color("kind:N", scale=alt.Scale(domain=["Critical path", "Has slack"], range=[BLUE, PAPER]),
                        legend=alt.Legend(title=None, orient="top", labelColor=INK, labelFontSize=13, symbolStrokeColor=BLUE)),
        stroke=alt.value(BLUE),
        tooltip=["task", "dates", "days", "kind"],
    )
    rule = alt.Chart(pd.DataFrame({"x": [pd.Timestamp(deadline + timedelta(days=1))], "label": [f"go-live {fmt_day(deadline)}"]}))
    line = rule.mark_rule(color=RED, strokeWidth=2.5).encode(x=alt.X("x:T", scale=alt.Scale(domain=[first, last])))
    text = rule.mark_text(align="right", dx=-6, dy=4, color=RED, fontSize=17, font="Kalam", baseline="top").encode(
        x=alt.X("x:T", scale=alt.Scale(domain=[first, last])), y=alt.value(0), text="label:N")
    return (shade + bars + line + text).properties(height=30 * len(df) + 44, background="transparent").configure_view(
        stroke=None).configure(font="Public Sans")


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


def friendly_error(msg: str) -> str:
    """Turn an API error into what happened and what to do next."""
    text = str(msg)
    if "RESOURCE_EXHAUSTED" in text or "exceeded your current quota" in text:
        return ("Gemini’s free daily quota is used up for every model this app can use. Turn on demo safe mode in the "
                "sidebar to replay the saved demo, or try again after the quota resets (around midnight Pacific time).")
    if "UNAVAILABLE" in text or "high demand" in text or "DEADLINE_EXCEEDED" in text:
        return "Gemini is overloaded right now. Try again in a minute, or turn on demo safe mode in the sidebar."
    if "no cached output" in text or "not cached" in text:
        return ("Safe mode is on, but this step has no saved answer: it only replays the rehearsed demo path. "
                "Turn safe mode off to call the model.")
    if "GEMINI_API_KEY" in text:
        return "No Gemini API key is set. Add GEMINI_API_KEY to .env, or turn on demo safe mode."
    return f"The agent stopped: {text[:300]}"


def letterhead_draft(p=None) -> None:
    """Before a SOW is signed: the engagement as proposed, or a blank page."""
    title = p.title if p else "New client engagement"
    client = f"{p.client}. Proposed, not signed yet." if p else "Start from the discovery call with the client."
    raw(f"""<div class="letterhead">
<div><div class="brand"><b>PM Copilot</b>, Delivery Agent and Scope Guard</div>
<h1>{h(title)}</h1><div class="client">{h(client)}</div></div>
<div class="dates"><div><div class="k">Go-live</div><div class="v" style="color:var(--ink-2)">not agreed</div></div></div></div>""")


def proposal_doc(p, version: int, status: str, changes: dict | None, ungrounded: list[str], go_live: date) -> str:
    """The proposed scope as a marked-up draft: new lines underlined in green, removed lines struck in red."""
    added = {t for s in (changes or {}).values() if isinstance(s, dict) for t in s["added"]}
    status_word = {"draft": ("Draft", GRAPHITE), "sent": ("Sent to client", BLUE),
                   "revision_requested": ("Changes asked", "#8A5A00"), "approved": ("Approved", GREEN)}[status]
    parts = [f'<div class="memo"><div class="rag">{stamp_text(status_word[0], status_word[1])}</div>',
             f'<div class="head"><span>Version</span><div>{h(version)}</div><span>For</span><div>{h(p.client_contact)}, '
             f'{h(p.client)}</div><span>Timeline</span><div>starts {h(fmt_day(p.start_date))}, go-live '
             f'{h(fmt_day(go_live))} ({h(p.working_days)} working days)</div></div>',
             f'<div class="headline">{h(p.title)}</div><p>{h(p.summary)}</p>']
    titles = {"in_scope": "We will deliver", "exclusions": "Not in this phase", "assumptions": "We are assuming"}
    for section, title in titles.items():
        items = getattr(p, section)
        removed = (changes or {}).get(section, {}).get("removed", []) if changes else []
        if not items and not removed:
            continue
        parts.append(f"<h4>{h(title)}</h4><ol>")
        for it in items:
            note = ""
            if it.text in added:
                note += ' <span class="pen green" style="font-size:16px">new</span>'
            if it.text in ungrounded:
                note += ' <span class="pen graphite" style="font-size:16px">not said in the call: check</span>'
            style = ' style="text-decoration:underline;text-decoration-color:var(--green);text-decoration-thickness:2px"' \
                if it.text in added else ""
            parts.append(f'<li><span{style}>{h(it.text)}</span>{note}'
                         f'<div class="muted" style="font-family:\'Public Sans\';font-size:13px">“{h(it.source_quote)}”</div></li>')
        parts.append("</ol>")
        for t in removed:
            parts.append(f'<p style="text-decoration:line-through;text-decoration-color:var(--red);color:var(--ink-2)">'
                         f'{h(t)} <span class="pen" style="font-size:16px;text-decoration:none">removed</span></p>')
    if p.open_questions:
        parts.append("<h4>To agree together</h4><ul>" + "".join(f"<li>{h(q)}</li>" for q in p.open_questions) + "</ul>")
    parts.append("</div>")
    return "".join(parts)


def comms_log(rows: list[dict]) -> str:
    """Every message to and from the client, newest first."""
    if not rows:
        return '<p class="empty">Nothing sent to the client yet.</p>'
    out = []
    for r in reversed(rows):
        arrow, color = ("To client", BLUE) if r["direction"] == "to_client" else ("From client", GREEN)
        out.append(f'<div class="risk" style="color:{color}"><b>{h(arrow)}</b>'
                   f'<span style="color:var(--ink)">{h(r["subject"])}</span>'
                   f'<span class="muted"> · {h(r["created_at"].replace("T", " ")[:16])}</span></div>')
    return "".join(out)


def team_chart(result: dict, tasks, start: date, deadline: date) -> alt.Chart:
    """Who is doing what, when: one row per person, one bar per task, go-live in red pen."""
    names = {t.id: t.name for t in tasks}
    rows = [{"person": a["owner"], "task": tid, "label": f"{tid} {names[tid]}"[:40],
             "start": pd.Timestamp(a["start"]), "end": pd.Timestamp(a["end"] + timedelta(days=1)),
             "dates": f"{fmt_day(a['start'])} to {fmt_day(a['end'])}"} for tid, a in result["tasks"].items()]
    df = pd.DataFrame(rows)
    last = max(df["end"].max(), pd.Timestamp(deadline + timedelta(days=1)))
    first = pd.Timestamp(start)
    dom = alt.Scale(domain=[first, last])
    weekends = pd.DataFrame([{"a": d, "b": d + pd.Timedelta(days=1)} for d in pd.date_range(first, last) if d.weekday() >= 5])
    shade = alt.Chart(weekends).mark_rect(color="#E9EDF3").encode(x=alt.X("a:T", scale=dom), x2="b:T")
    base = alt.Chart(df).encode(
        x=alt.X("start:T", scale=dom, title=None,
                axis=alt.Axis(format="%a %d", tickCount="day", grid=False, labelColor=GRAPHITE, domainColor=INK)),
        x2="end:T",
        y=alt.Y("person:N", title=None, axis=alt.Axis(labelFont="Newsreader", labelFontSize=15, labelColor=INK,
                                                       domain=False, ticks=False, labelLimit=200)))
    bars = base.mark_bar(height=22, color=BLUE, opacity=0.9, stroke=PAPER, strokeWidth=2).encode(
        tooltip=["person", "label", "dates"])
    text = base.mark_text(align="left", dx=4, color=PAPER, fontSize=11, fontWeight=600).encode(text="task:N")
    rule = alt.Chart(pd.DataFrame({"x": [pd.Timestamp(deadline + timedelta(days=1))], "label": [f"go-live {fmt_day(deadline)}"]}))
    line = rule.mark_rule(color=RED, strokeWidth=2.5).encode(x=alt.X("x:T", scale=dom))
    lab = rule.mark_text(align="right", dx=-6, dy=4, color=RED, fontSize=16, font="Kalam", baseline="top").encode(
        x=alt.X("x:T", scale=dom), y=alt.value(0), text="label:N")
    return (shade + bars + text + line + lab).properties(height=48 * df["person"].nunique() + 40,
                                                        background="transparent").configure_view(stroke=None)
