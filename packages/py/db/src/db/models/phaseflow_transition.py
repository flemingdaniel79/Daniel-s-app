from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel


class PhaseflowTransition(SQLModel, table=True):
    __tablename__ = "phaseflow_transitions"
    __table_args__ = (
        UniqueConstraint("workflow_id", "name", name="uq_phaseflow_transition_name"),
        UniqueConstraint(
            "workflow_id",
            "from_phase",
            "to_phase",
            name="uq_phaseflow_transition_phases",
        ),
    )

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    workflow_id: str = Field(index=True)
    name: str
    from_phase: str
    to_phase: str
    requires_approval: bool = False
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
