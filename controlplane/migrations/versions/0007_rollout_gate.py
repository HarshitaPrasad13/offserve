"""Rollouts get the eval gate and the canary checks (Phase 4 step 5).

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATES = "'pending', 'canary', 'finishing', 'complete', 'rolling_back', 'rolled_back'"
NEW_STATES = OLD_STATES + ", 'evaluating', 'failed_eval'"
OLD_ACTIVE = "'pending', 'canary', 'finishing', 'rolling_back'"
NEW_ACTIVE = OLD_ACTIVE + ", 'evaluating'"


def _states(states: str, active: str) -> None:
    op.drop_constraint("rollouts_state_known", "rollouts", type_="check")
    op.create_check_constraint("rollouts_state_known", "rollouts", f"state IN ({states})")
    op.drop_index("rollouts_one_active_per_model", table_name="rollouts")
    op.create_index(
        "rollouts_one_active_per_model",
        "rollouts",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text(f"state IN ({active})"),
    )


def upgrade() -> None:
    _states(NEW_STATES, NEW_ACTIVE)
    op.add_column("rollouts", sa.Column("dataset", sa.Text(), nullable=True))
    op.add_column("rollouts", sa.Column("dataset_version", sa.Integer(), nullable=True))
    op.add_column(
        "rollouts",
        sa.Column(
            "eval_run_id",
            UUID(as_uuid=True),
            sa.ForeignKey("eval_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("rollouts", sa.Column("old_score", sa.Float(), nullable=True))
    op.add_column("rollouts", sa.Column("eval_score", sa.Float(), nullable=True))
    op.add_column("rollouts", sa.Column("pass_mark", sa.Float(), nullable=True))
    op.add_column(
        "rollouts",
        sa.Column("min_requests", sa.Integer(), nullable=False, server_default="20"),
    )
    op.add_column(
        "rollouts",
        sa.Column("speed_check", sa.Boolean(), nullable=False, server_default="true"),
    )
    # The gateway's counts when the current step began, per side (step 5 rule 11).
    op.add_column("rollouts", sa.Column("step_counts", JSONB(), nullable=True))
    op.add_column(
        "rollouts",
        sa.Column("canary_chats", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    for column in (
        "canary_chats",
        "step_counts",
        "speed_check",
        "min_requests",
        "pass_mark",
        "eval_score",
        "old_score",
        "eval_run_id",
        "dataset_version",
        "dataset",
    ):
        op.drop_column("rollouts", column)
    op.execute("UPDATE rollouts SET state = 'pending' WHERE state = 'evaluating'")
    op.execute("UPDATE rollouts SET state = 'rolled_back' WHERE state = 'failed_eval'")
    _states(OLD_STATES, OLD_ACTIVE)
