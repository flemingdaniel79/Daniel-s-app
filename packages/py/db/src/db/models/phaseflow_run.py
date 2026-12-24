from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Text
from sqlmodel import Field, SQLModel


class PhaseflowRun(SQLModel, table=True):
    __tablename__ = "phaseflow_runs"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    instance_id: str = Field(index=True)
    transition_id: str = Field(index=True)
    rule_version_id: str | None = Field(default=None, index=True)
    workflow_execution_id: str | None = None
    request_hash: str
    instance_version: int
    from_phase: str
    requested_phase: str
    status: str = Field(default="pending", index=True)
    requested_by: str
    input_data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    instance_data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    result: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    reason: str | None = Field(default=None, sa_column=Column(Text))
    approved_by: str | None = None
    approved_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
