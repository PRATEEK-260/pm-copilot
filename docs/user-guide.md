# User guide: running a project with PM Copilot

You are the project manager at an IT consultancy. You've just had a discovery call with a new client. This guide follows the sample project, a Knowledge Base Copilot for Meridian Care Hospitals, through the six steps at the top of the page.

The app's "today" is pinned to Wed 9 Dec 2026 (`PMC_TODAY`), the day of the sample weekly meeting.

Two things are true on every step:
- **Nothing is saved or sent until you click.** Agent output appears as a draft ("not saved yet") with an approve button.
- **"Why?"** under each result shows every model call and every code check, with timings.

The settings sidebar (arrow at the top left) has demo safe mode, the model name, Teams status and **Start the demo again**, which wipes the project and starts from the discovery call.

## 1. Proposal

**Goal:** agree the scope with the client before any work starts.

1. The discovery call transcript is on the left. You can edit it under **Edit the transcript**.
2. Click **Draft the proposed scope**. Scope Guard writes the proposal as a contract draft: what we will deliver, what is excluded, what the client must provide, the timeline and open questions. Every line carries the words from the call it came from.
3. Read the margin notes. A line that doesn't quote the call is flagged in red. So is a start date that falls on a weekend.
4. Click **Approve and send to the client**. The email is written by code from the scope, so it matches what will be signed. In the demo it is logged, not sent.
5. Record the client's reply: pick a ready-made reply (**Asks for changes** or **Approves**) or paste a real one.
   - If they ask for changes, click **Revise the scope**. Version 2 shows what was added and removed, line by line. Approve and send it.
   - If they approve, click **Sign and start the project**. The approved scope becomes the Statement of Work, and the app moves to the plan.

**Shortcut:** under **Already have a signed SOW?** use the signed sample SOW, or upload your own `.md` / `.txt` SOW (see the format in [data-model.md](data-model.md#sow-format)).

In the sample the client asks for a fourth SharePoint site and a first-day checklist topic. Version 2 adds both and is approved.

## 2. Plan

**Goal:** a delivery plan that fits the contract dates.

1. Click **Draft the plan**. The Delivery Agent breaks each in-scope clause into tasks, and code computes the critical path and dates. If the plan breaks a rule (ends late, cites an excluded clause, missing UAT or go-live task) the agent revises it, up to twice.
2. Check the Gantt chart: critical tasks are marked, and the go-live line is drawn in. Each task cites its SOW clause.
3. Read **Assumptions to confirm with the client**, and any warnings left after revision.
4. Click **Approve plan**. Only now does the plan reach the board.

## 3. Team

**Goal:** a named owner for every task, and a real finish date for the people you have.

1. The Delivery Agent assigns each task to someone with the right role who can finish it earliest. It works in half days, respects part-time days (Arjun works Mon–Wed) and never double-books anyone.
2. **Who does what** shows owners and dates; the chart shows each person's days.
3. Change any owner in the table; the dates update.
4. Click **Approve assignments**.

The critical path assumes unlimited people. This step is where you find out whether your actual team finishes on time.

## 4. Meeting

**Goal:** minutes, and no unpaid work slipping through.

1. **Before the call** is your brief: status, risks, blocked work, change requests awaiting the client, and a suggested agenda. Built by code from live data.
2. The weekly check-in transcript is shown (editable). Click **Run Scope Guard on this meeting**. You'll see each step tick off: read the transcript → search the SOW → judge each request → price it → ask the Delivery Agent about the schedule → draft the change request.
3. Each client request gets a card with a stamp:
   - **In scope**: with the clause and the exact words that cover it.
   - **Out of scope**: with the clause, the rate-card estimate, cost, the schedule impact from the Delivery Agent, and a drafted change request email.
   - **Unclear**: the checks failed or the SOW leaves it open. You decide. The card shows which check failed.
4. For an out-of-scope request, review the email and click **Approve and send change request**. It is logged to the client log with status "waiting for the client".
5. Review the minutes, decisions and **Action items**, then click **Save minutes**.

In the sample: leave/onboarding answers are in scope (the topics clause: 2.4 on the SOW signed from the proposal, 2.3 on the sample SOW); ServiceNow tickets are out (3.1, USD 1,440–2,400, go-live moves to 24 Dec); Hindi is out (3.2); an extra training session is unclear because the knowledge-transfer format is "to be agreed".

## 5. Board

**Goal:** keep the plan true without editing tasks by hand.

1. Type what happened in one sentence, e.g. *"Kickoff and environment setup are done. SharePoint access is blocked until the client's IT approves permissions."* (pre-filled in the demo).
2. Click **Update the board**. The agent turns it into changes, and code shows **Proposed changes, not saved yet**: status changes, blocked reasons, any rejected calls, how go-live moves, and new risks.
3. Click **Apply to the board** or **Discard**.
4. The board shows To do / In progress / Blocked / Done cards with owner, dates and critical-path marks. **Risks** below it are computed by rule. A blocked task on the critical path is HIGH.
5. With a Teams webhook set, **Send the high risks to Teams** posts an alert card.

## 6. Client update

**Goal:** tell the client where things stand, and show the money protected.

1. The top row is the margin counter: out-of-scope requests caught, unpaid work priced instead of given away, hours, and how many CRs the client approved.
2. **Change requests**: when the client answers, click **Client approved** (the work is added to the plan before the right phase and the official go-live moves) or **Client declined** (logged).
3. Click **Write this week's report**. The status colour, dates, tables and numbers are computed by code; the agent writes the headline, summary, next steps and asks. If no model is available, the report is written from a template instead, so it never fails.
4. **Download report** saves it as markdown. **Post the report to Teams** sends a status card (if configured).
5. Review the client email and click **Approve and send the update**. The **client log** shows every message to and from the client since the proposal.

## Audit log

Every agent action and every approval, newest first: who, what, when.

## When something goes wrong

| Message | What to do |
|---|---|
| "Gemini's free daily quota is used up" | Turn on demo safe mode, or wait until about midnight Pacific |
| "Gemini is overloaded right now" | Try again in a minute, or turn on safe mode |
| "Safe mode is on, but this step has no saved answer" | Safe mode only replays the rehearsed path. Use the sample inputs unchanged, or turn safe mode off |
| "No Gemini API key is set" | Add `GEMINI_API_KEY` to `.env` and restart, or turn on safe mode |
| Upload rejected | The SOW needs a start date, a go-live date and an "In scope" section with numbered clauses |
| Results disappeared | Someone pressed **Start the demo again** in another tab; results tied to the old project are cleared |
