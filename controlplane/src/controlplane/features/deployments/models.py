import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from controlplane.core.db import Base
from controlplane.features.registry.models import ModelVersion


class Deployment(Base):
    """One running (or stopped) copy of a model version. At most one per version (rule 23)."""

    __tablename__ = "deployments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), unique=True
    )
    engine: Mapped[str] = mapped_column(Text)
    max_model_len: Mapped[int]
    gpu_share: Mapped[float | None]
    desired_state: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    state_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Crashes since the last deploy (shown as RESTARTS).
    restart_count: Mapped[int] = mapped_column(default=0)
    # Crashes since the model last ran for 10 minutes without one; picks the restart wait.
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    # When the recent crashes happened; 3 within 10 minutes means failed.
    failure_times: Mapped[list[datetime]] = mapped_column(
        ARRAY(DateTime(timezone=True)), default=list
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    base_url: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    saved_logs: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    version: Mapped[ModelVersion] = relationship(lazy="joined")
