# Demo runbook

How to prepare and run the live demo for the Penthara interview (5 Dec 2026).

The time slot is not confirmed. The "4 minutes" in the design doc was our own estimate, so check the invite or ask the recruiter how long you have for the demo, for the whole presentation and for questions. Pick the script below that fits.

## The day before (Dec 4)

1. **Freeze the model.** Check `GEMINI_MODEL` in `.env` and don't change it again: the saved outputs are keyed on it.
2. **Check `PMC_TODAY=2026-12-09`** in `.env`.
3. **Warm up** once your Gemini quota has reset (around midnight Pacific):
   ```bash
   uv run python -m pmcopilot.demo
   ```
   It must end with `OK: the whole demo replays offline.` If it fails part-way, run it again: it continues from what it saved.
4. **Run the tests**: `uv run pytest -q` (64 passed).
5. **Rehearse twice in a row** without errors, timing yourself, once with safe mode on and once off.
6. **Record a backup video** of one clean run (screen plus voice). If everything fails live, play it.
7. **Have the 5-slide deck open** in another tab.
8. **Read the example report** in `reports/status-2026-12-09.md` so you can show it if the report step is slow.

## On the day

- Close other apps, turn off notifications, set browser zoom so the page reads well on a shared screen (110–125%).
- Start the app: `uv run streamlit run app.py`, open http://localhost:8501.
- Sidebar → **Start the demo again** so you begin from the discovery call.
- **Decide on safe mode before you start.** Safe mode on = no network, instant, identical to rehearsal. Recommended for the live demo; you can say so ("this replays the agent's real answers from this morning, so we're not at the mercy of conference Wi-Fi").
- Keep to the rehearsed path: in safe mode only it has saved answers. That means:
  - sample transcripts and replies unchanged, "Asks for changes" first, then "Approves";
  - don't change task owners on the Team step (owners are part of the board update prompt);
  - send only the ServiceNow change request, not the Hindi one;
  - use the pre-filled board update sentence;
  - write the report before recording the client's answer on CR-1.
- Keep a terminal tab open with the warm-up output, in case they ask what's real.

## Script: 4 minutes

Lead with the one moment that shows both agents and the hand-off. Before the call, click through steps 1–3 in safe mode (proposal v1 → changes → v2 → approve → sign, draft and approve the plan, approve the team). It takes under a minute, and you then show those steps as finished work and spend the time on step 4.

| Time | Do | Say |
|---|---|---|
| 0:00–0:30 | Show the letterhead and step bar | "A PM on a fixed-fee Microsoft project loses margin two ways: scope creep in client meetings and plans that drift. Two agents: Scope Guard protects the contract, the Delivery Agent runs the plan. The model reads and writes; code does every number; I approve everything." |
| 0:30–1:00 | Step 1: show proposal v2 redline (already drafted, or draft it) | "After the discovery call Scope Guard drafts the scope. Every line quotes the call. The client asked for a fourth site; here's exactly what changed. Sign it and it becomes the SOW." |
| 1:00–1:20 | Step 2: Gantt | "Delivery Agent breaks the SOW into tasks; code computes the critical path. If the plan doesn't fit, it gets the critical path back and fixes itself." |
| 1:20–3:00 | Step 4: run Scope Guard on the meeting | Read the stamps aloud: "Leave and onboarding: in scope, here's the clause. ServiceNow: out of scope, exclusion 3.1. The rate card says 24 to 40 hours, $1,440–2,400. Then Scope Guard asks the Delivery Agent: what does this do to go-live? Typed message, answered by the scheduler, not the model: four working days, go-live moves to the 24th. And the training session is unclear, because the SOW says the format is to be agreed. When the agent can't cite the contract, it doesn't guess." Approve the CR. |
| 3:00–3:40 | Step 5: type the update, apply | "One sentence. The agent turns it into tool calls; code applies them on a copy and shows a HIGH risk: the blocked SharePoint task is on the critical path." |
| 3:40–4:00 | Step 6: margin counter, report | "Status Red, set by rule. And the number a delivery head cares about: unpaid work priced instead of given away." |

## Script: 8–10 minutes

Same story, every step, at a calm pace.

1. **Proposal (2 min).** Draft from the discovery call. Point at quotes in the margin. Approve and send. Pick "Asks for changes", revise, show the redline. Pick "Approves", sign.
2. **Plan (1 min).** Draft. Open "Why?" to show the model call vs the critical-path tool. Approve.
3. **Team (1 min).** Show Arjun only working Mon–Wed and nobody double-booked. Approve.
4. **Meeting (2.5 min).** Show the pre-meeting brief. Run Scope Guard and narrate the live steps. Walk through the four verdict cards and the ✓/✗ checks. Open the hand-off in "Why?" to show the two typed messages. Approve and send the ServiceNow CR. Save minutes.
5. **Board (1 min).** Update, preview, apply. Point at the HIGH risk.
6. **Client update (1.5 min).** Margin counter. Write the report, show it's Red by rule. Approve and send the update; show the client log. Last, click "Client approved" on CR-1 and watch go-live move to 24 Dec (do this after the report: it changes the facts the report is written from).
7. **Audit log (15 s).** Every agent action and approval.

## Script: 2 minutes (if they cut you short)

Step 4 only: run Scope Guard on the meeting, read the four verdicts, show the hand-off and the CR email with code's numbers. One sentence each for the other steps.

## If something goes wrong

| Problem | Do this |
|---|---|
| Quota or overloaded message | Sidebar → turn on safe mode → click the button again. Say: "Free tier. This is why the app has a replay mode and a model fallback chain." |
| "No saved answer" in safe mode | You changed an input. **Start the demo again** and follow the sample path |
| Page looks stuck | Wait 10 s (a model call can take that long). Then refresh: approved data is in the database, unapproved results are re-run |
| Report step fails | It falls back to template wording on its own. If not, show `reports/status-2026-12-09.md` |
| App won't start | Play the backup video, then walk through the slides |
| Wrong step state after a refresh | Sidebar → **Start the demo again**, then use the step bar to jump; in safe mode each step re-runs instantly |

## What to have ready to show if asked

- `pmcopilot/graph.py`: the meeting graph, 30 lines.
- `pmcopilot/scope.py` `check_verdict`: "no citation, no verdict".
- `pmcopilot/schemas.py`: `ScheduleImpactRequest` / `ScheduleImpactResponse`.
- `pmcopilot/schedule.py` `compute`: the critical path in about 30 lines.
- The test run: 64 passed in under a second.
