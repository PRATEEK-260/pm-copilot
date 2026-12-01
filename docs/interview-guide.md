# Interview guide

What to know to explain and defend PM Copilot in the Penthara interview. Penthara facts used here came from our own design doc (Microsoft Solutions Partner; CEO Jasjit Chopra, a Microsoft MVP). Check them on their website and LinkedIn before the day.

## The pitch in 30 seconds

"Consultancies like Penthara sell fixed-fee Microsoft projects. Margin leaks two ways: clients ask for extra work in meetings and it gets done for free, and plans drift until go-live slips. PM Copilot has two agents. Scope Guard agrees the scope with the client, then checks every meeting against the signed contract and prices anything outside it. The Delivery Agent plans the work, assigns the team and keeps the board and the client updated. The model reads and writes; code does every date and dollar; the PM approves everything. Built with LangGraph and Gemini, and it would move to Azure OpenAI and Teams by changing one file."

## Concepts you should be able to explain

### AI agents

- **Agent**: a model that, given a goal, decides which steps or tools to use, with its outputs fed back into the next step. Here, agency is bounded on purpose: the model picks tool calls and judgements, but code executes and the PM approves.
- **Workflow vs agent**: our flows are mostly fixed graphs (a workflow) with model judgement inside the nodes. The plan's self-correction loop and the update tool-calling are the "agentic" parts. Being clear about this is a strength, not a weakness: predictable behaviour matters when a client is paying.
- **Multi-agent**: two agents with separate jobs and a typed contract between them. Benefit: each prompt stays focused, and the hand-off is testable.
- **Human in the loop**: every write is a separate function called on a PM click.

### LangGraph

- `StateGraph` with a typed state dict; nodes are functions returning partial updates; `add_conditional_edges` routes on state; `compile()`, then `invoke()` or `stream()`.
- Where we use it: self-correcting plan loop (draft → check → revise, max 2), update flow, five-step meeting flow with the hand-off node.
- Why not just Python functions: conditional routing and loops are explicit, streaming shows progress, and each node tests alone. It also has checkpointing and interrupts for human approval if we needed persistence (we keep approval in the UI instead).

### Structured output and function calling

- **Structured output**: pass a JSON Schema (from Pydantic), get JSON back, validate it, retry with the validation error if it fails.
- **Function calling**: declare tools with argument schemas; the model returns calls, not text. Mode `ANY` forces at least one call. The model never runs anything: code validates each call and applies it to a copy.

### RAG (retrieval-augmented generation)

- Embed each SOW clause; embed the request; cosine similarity; top-5 plus all exclusions go into the verdict prompt.
- Why add all exclusions: a missed exclusion means free work, and there are only a few.
- Why a score floor (0.5): if nothing in the SOW is close, the honest answer is "unclear".
- Grounding: the verdict must quote words from a retrieved clause, checked by string match after normalising.

### Critical path method (CPM)

- Forward pass: earliest start = max earliest finish of dependencies. Backward pass: latest finish = min latest start of successors. Slack = latest start − earliest start. Zero slack = critical.
- Why it matters: a blocked task on the critical path moves go-live day for day; one with slack doesn't (yet). That's the HIGH vs MEDIUM risk rule.
- Limitation: CPM assumes unlimited people. The Team step assigns real people and shows the real finish.

### Prompt injection

- Untrusted text (transcripts, client replies, SOWs) can contain instructions. Defence in depth: prompts say to treat it as data; outputs are schema-validated; decisions must cite the source; numbers come from code; tools are a fixed list with validated args; the PM approves; everything rendered is escaped.

### Hallucination controls

"No citation, no verdict", quote checks on the proposal, numbers never generated, RAG status by rule, template fallback for the report.

## Microsoft mapping (Penthara is a Microsoft partner)

| PM Copilot | Microsoft equivalent |
|---|---|
| Gemini in `llm.py` | Azure OpenAI (GPT-4o / GPT-4.1) in the tenant, or Azure AI Foundry |
| LangGraph agents | Azure AI Foundry Agent Service, Semantic Kernel, or Copilot Studio agents calling these functions |
| Chroma | Azure AI Search (vector + keyword hybrid) |
| SQLite | Dataverse or SharePoint lists |
| Streamlit UI | Teams tab / Power Apps; Copilot Studio for chat |
| Meeting transcript paste | Teams meeting transcripts via Microsoft Graph |
| Logged emails | Outlook drafts via Graph |
| Teams webhook cards | Already Teams Workflows (Power Automate) adaptive cards |
| Board | Planner or Azure DevOps |
| Sign-in | Entra ID |

Why not just Copilot Studio? It's great for conversational agents over SharePoint (that's literally the sample client project). PM Copilot needs deterministic scheduling, citation checks and a typed hand-off between agents, which is code. In production I'd keep this logic as an API and put a Copilot Studio or Teams front end on it.

## Likely questions and good answers

**Why two agents instead of one?**
Different jobs, different failure costs. Scope Guard must be conservative (wrong "in scope" = free work); the Delivery Agent must be precise about dates. Separate prompts stay short and focused, and the hand-off is a typed contract I can test.

**What does the agent actually decide, and what is hard-coded?**
The model decides language things: what the client asked for, which clause covers it, how to break a SOW into tasks, which tool calls a sentence means, how to word an email. Code decides anything with one right answer: dates, critical path, cost, who's free, RAG status, and whether the model's citations are real. See [agents.md](agents.md).

**How do you know a verdict is right?**
It must cite a clause that retrieval actually returned and quote words that appear in it; the clause type must fit the verdict; retrieval must be strong enough. Any failure becomes "unclear" and goes to the PM with the failed check shown. Tests cover each check. Next step would be a labelled evaluation set of transcripts.

**What if the model is down or out of quota?**
Retries with backoff, a chain of fallback models with cooldowns, quota detection, safe mode that replays saved outputs, a template report. Errors tell the PM what to do.

**How would you handle prompt injection?**
Layers, as in "Prompt injection" above. The key point: even a fully hijacked model can't change a number, send an email or save anything, because those are code and PM clicks.

**Why does the model never write numbers?**
Models are bad at arithmetic and dates, and a wrong price in a client email is the costliest mistake a PM can make. The model writes the words; code appends a facts table.

**Does a PM manage several projects at once?**
Usually yes, often several at once at a consultancy, especially short fixed-fee ones. The app shows one project for the demo; the schema already keys data by project, and a portfolio view of RAG and margin per project is the obvious next step.

**What would you change for production?**
Azure OpenAI and Entra ID, Dataverse, Graph for transcripts and email drafts, Planner/DevOps for tasks, an evaluation set run on every prompt change, and per-project access control. See [development.md](development.md#roadmap-if-this-went-to-production-at-a-microsoft-partner).

**How does it scale?**
The costly part is model calls: one to draft the proposal plus one per client revision, one to three for the plan, three per meeting (plus embeddings), one per board update and one per report. Caching identical calls, using a smaller model for extraction, and batching (all of a meeting's requests are judged in one call) keep it cheap.

**What was hardest?**
Pick one of these real problems from the build and tell it in your own words:
- The first proposal put knowledge transfer only under open questions, so the later training request was judged out of scope. Changing the prompt so "to be agreed" work stays in scope made it come out unclear, which is the honest answer.
- The Gemini free daily quota ran out during development and the report step failed. That led to the fallback model chain, quota detection, the template report and plain-language errors.
- Keeping the offline replay identical to the live run: every input on the demo path, including the pinned "today", has to stay the same or the cache misses.

**What did you learn?**
Where to draw the line between the model and code: let the model handle language and judgement, keep every number, date and status in code, and make the model cite its source so code can check it.

**How long did it take?**
Four days, Dec 1–4, from design doc to working demo, with tests.

## Questions to ask them

- How do your PMs handle change requests today, and where does scope creep usually come from?
- Do you build custom agents on Azure AI Foundry, or mostly Copilot Studio?
- What does a typical fixed-fee engagement look like for you: size, length, team?
- What would you expect someone in this role to ship in the first three months?

## Files to know well enough to open live

| File | Why |
|---|---|
| `pmcopilot/graph.py` | The three graphs; the meeting graph is the centrepiece |
| `pmcopilot/scope.py` → `check_verdict` | "No citation, no verdict" |
| `pmcopilot/schemas.py` | The typed hand-off |
| `pmcopilot/schedule.py` → `compute`, `simulate_change` | CPM and the impact answer |
| `pmcopilot/delivery.py` → `apply_calls` | How tool calls are validated |
| `pmcopilot/llm.py` → `_call_with_backoff` | Resilience |
