from datetime import UTC, datetime

from sqlalchemy import Column, DateTime
from sqlmodel import Field, SQLModel


class PhaseflowAdmin(SQLModel, table=True):
    __tablename__ = "phaseflow_admins"

    user_id: str = Field(primary_key=True)
    email: str | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
