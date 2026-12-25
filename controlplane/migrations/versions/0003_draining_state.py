"""Deployments can be draining (Phase 4 step 1).

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATES = "'pending', 'loading', 'ready', 'restarting', 'failed', 'stopping', 'stopped'"
NEW_STATES = OLD_STATES + ", 'draining'"


def upgrade() -> None:
    op.drop_constraint("deployments_state_known", "deployments", type_="check")
    op.create_check_constraint("deployments_state_known", "deployments", f"state IN ({NEW_STATES})")


def downgrade() -> None:
    # Before draining existed, an undeployed model went straight to stopping.
    op.execute("UPDATE deployments SET state = 'stopping' WHERE state = 'draining'")
    op.drop_constraint("deployments_state_known", "deployments", type_="check")
    op.create_check_constraint("deployments_state_known", "deployments", f"state IN ({OLD_STATES})")
