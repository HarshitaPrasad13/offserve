"""Teams, API keys and the read-only gateway role.

Revision ID: 0001
Revises:
Create Date: 2026-11-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from controlplane.core.secret_files import secret_from_env

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GATEWAY_ROLE = "offserve_gateway"


def upgrade() -> None:
    # From a file named by CONTROLPLANE_GATEWAY_DB_PASSWORD_FILE (secrets/gateway_db_password
    # since Phase 5 step 5), or from CONTROLPLANE_GATEWAY_DB_PASSWORD.
    password = secret_from_env("CONTROLPLANE_GATEWAY_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "CONTROLPLANE_GATEWAY_DB_PASSWORD_FILE is required (gateway role password)"
        )

    op.create_table(
        "teams",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column("rate_limit_burst", sa.Integer(), nullable=False),
        sa.Column("rate_limit_per_second", sa.Double(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("team_id", UUID(as_uuid=True), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("allowed_models", ARRAY(sa.Text()), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )

    # The password travels as a bound parameter into a transaction-local setting, and the
    # DO block quotes it with %L, so it is never pasted into SQL text.
    op.execute(
        sa.text("SELECT set_config('offserve.gateway_pw', :pw, true)").bindparams(pw=password)
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{GATEWAY_ROLE}') THEN
                EXECUTE format('ALTER ROLE {GATEWAY_ROLE} LOGIN PASSWORD %L',
                               current_setting('offserve.gateway_pw'));
            ELSE
                EXECUTE format('CREATE ROLE {GATEWAY_ROLE} LOGIN PASSWORD %L',
                               current_setting('offserve.gateway_pw'));
            END IF;
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO {GATEWAY_ROLE}', current_database());
        END
        $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {GATEWAY_ROLE}")
    op.execute(f"GRANT SELECT ON teams, api_keys TO {GATEWAY_ROLE}")


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{GATEWAY_ROLE}') THEN
                REVOKE ALL ON teams, api_keys FROM {GATEWAY_ROLE};
                REVOKE USAGE ON SCHEMA public FROM {GATEWAY_ROLE};
                EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM {GATEWAY_ROLE}',
                               current_database());
                DROP ROLE {GATEWAY_ROLE};
            END IF;
        END
        $$;
        """
    )
    op.drop_table("api_keys")
    op.drop_table("teams")
