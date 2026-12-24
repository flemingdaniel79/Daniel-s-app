from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Text
from sqlmodel import Field, SQLModel


class PhaseflowWorkflow(SQLModel, table=True):
    __tablename__ = "phaseflow_workflows"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    name: str = Field(unique=True, index=True)
    description: str | None = Field(default=None, sa_column=Column(Text))
    phases: list[str] = Field(sa_column=Column(JSON, nullable=False))
    initial_phase: str
    created_by: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
