"""reconciliation state for unknown write outcomes

Revision ID: 20261222_0014
Revises: 20261122_0013
"""

from alembic import op
import sqlalchemy as sa


revision = "20261222_0014"
down_revision = "20261122_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "write_outcome_reconciliations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.String(length=200), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("actor_id", sa.String(length=200), nullable=False),
        sa.Column("operation", sa.String(length=80), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("owner_actor_id", sa.String(length=200), nullable=False),
        sa.Column("claimed_at", sa.DateTime(), nullable=False),
        sa.Column("result", sa.String(length=20), nullable=True),
        sa.Column("resolved_by_actor_id", sa.String(length=200), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "tenant_id",
            "actor_id",
            "operation",
            "idempotency_key",
            name="uq_write_outcome_reconciliation_scope",
        ),
    )
    op.create_index(
        "ix_policy_audit_write_attempts",
        "policy_audit_events",
        ["created_at", "id"],
        postgresql_where=sa.text("execution_status = 'attempted'"),
        sqlite_where=sa.text("execution_status = 'attempted'"),
    )


def downgrade() -> None:
    op.drop_index("ix_policy_audit_write_attempts", table_name="policy_audit_events")
    op.drop_table("write_outcome_reconciliations")
