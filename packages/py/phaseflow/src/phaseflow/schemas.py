from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Phase = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
JsonObject = dict[str, Any]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Actor(BaseModel):
    id: str
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    is_admin: bool = False


class AdminResponse(BaseModel):
    user_id: str
    email: str | None = None
    created_at: datetime


class AdminCreate(InputModel):
    user_id: Name
    email: str | None = None


class TransitionCreate(InputModel):
    name: Name
    from_phase: Phase
    to_phase: Phase
    requires_approval: bool = False


class WorkflowCreate(InputModel):
    name: Name
    description: str | None = Field(default=None, max_length=2000)
    phases: list[Phase] = Field(min_length=2, max_length=100)
    initial_phase: Phase
    transitions: list[TransitionCreate] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_definition(self) -> Self:
        if len(set(self.phases)) != len(self.phases):
            raise ValueError("Phases must be unique")
        if self.initial_phase not in self.phases:
            raise ValueError("initial_phase must be one of phases")
        names = [transition.name for transition in self.transitions]
        if len(set(names)) != len(names):
            raise ValueError("Transition names must be unique")
        targets = [
            (transition.from_phase, transition.to_phase)
            for transition in self.transitions
        ]
        if len(set(targets)) != len(targets):
            raise ValueError("Each from_phase and to_phase pair must be unique")
        for transition in self.transitions:
            if (
                transition.from_phase not in self.phases
                or transition.to_phase not in self.phases
            ):
                raise ValueError(
                    f"Transition {transition.name!r} names an unknown phase"
                )
            if transition.from_phase == transition.to_phase:
                raise ValueError(f"Transition {transition.name!r} must change phase")
        return self


class RuleResponse(BaseModel):
    id: str
    transition_id: str
    version: int
    source: str
    is_active: bool
    created_by: str
    created_at: datetime


class TransitionResponse(BaseModel):
    id: str
    workflow_id: str
    name: str
    from_phase: str
    to_phase: str
    requires_approval: bool
    active_rule_id: str | None = None
    rules: list[RuleResponse] = Field(default_factory=list)


class WorkflowResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    phases: list[str]
    initial_phase: str
    created_by: str
    created_at: datetime
    transitions: list[TransitionResponse] = Field(default_factory=list)


class InstanceCreate(InputModel):
    name: Name
    data: JsonObject = Field(default_factory=dict)


class InstanceResponse(BaseModel):
    id: str
    workflow_id: str
    name: str
    current_phase: str
    data: JsonObject
    status: str
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class TransitionRequest(InputModel):
    request_id: UUID
    transition_id: str
    input: JsonObject = Field(default_factory=dict)


class RunResponse(BaseModel):
    id: str
    instance_id: str
    transition_id: str
    rule_version_id: str | None = None
    workflow_execution_id: str | None = None
    instance_version: int
    from_phase: str
    requested_phase: str
    status: str
    requested_by: str
    input: JsonObject
    result: JsonObject
    reason: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalRequest(InputModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(default="", max_length=1000)


class ApprovalSignal(InputModel):
    decision: Literal["approve", "reject"]
    reason: str = ""
    approved_by: str


class RuleCreate(InputModel):
    source: str = Field(min_length=1, max_length=16384)
    activate: bool = False


class RuleResult(InputModel):
    allowed: bool
    reason: str = Field(default="", max_length=1000)
    patch: JsonObject = Field(default_factory=dict)
    next_phase: str | None = Field(default=None, max_length=100)


class RuleTestRequest(InputModel):
    source: str = Field(min_length=1, max_length=16384)
    context: JsonObject = Field(default_factory=dict)


class RuleTestResponse(BaseModel):
    valid: bool
    result: RuleResult | None = None
    error: str | None = None


class TransitionWorkflowInput(InputModel):
    run_id: str


class TransitionContext(InputModel):
    run_id: str
    instance_id: str
    workflow_id: str
    transition_id: str
    rule_version_id: str
    rule_source: str
    instance_version: int
    current_phase: str
    target_phase: str
    requires_approval: bool
    data: JsonObject
    input: JsonObject
    requested_by: str


class TransitionWorkflowResult(InputModel):
    run_id: str
    status: str
    reason: str | None = None
    result: JsonObject = Field(default_factory=dict)


class LoadedRun(InputModel):
    context: TransitionContext | None = None
    terminal_result: TransitionWorkflowResult | None = None


class RuleEvaluation(InputModel):
    result: RuleResult | None = None
    error: str | None = None


class FinishRunInput(InputModel):
    run_id: str
    status: Literal["denied", "rejected", "failed"]
    reason: str | None = None
    result: JsonObject = Field(default_factory=dict)
    approval: ApprovalSignal | None = None


class ApplyTransitionInput(InputModel):
    run_id: str
    evaluation: RuleResult
    approval: ApprovalSignal | None = None


class AuditResponse(BaseModel):
    id: str
    entity_type: str
    entity_id: str
    action: str
    actor_id: str
    details: JsonObject
    created_at: datetime
