# Architecture

## The idea in one picture

```mermaid
flowchart LR
    PM([Project manager])
    subgraph App[Streamlit app]
        UI[app.py + ui.py<br/>six steps, PM approvals]
    end
    subgraph Agents
        SG[Scope Guard<br/>proposal.py, scope.py]
        DA[Delivery Agent<br/>delivery.py, team.py, report.py]
    end
    subgraph Code[Plain code: exact and tested]
        SCH[schedule.py<br/>critical path, risks]
        CHK[citation checks<br/>rate card, RAG rule]
    end
    LLM[llm.py<br/>Gemini + cache + fallbacks]
    DB[(SQLite<br/>project store + audit log)]
    VEC[(Chroma<br/>SOW clauses)]
    Teams[[Teams webhook]]

    PM <--> UI
    UI --> SG & DA
    SG -- ScheduleImpactRequest --> DA
    DA -- ScheduleImpactResponse --> SG
    SG & DA --> LLM
    SG & DA --> SCH & CHK
    SG --> VEC
    UI -- only after a PM click --> DB
    UI -- only after a PM click --> Teams
```

Three layers, each with one job:

1. **The model (Gemini)** reads messy text and writes text: it drafts the scope, breaks the SOW into tasks, extracts requests from a meeting, judges them against clauses, maps a sentence to tool calls, and writes emails and the report narrative.
2. **Code** does everything that has one right answer: dates, the critical path, who is free, hours and cost, whether a quote really appears in the source, Red/Amber/Green. It also checks every model output before anyone sees it.
3. **The PM** approves. Nothing is saved, sent or posted until the PM clicks.

`llm.py` is the only module that talks to a model, so swapping Gemini for Azure OpenAI means changing one file.

## The six-step flow

```mermaid
flowchart LR
    A[Discovery call] --> P1[1 Proposal<br/>draft → send → reply → revise → sign]
    P1 -->|signed SOW| P2[2 Plan<br/>SETUP_GRAPH]
    P2 -->|approved plan| P3[3 Team<br/>assign by role + availability]
    P3 --> P4[4 Meeting<br/>MEETING_GRAPH]
    P4 -->|change request| C[(Client)]
    P3 --> P5[5 Board<br/>UPDATE_GRAPH]
    P4 --> P5
    P5 --> P6[6 Client update<br/>report + email]
    P6 --> C
    C -->|reply / CR decision| P1 & P5
```

There is no project until the client approves a proposal and the PM signs it. Signing renders the approved scope as a SOW (`proposal.render_sow`) and loads it through the same parser as an uploaded SOW (`project.load_sow`). From then on every step works from that SOW's numbered clauses. The PM can also skip step 1 with the signed sample SOW or upload their own.

## LangGraph flows

Three compiled `StateGraph`s live in `pmcopilot/graph.py`. Each node is a plain function that takes the state dict and returns the keys it changes. Every node appends to a shared `trace` list, which the app shows in the "Why?" panel. A node that fails sets `error`, and a conditional edge sends the graph to `END` so the error reaches the PM instead of being swallowed. The app runs graphs with `graph.stream(stream_mode="updates")` (`ui.run_graph`) so the PM sees each step tick off live.

The proposal step (step 1) is not a graph: each action is one model call followed by code checks, driven by PM clicks.

### Setup graph: SOW → plan (self-correcting)

```mermaid
flowchart LR
    S((START)) --> D[draft_plan<br/>LLM]
    D -->|ok| C[check_plan<br/>code]
    D -->|error| E((END))
    C -->|no warnings, or 2 revisions done, or error| E
    C -->|warnings| R[revise_plan<br/>LLM, gets the critical path + failed checks]
    R --> C
```

`check_plan` raises on a broken graph (bad or duplicate IDs, unknown dependency, cycle) and returns warnings for softer problems: a task cites a clause that doesn't exist or is an exclusion, the plan doesn't have exactly one UAT and one go-live task, or it ends after the SOW go-live date. Warnings go back to the model with the computed critical path. After `MAX_REVISIONS = 2`, any warnings left are shown to the PM.

### Update graph: plain-English update → board preview

```mermaid
flowchart LR
    S((START)) --> I[interpret_update<br/>LLM tool calls]
    I -->|ok| P[preview_update<br/>code: apply on a copy, recompute, new risks]
    I -->|error| E((END))
    P --> E
```

The model can only call four tools: `update_task`, `add_task`, `assign_task`, `no_change`. Code runs the calls on a copy of the plan, rejects bad ones, recomputes the critical path and lists any new risks. The board changes only when the PM clicks apply (`delivery.save_update`).

### Meeting graph: Scope Guard with the hand-off

```mermaid
flowchart LR
    S((START)) --> X[extract_meeting<br/>LLM minutes + requests<br/>code: quote in transcript?]
    X --> K[check_scope<br/>RAG search + LLM verdicts<br/>code: citation checks]
    K --> M[estimate<br/>code: rate card]
    M --> H[delivery_schedule_impact<br/>hand-off to Delivery Agent<br/>code: simulate_change]
    H --> W[draft_change_requests<br/>LLM email text<br/>code: facts table]
    W --> E((END))
    X & K & H & W -.error.-> E
```

### The agent-to-agent hand-off

Scope Guard and the Delivery Agent don't exchange free text. They exchange two Pydantic models (`schemas.py`):

```python
class ScheduleImpactRequest(BaseModel):   # Scope Guard -> Delivery Agent
    request: str
    estimated_hours: float      # midpoint of the rate-card range
    role_needed: str            # from the rate card
    insert_before_phase: str    # from the rate card, e.g. "uat"

class ScheduleImpactResponse(BaseModel):  # Delivery Agent -> Scope Guard
    days_added: int
    new_end_date: str
    on_critical_path: bool
    affected_tasks: list[str]
    deadline_missed: bool
    working_days_late: int
```

`delivery.ask_schedule_impact` answers by running `schedule.simulate_change` on a copy of the approved plan. No model is involved in the answer and nothing is saved. The trace records both messages, so the PM can see exactly what was asked and answered.

## Module map

| Layer | Module | Responsibility |
|---|---|---|
| UI | `app.py` | The six steps, PM approval buttons, session state, audit log view |
| UI | `ui.py` | CSS and HTML pieces (letterhead, clauses, stamps, Gantt, cards), `run_graph`, friendly error messages. Escapes every untrusted string with `h()` |
| Orchestration | `graph.py` | The three LangGraph flows |
| Agent logic | `proposal.py` | Draft, revise, ground-check, diff, email, sign |
| Agent logic | `delivery.py` | Plan prompts and checks, approve, updates via tool calls, hand-off answer, change request decision |
| Agent logic | `scope.py` | Meeting extraction, verdicts, `check_verdict`, estimates, CR emails, saving |
| Agent logic | `report.py` | Status facts, RAG rule, narrative (model or template), markdown report, pre-meeting brief |
| Agent logic | `team.py` | Assignment and workload |
| Agent logic | `comms.py` | Client log, weekly update email |
| Deterministic core | `schedule.py` | Working-day calendar, CPM, `insert_task`, `simulate_change`, `get_risks` |
| Deterministic core | `sow.py` | SOW parser, quote normalising and matching |
| Integration | `llm.py` | Gemini calls, retries, cache, safe mode, model fallback |
| Integration | `retrieval.py` | Chroma index and search |
| Integration | `teams.py` | Adaptive cards, webhook post with host allow-list |
| Storage | `db.py`, `project.py` | Schema, audit, loading SOW / rate card / team |

## How a model call works (`llm.py`)

```mermaid
flowchart TD
    A[generate_json / generate_tool_calls] --> B{cached output for this<br/>model + prompt + schema?}
    B -->|yes| R[return it, trace source=cache]
    B -->|no| S{safe mode?}
    S -->|yes| X[raise LLMUnavailable]
    S -->|no| M[try models in order:<br/>main → fallback → extras<br/>healthy models first]
    M --> T{error?}
    T -->|429/500/503/504/timeout| W[back off 2s, 5s, then next model]
    T -->|daily quota used| Q[skip model for 1 hour, next model]
    T -->|other| F[raise]
    T -->|ok| V{valid against<br/>the Pydantic schema?}
    V -->|no| RT[retry with the validation error<br/>max 2 retries]
    V -->|yes| C[save to data/cache, trace, return]
```

- **Structured output**: every call passes the Pydantic model's full JSON Schema (`response_json_schema`) and validates the answer. Tool calls use function calling with mode `ANY`, so the model must call a tool.
- **Temperature 0** and a cache keyed on a hash of the model name, system prompt, prompt and schema. Same inputs give the same output, which is what makes safe-mode replay possible.
- **Thinking**: Gemini 3 models take a thinking level, 2.x models a token budget (`_thinking`). Tool calls and the report use `LOW`.
- **Embeddings** are cached per text, one file each, under `data/cache/embeddings/`.

## SOW search (RAG)

`retrieval.index_sow` embeds each clause as `[2.3] In scope: ...` with `RETRIEVAL_DOCUMENT` and upserts it into a Chroma collection per project (cosine distance). Clause numbers are the IDs, and clauses no longer in the SOW are deleted. For each client request, `candidates` returns the top 5 clauses for its `scope_query` **plus every exclusion clause**: missing an exclusion costs money, so the model always sees all of them. If the best similarity is below `MIN_MATCH_SCORE = 0.5`, code turns the verdict into "unclear".

## State and storage

- **SQLite** (`data/pmcopilot.db`) holds the project, clauses, plan, team, meetings, requests, change requests, scope versions, client log and the append-only audit log. See [data-model.md](data-model.md).
- **Chroma** (`data/chroma/`) holds clause embeddings.
- **Streamlit session state** holds results the PM hasn't approved yet (a drafted plan, meeting results, an update preview). They become rows only on approval. A "generation" check (the first audit row's timestamp) clears these if another browser session restarts the demo.
- **`data/cache/`** holds saved model outputs.

## Why these choices

| Choice | Reason |
|---|---|
| LangGraph | Conditional edges give the plan its self-correction loop and stop a flow on error; streaming shows each step live; nodes are plain functions that test on their own |
| Gemini free tier | No cost for a demo; structured output and function calling. `llm.py` isolates it, so Azure OpenAI is a one-file change for a Microsoft client |
| Code for dates and money | Models are unreliable at arithmetic and calendars. A wrong go-live date or price in a client email is the costliest kind of mistake |
| Citations checked by code | A verdict the PM can't trace to the contract is worthless. "No citation, no verdict" turns a model mistake into "unclear", not a wrong answer |
| SQLite + Chroma, local | Nothing to deploy for a demo; the store maps one-to-one onto Dataverse / SharePoint lists later |
| Streamlit | One Python codebase, fast to build; the custom CSS gives it the marked-up-contract look |
