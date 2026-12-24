from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime
from sqlmodel import Field, SQLModel


class PhaseflowInstance(SQLModel, table=True):
    __tablename__ = "phaseflow_instances"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    workflow_id: str = Field(index=True)
    name: str = Field(index=True)
    current_phase: str = Field(index=True)
    data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    status: str = Field(default="active", index=True)
    version: int = Field(default=1)
    created_by: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
