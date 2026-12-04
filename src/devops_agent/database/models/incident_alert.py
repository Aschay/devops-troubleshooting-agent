from datetime import datetime
import uuid

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from devops_agent.database.base import Base


class IncidentAlert(Base):
    __tablename__ = "incident_alerts"

    fingerprint: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("incidents.id"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    last_event_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    last_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )