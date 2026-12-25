import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from controlplane.core.db import Base
from controlplane.features.registry.models import ModelVersion


class TrafficSplit(Base):
    """`percent` of a model name's chats go to `version`, the rest to `rest_version`."""

    __tablename__ = "traffic_splits"

    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), primary_key=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    percent: Mapped[int]
    rest_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    version: Mapped[ModelVersion] = relationship(foreign_keys=[version_id], lazy="joined")
    rest_version: Mapped[ModelVersion] = relationship(foreign_keys=[rest_version_id], lazy="joined")

    def shares(self) -> list[tuple[ModelVersion, int]]:
        """Each version with its percent: the chosen version first, then the rest."""
        return [(self.version, self.percent), (self.rest_version, 100 - self.percent)]
