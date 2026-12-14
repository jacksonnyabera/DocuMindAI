"""add billing invoices

Revision ID: 19695b5387bb
Revises: d7a6c4f19b20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "19695b5387bb"
down_revision: Union[str, None] = "d7a6c4f19b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_number", sa.String(length=40), nullable=False),
        sa.Column("plan_name", sa.String(length=100), nullable=False),
        sa.Column("billing_interval", sa.String(length=20), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column(
            "billing_period_start",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "billing_period_end",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("payment_reference", sa.String(length=100), nullable=False),
        sa.Column(
            "issued_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "billing_interval IN ('monthly', 'annual')",
            name="ck_invoices_billing_interval",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_invoices_amount_positive",
        ),
        sa.CheckConstraint(
            "billing_period_end > billing_period_start",
            name="ck_invoices_valid_billing_period",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_number", name="uq_invoices_invoice_number"),
        sa.UniqueConstraint("payment_id", name="uq_invoices_payment_id"),
    )

    op.create_index(
        "ix_invoices_organization_issued_at",
        "invoices",
        ["organization_id", "issued_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_invoices_organization_issued_at",
        table_name="invoices",
    )
    op.drop_table("invoices")