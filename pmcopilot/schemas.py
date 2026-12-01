"""JSON schemas the LLM must return. Pydantic validates; invalid output is retried by llm.py."""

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
