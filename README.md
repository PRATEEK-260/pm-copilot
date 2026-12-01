# PM Copilot: Delivery Agent + Scope Guard

Two AI agents that help an IT consultancy project manager run a fixed-fee Microsoft project from the first client call to the weekly status update.

- **Scope Guard** protects the contract. It drafts the proposed scope after the discovery call, revises it with the client until they sign, then reads every client meeting and flags requests that fall outside the signed Statement of Work (SOW). For those it prices a change request.
- **Delivery Agent** runs the delivery. It turns the SOW into a plan with a critical path, assigns tasks to the team, applies plain-English updates to the board, and writes the weekly status report.

The two agents talk through one typed hand-off: Scope Guard asks the Delivery Agent what extra work does to go-live, and the Delivery Agent answers with exact dates.

The rule that runs through the whole app: **the model reads and writes; code decides, counts and checks; the PM approves.** No agent output reaches the board, the database or the client without a PM click.

> This is an interview demo built Dec 1–4 2026. The client (Meridian Care Hospitals), the people and all data are made up. No real email is sent.

## The PM's loop

| Step | What the PM does | Agent | What code guarantees |
|---|---|---|---|
| 1. Proposal | Drafts the scope from the discovery call, sends it, records the client's reply, revises, signs | Scope Guard | Every scope line quotes the call or the client's reply; go-live date worked out from working days; diff between versions |
| 2. Plan | Drafts the plan from the SOW and approves it | Delivery Agent | Valid task graph, cited clauses exist and are not exclusions, plan fits the go-live date (else the agent revises, at most twice) |
| 3. Team | Assigns tasks to people and approves | Delivery Agent (code) | Right role, part-time days, no double-booking, real finish date for the team you actually have |
| 4. Meeting | Runs Scope Guard on the meeting transcript, approves change requests | Scope Guard → Delivery Agent | No citation, no verdict; hours and cost from the rate card; schedule impact from the critical path |
| 5. Board | Types an update in plain English and applies it | Delivery Agent | Tool calls validated; preview of the new dates and risks before anything is saved |
| 6. Client update | Writes the weekly report, downloads it, sends the client update | Delivery Agent | Red/Amber/Green status, dates and costs computed by code, never by the model |

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
cd ~/Desktop/pm-copilot
```

```bash
uv sync
```

```bash
cp .env.example .env
```

Put your Gemini API key (free from Google AI Studio) in `.env` as `GEMINI_API_KEY=...`. Then start the app:

```bash
uv run streamlit run app.py
```

It opens at http://localhost:8501. The settings sidebar is collapsed: open it with the arrow at the top left.

### Without an API key

The repository ships with saved agent outputs for the demo path in `data/cache/`. Turn on **Demo safe mode** in the sidebar (or set `PMC_SAFE_MODE=1`) and the app replays them without calling the model. Safe mode only works if you follow the demo path with the sample inputs; see [docs/demo-runbook.md](docs/demo-runbook.md).

### Check the whole demo end to end

```bash
uv run python -m pmcopilot.demo
```

This runs the full loop online (saving every agent output), then runs it again offline in safe mode with no API key and checks that both runs give the same result.

### Run the tests

```bash
uv run pytest -q
```

64 tests, no network, under a second.

## Configuration

All settings come from `.env` (see `.env.example`). Secrets are never in code.

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` | (empty) | Google AI Studio key. Empty = only safe mode works. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Main model. Freeze it before the demo: cached outputs are keyed on it. |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash` | Tried when the main model is overloaded or out of quota. |
| `GEMINI_EXTRA_MODELS` | `gemini-3.7-flash,gemini-2.5-flash,gemini-3.5-flash-lite` | Further fallbacks, comma separated. Free-tier quotas are per model. |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-2` | Embeddings for SOW search. |
| `PMC_SAFE_MODE` | `0` | `1` = replay saved outputs only, never call the API. |
| `PMC_TODAY` | `2026-12-09` | The app's "today", pinned to the sample meeting date so the story and the cache line up. Empty = real date. |
| `TEAMS_WEBHOOK_URL` | (empty) | Optional Teams Workflows webhook for status and risk cards. Must be an https Microsoft webhook host. |
| `PMC_PM_NAME` | `Anita Rao` | Who the proposal and client emails are signed by. |
| `PMC_SUPPLIER` | `Penthara Technologies` | Supplier name written into new SOWs and emails. |
| `PMC_CHANGE_RATE_USD` | `60` | Hourly rate written into SOWs made from a proposal. |
| `PMC_DB_PATH` | `data/pmcopilot.db` | SQLite file. |

## Stack

Python 3.12 (uv) · Streamlit (UI) · LangGraph (agent flows) · Google Gemini via `google-genai` (structured JSON output, function calling, embeddings) · Chroma (vector store for SOW search) · SQLite (project store and audit log) · Altair (Gantt and team charts) · Pydantic (schemas for every model output) · httpx (Teams webhook).

## Project layout

```
app.py                 Streamlit app: the six steps and the audit log
ui.py                  "Marked-up contract" look: CSS, letterhead, stamps, Gantt, cards. Escapes all untrusted text
pmcopilot/
  config.py            Settings from .env
  llm.py               The only module that calls Gemini: JSON output, tool calls, embeddings, cache, fallbacks
  schemas.py           Pydantic models for everything the model returns, and the agent-to-agent contract
  graph.py             LangGraph graphs: setup (plan), update (board), meeting (Scope Guard + hand-off)
  proposal.py          Scope Guard before the project: draft, revise, check, diff, email, sign into a SOW
  sow.py               SOW parser (numbered clauses) and quote matching
  project.py           Load a SOW, rate card and team into the store
  delivery.py          Delivery Agent: plan, checks, revision, updates (tool calls), hand-off answer, CR lifecycle
  schedule.py          Critical path, working-day calendar, change simulation, risk rules
  team.py              Task assignment by role and availability, workload
  scope.py             Scope Guard in meetings: minutes, verdicts, citation checks, estimates, CR emails
  retrieval.py         Chroma SOW search (RAG)
  report.py            Status facts, RAG rule, narrative, markdown report, pre-meeting brief
  comms.py             Client log and the weekly client update email
  teams.py             Teams adaptive cards and the webhook post (host allow-list)
  safe.py              Markdown escaping
  db.py                SQLite schema, audit log
  demo.py              Scripted demo path: warm-up and offline replay check
data/sample/           Made-up discovery call, meeting transcript, SOW, rate card, team, client replies
data/cache/            Saved agent outputs (safe mode replays these). Keep it with the app
reports/               Example generated status report and client email
tests/                 pytest suite
docs/                  Documentation (below)
```

## Documentation

| Doc | Read it for |
|---|---|
| [docs/user-guide.md](docs/user-guide.md) | Using the app as a PM, step by step |
| [docs/architecture.md](docs/architecture.md) | How the pieces fit: graphs, modules, data flow, diagrams |
| [docs/agents.md](docs/agents.md) | Exactly what the model does and what code does, step by step, with the checks |
| [docs/data-model.md](docs/data-model.md) | Database tables, sample data files, the cache |
| [docs/security.md](docs/security.md) | Threats and the controls for each |
| [docs/demo-runbook.md](docs/demo-runbook.md) | Preparing and running the live demo, scripts for different time slots, what to do when something fails |
| [docs/development.md](docs/development.md) | Tests, changing models, adding features, known limits, production roadmap |
| [docs/interview-guide.md](docs/interview-guide.md) | Concepts to know and likely interview questions with answers |
