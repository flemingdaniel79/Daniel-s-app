from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime
from sqlmodel import Field, SQLModel


class PhaseflowAudit(SQLModel, table=True):
    __tablename__ = "phaseflow_audit_events"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    entity_type: str
    entity_id: str = Field(index=True)
    action: str
    actor_id: str
    details: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
