"""Rollouts: a new version gets a growing share of a model's chats (Phase 4 step 4).

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = "'pending', 'canary', 'finishing', 'complete', 'rolling_back', 'rolled_back'"
ACTIVE_STATES = "'pending', 'canary', 'finishing', 'rolling_back'"


def upgrade() -> None:
    op.create_table(
        "rollouts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_id",
            UUID(as_uuid=True),
            sa.ForeignKey("models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # The ids become NULL if a version is deleted; the names stay, for the record.
        sa.Column(
            "old_version_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "new_version_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("old_version", sa.Text(), nullable=False),
        sa.Column("new_version", sa.Text(), nullable=False),
        sa.Column("canary_percent", sa.Integer(), nullable=False),
        sa.Column("then_percent", sa.Integer(), nullable=False),
        sa.Column("step_seconds", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        # The new version's share of the chats now.
        sa.Column("traffic_percent", sa.Integer(), nullable=False),
        sa.Column("step_started_at", sa.DateTime(timezone=True), nullable=True),
        # Rolling back a complete rollout: the old version is deployed again first.
        sa.Column("after_completion", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"state IN ({STATES})", name="rollouts_state_known"),
    )
    op.create_index("rollouts_by_model", "rollouts", ["model_id", "started_at"])
    # At most one rollout in progress per model name (rollout rule 4).
    op.create_index(
        "rollouts_one_active_per_model",
        "rollouts",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text(f"state IN ({ACTIVE_STATES})"),
    )


def downgrade() -> None:
    op.drop_table("rollouts")
