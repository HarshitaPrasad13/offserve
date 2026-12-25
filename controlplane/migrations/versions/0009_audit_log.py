"""The audit log, and the control plane's own limited database user (Phase 5 step 2).

The control plane used to connect as the database owner, which can change anything. From here
it connects as offserve_controlplane: it may read and change the platform's tables, but only
add to and read the audit log, and it cannot change any table's structure. This migration runs
as the owner (the migrate service), so it creates that user with its password (from a secret
file since Phase 5 step 5).

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from controlplane.core.secret_files import secret_from_env

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "offserve_controlplane"


def upgrade() -> None:
    # From a file named by CONTROLPLANE_APP_DB_PASSWORD_FILE (secrets/controlplane_db_password
    # since Phase 5 step 5), or from CONTROLPLANE_APP_DB_PASSWORD.
    password = secret_from_env("CONTROLPLANE_APP_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "CONTROLPLANE_APP_DB_PASSWORD_FILE is required (the control plane's database "
            "password, secrets/controlplane_db_password)"
        )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("status", sa.Integer()),
        sa.Column("details", JSONB(), nullable=False),
        sa.Column("prev_hash", sa.Text(), nullable=False),
        sa.Column("hash", sa.Text(), nullable=False),
        sa.CheckConstraint("result IN ('ok', 'denied', 'failed')", name="audit_log_result_known"),
    )
    op.create_index("audit_log_at", "audit_log", ["at"])

    # As in 0001: the password goes in as a bound parameter, never pasted into SQL text.
    op.execute(sa.text("SELECT set_config('offserve.app_pw', :pw, true)").bindparams(pw=password))
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                EXECUTE format('ALTER ROLE {APP_ROLE} LOGIN PASSWORD %L',
                               current_setting('offserve.app_pw'));
            ELSE
                EXECUTE format('CREATE ROLE {APP_ROLE} LOGIN PASSWORD %L',
                               current_setting('offserve.app_pw'));
            END IF;
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO {APP_ROLE}', current_database());
        END
        $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    # Tables added by later migrations get the same rights.
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE ON SEQUENCES TO {APP_ROLE}")
    # The audit log only grows; migrations are the owner's business.
    op.execute(f"REVOKE ALL ON audit_log, alembic_version FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON audit_log TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_table("audit_log")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                -- Removes its rights here, including the default ones; it owns nothing.
                DROP OWNED BY {APP_ROLE};
                DROP ROLE {APP_ROLE};
            END IF;
        END
        $$;
        """
    )
