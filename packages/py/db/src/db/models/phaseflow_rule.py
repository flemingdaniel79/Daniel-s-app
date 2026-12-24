from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


class PhaseflowRule(SQLModel, table=True):
    __tablename__ = "phaseflow_rules"
    __table_args__ = (
        UniqueConstraint("transition_id", "version", name="uq_phaseflow_rule_version"),
    )

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    transition_id: str = Field(index=True)
    version: int
    source: str = Field(sa_column=Column(Text, nullable=False))
    is_active: bool = Field(default=False, index=True)
    created_by: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
