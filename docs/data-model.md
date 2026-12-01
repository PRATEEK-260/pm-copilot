# Data model

## Storage at a glance

| Store | Location | What | Git |
|---|---|---|---|
| SQLite | `data/pmcopilot.db` (`PMC_DB_PATH`) | Projects, plan, team, meetings, change requests, client log, audit log | Ignored |
| Chroma | `data/chroma/` | SOW clause embeddings, one collection per project | Ignored |
| Model cache | `data/cache/*.json` | Saved model outputs, keyed by a hash of the inputs | **Committed**: safe mode needs it |
| Embedding cache | `data/cache/embeddings/*.json` | One vector per text | **Committed** |
| Sample data | `data/sample/` | Made-up inputs for the demo | Committed |

"Start the demo again" in the sidebar deletes the SQLite file and session state. The cache is kept.

## Tables (`pmcopilot/db.py`)

```mermaid
erDiagram
    projects ||--o{ sow_clauses : has
    projects ||--o{ tasks : has
    tasks ||--o{ dependencies : "depends on"
    projects ||--o{ meetings : has
    meetings ||--o{ action_items : has
    meetings ||--o{ requests : has
    projects ||--o{ change_requests : has
    requests ||--o| change_requests : "priced in"
    projects ||--o{ proposals : "plan updates"
    rate_card ||--o{ requests : "work_type"
    team ||--o{ tasks : "owner"
```

| Table | Key columns | Written by | Notes |
|---|---|---|---|
| `projects` | `name`, `client`, `start_date`, `original_deadline`, `current_deadline`, `hourly_rate` | `project.create_project_from_sow` | `current_deadline` moves when the client approves a change request; `original_deadline` never does |
| `sow_clauses` | `clause_no` (e.g. `2.3`), `text`, `type` (`in_scope` / `exclusion` / `assumption` / `other`), `section` | SOW parser | The unit everything cites |
| `rate_card` | `work_type`, `description`, `min_hours`, `max_hours`, `role`, `hourly_rate`, `insert_before` | `project.load_rate_card` | `insert_before` = the phase extra work goes in front of |
| `tasks` | `(project_id, id)`, `name`, `role`, `owner`, `phase`, `estimate_days`, `sow_clause`, `status` (`todo` / `in_progress` / `blocked` / `done`), `blocked_reason` | `approve_plan`, `team.save`, `save_update`, `client_decision` | Only after PM approval |
| `dependencies` | `task_id`, `depends_on_id` | same | Edges of the task graph |
| `team` | `name`, `role`, `days_per_week` (1–5) | `project.load_team` | From `team.csv` |
| `meetings` | `date`, `transcript`, `minutes_json` | `scope.save_meeting` | Minutes stored as the validated model output |
| `action_items` | `text`, `owner`, `owner_side` (`client` / `supplier`), `due` | same | Client-side items feed the report's "what we need from you" |
| `requests` | `speaker`, `source_quote`, `text`, `verdict` (final, after code checks), `clause_no`, `clause_quote`, `reason`, `retrieval_score`, `work_type`, `est_hours_min/max` | same | One row per client request |
| `change_requests` | `request_ids` (JSON), `hours_min/max`, `cost_min/max`, `days_added`, `new_end_date`, `email_draft`, `status` (`draft` / `sent` / `approved` / `declined`) | `scope.save_change_request`, `client_decision` | Source of the margin counter |
| `proposals` | `agent`, `kind`, `change_json`, `status`, `approved_by` | `save_update` | Record of applied plan updates |
| `scope_versions` | `version`, `proposal_json`, `status` (`draft` / `sent` / `revision_requested` / `approved`), `client_reply` | `proposal.save_version`, `send`, `record_reply` | Every version of the proposed scope |
| `client_log` | `kind`, `direction` (`to_client` / `from_client`), `subject`, `body` | `comms.log_client` | Every message to and from the client |
| `audit_log` | `actor`, `action`, `before`, `after` (JSON), `created_at` | `db.audit` | Append-only; shown on the Audit log step |

### Status lifecycles

```mermaid
stateDiagram-v2
    direction LR
    state "Scope version" as SV {
        [*] --> draft
        draft --> sent: PM approves email
        sent --> revision_requested: client asks for changes
        sent --> approved: client approves
        approved --> [*]: PM signs → project
    }
```

```mermaid
stateDiagram-v2
    direction LR
    state "Change request" as CR {
        [*] --> sent: PM approves and sends
        sent --> approved: client approves → task added, deadline moves
        sent --> declined: client declines → logged
    }
```

### Audit actions

| Action | Actor |
|---|---|
| `proposal.drafted` | Scope Guard |
| `proposal.sent`, `proposal.approved`, `proposal.revision_requested` | PM |
| `sow.signed_from_proposal`, `project.created_from_sow` | PM, system |
| `plan.approved`, `plan.update_applied` | PM |
| `team.assignments_approved` | PM |
| `meeting.minutes_saved` | PM |
| `change_request.sent`, `change_request.approved_by_client`, `change_request.declined_by_client` | PM |
| `client_update.sent` | PM |
| `teams.risk_alert_posted`, `teams.status_report_posted` | PM |

## Sample data (`data/sample/`)

All made up.

| File | What | Used in |
|---|---|---|
| `discovery.txt` | Discovery call, 2 Dec 2026: Meridian Care wants an HR and IT Copilot in Teams, 3 SharePoint sites, 25 topics, 7–18 Dec; ServiceNow, Hindi and dashboards left out; knowledge transfer format to be agreed | Step 1 |
| `client_replies.json` | Two ready-made replies: "Asks for changes" (4th SharePoint site, first-day checklist topic) and "Approves" | Step 1 |
| `sow.md` | The signed sample SOW (3 sites), for skipping step 1 | Step 1 shortcut |
| `rate_card.csv` | 7 work types with hour ranges, role, USD 60/h and the phase to insert before | Step 4, CR decision |
| `team.csv` | Vikram Singh (developer, 5 days), Arjun Mehta (developer, 3 days), Neha Kapoor and Rohan Iyer (consultants, 5 days) | Step 3 |
| `transcript.txt` | Weekly check-in, 9 Dec 2026: leave/onboarding (in scope), ServiceNow (out), Hindi (out), extra training (unclear), site list by Friday, HR pilot first | Step 4 |
| `reference_plan.json` | A hand-made plan used by the schedule tests | Tests |

### SOW format

The parser (`sow.py`) needs:

```markdown
# Statement of Work: <title>

Client: <name>
Start date: YYYY-MM-DD
Go-live date: YYYY-MM-DD
Blended rate for changes: USD 60 per hour

## 2. In scope
2.1 First in-scope clause.

## 3. Exclusions (out of scope)
3.1 First exclusion.

## 4. Client responsibilities and assumptions
4.1 ...
```

Section type comes from the heading: "in scope" → `in_scope`, "exclusion" or "out of scope" → `exclusion`, "responsibilit" or "assumption" → `assumption`, anything else → `other`. `project.check_sow` rejects a SOW with no start or go-live date or no in-scope clauses, with a message saying what to add.

## Cache (`data/cache/`)

File name: `<step>-<24-char hash>.json`, where the hash covers the main model name, system prompt, prompt and output schema. Change any of these and that step misses the cache. That includes `GEMINI_MODEL`, any sample file, and `PMC_TODAY` (the board update prompt includes today's date). Embeddings are keyed on the embedding model, task type and text.

To refresh after changing a prompt or sample file, run `uv run python -m pmcopilot.demo` with a working key. Old files can be deleted; anything still needed is written again.

## Example outputs (`reports/`)

`status-2026-12-09.md` is a generated weekly status report and client email from the demo path: Red status (SharePoint task blocked on the critical path), CR-1 ServiceNow at USD 1,440–2,400 and +4 days, one open scope question.
