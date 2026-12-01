"""JSON schemas the LLM must return. Pydantic validates; invalid output is retried by llm.py."""

from typing import Literal

from pydantic import BaseModel, Field


class PlanTask(BaseModel):
    id: str = Field(description="Short id like T1, T2, ...")
    name: str
    role: str = Field(description="consultant or developer")
    estimate_days: float = Field(gt=0, le=10, description="Working days, in multiples of 0.5")
    depends_on: list[str] = Field(default_factory=list, description="Ids of tasks that must finish first")
    phase: str = Field(description="One of: kickoff, setup, build, uat, go_live")
    sow_clause: str = Field(description="The SOW clause number this task delivers, e.g. 2.3")


class PlanDraft(BaseModel):
    tasks: list[PlanTask] = Field(min_length=3, max_length=20)
    assumptions: list[str] = Field(default_factory=list, description="Anything the plan assumes that the SOW does not say")


# ---------- Delivery Agent tools for plain-English updates ----------

TaskStatus = Literal["todo", "in_progress", "blocked", "done"]


class UpdateTaskArgs(BaseModel):
    task_id: str = Field(description="Id of an existing task, e.g. T3")
    status: TaskStatus | None = Field(default=None, description="New status, if the update changes it")
    blocked_reason: str | None = Field(default=None, description="Why the task is blocked and what unblocks it")
    estimate_days: float | None = Field(default=None, gt=0, le=20, description="New estimate in working days, only if the PM gives one")


class AddTaskArgs(BaseModel):
    name: str
    role: str = Field(description="consultant or developer")
    estimate_days: float = Field(gt=0, le=20)
    depends_on: list[str] = Field(default_factory=list, description="Ids of existing tasks that must finish first")
    phase: str = Field(description="One of: kickoff, setup, build, uat, go_live")


class NoChangeArgs(BaseModel):
    reason: str = Field(description="Why this update needs no change to the plan")


# ---------- Scope Guard ----------

class ActionItem(BaseModel):
    text: str
    owner: str = Field(description="Person responsible, as named in the meeting")
    owner_side: Literal["client", "supplier"]
    due: str | None = Field(default=None, description="Due date or day as said in the meeting, if any")


class ClientRequest(BaseModel):
    speaker: str
    source_quote: str = Field(description="The client's exact words from the transcript, copied verbatim")
    text: str = Field(description="What the client wants delivered, in one plain sentence")
    scope_query: str = Field(description="The requested work restated in SOW terms, e.g. 'multilingual support: answers in Hindi'")


class MeetingExtraction(BaseModel):
    summary: str = Field(description="Three to five sentence summary of the meeting")
    decisions: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    requests: list[ClientRequest] = Field(default_factory=list,
                                          description="Only asks by the client for the supplier to deliver work or capability")


class ScopeVerdict(BaseModel):
    request_id: int
    verdict: Literal["in_scope", "out_of_scope", "unclear"]
    clause_no: str | None = Field(default=None, description="The SOW clause number the verdict relies on")
    clause_quote: str | None = Field(default=None, description="Exact words copied from that clause that decide the verdict")
    reason: str = Field(description="One sentence: why the clause makes this in scope, out of scope or unclear")
    work_type: str | None = Field(default=None, description="For out_of_scope: the matching rate-card work_type, or null if none fits")


class ScopeVerdicts(BaseModel):
    verdicts: list[ScopeVerdict]


class ChangeRequestText(BaseModel):
    request_id: int
    subject: str
    body: str = Field(description="Email body to the client. No hours, costs or dates: a table with those is appended.")


class ChangeRequestDrafts(BaseModel):
    drafts: list[ChangeRequestText]


# Agent-to-agent contract: typed messages, not free text.

class ScheduleImpactRequest(BaseModel):
    """Scope Guard -> Delivery Agent."""
    request: str
    estimated_hours: float = Field(gt=0)
    role_needed: str
    insert_before_phase: str


class ScheduleImpactResponse(BaseModel):
    """Delivery Agent -> Scope Guard."""
    days_added: int
    new_end_date: str
    on_critical_path: bool
    affected_tasks: list[str]
    deadline_missed: bool
    working_days_late: int


# ---------- Scope Guard, before the project: the proposed scope ----------

class ScopeItem(BaseModel):
    text: str = Field(description="One line of the scope, written as a contract clause")
    source_quote: str = Field(description="Exact words from the meeting (or the client's reply) this line comes from")


class ProposedScope(BaseModel):
    title: str = Field(description="Short project name, e.g. 'Knowledge Base Copilot'")
    client: str = Field(description="Client organisation name")
    client_contact: str = Field(description="First name of the client person to address the proposal to")
    summary: str = Field(description="One or two sentences: what will be built and why")
    in_scope: list[ScopeItem] = Field(min_length=1, max_length=15)
    exclusions: list[ScopeItem] = Field(default_factory=list, max_length=10)
    assumptions: list[ScopeItem] = Field(default_factory=list, max_length=10)
    start_date: str = Field(description="Start date as YYYY-MM-DD")
    working_days: int = Field(ge=1, le=60, description="Engagement length in working days")
    open_questions: list[str] = Field(default_factory=list, description="Things still to agree with the client")


class AssignTaskArgs(BaseModel):
    task_id: str = Field(description="Id of an existing task, e.g. T4")
    owner: str = Field(description="Full name of a team member from the team list")
