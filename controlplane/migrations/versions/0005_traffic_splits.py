"""Traffic splits: one per model name, between two of its versions (Phase 4 step 3).

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "traffic_splits",
        # One split per model name (split rule 6); it goes with the model.
        sa.Column(
            "model_id",
            UUID(as_uuid=True),
            sa.ForeignKey("models.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        # Deleting either version deletes the split (split rule 16).
        sa.Column(
            "version_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("percent", sa.Integer(), nullable=False),
        sa.Column(
            "rest_version_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("percent BETWEEN 0 AND 100", name="traffic_splits_percent_range"),
        sa.CheckConstraint("version_id <> rest_version_id", name="traffic_splits_two_versions"),
    )


def downgrade() -> None:
    op.drop_table("traffic_splits")
