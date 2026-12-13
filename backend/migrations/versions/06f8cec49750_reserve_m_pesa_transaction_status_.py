
"""reserve M-Pesa transaction status requests

Revision ID: 06f8cec49750
Revises: 6e9e51dd21d4
Create Date: 2026-12-10 22:45:46.180476
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "06f8cec49750"
down_revision: Union[str, Sequence[str], None] = "6e9e51dd21d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_mpesa_status_check_status_valid",
        "mpesa_transaction_status_checks",
        type_="check",
    )

    op.create_check_constraint(
        "ck_mpesa_status_check_status_valid",
        "mpesa_transaction_status_checks",
        "status IN ('requesting', 'pending', 'succeeded', "
        "'failed', 'rejected', 'timed_out')",
    )

    op.alter_column(
        "mpesa_transaction_status_checks",
        "originator_conversation_id",
        existing_type=sa.VARCHAR(length=100),
        nullable=True,
    )

    op.alter_column(
        "mpesa_transaction_status_checks",
        "conversation_id",
        existing_type=sa.VARCHAR(length=100),
        nullable=True,
    )

    op.create_index(
        "uq_mpesa_status_check_active_payment",
        "mpesa_transaction_status_checks",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('requesting', 'pending')"
        ),
    )
    op.alter_column(
        "mpesa_transaction_status_checks",
        "status",
        existing_type=sa.VARCHAR(length=20),
        server_default=sa.text("'requesting'"),
    )


def downgrade() -> None:
    connection = op.get_bind()

    incomplete_count = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM mpesa_transaction_status_checks
            WHERE originator_conversation_id IS NULL
            OR conversation_id IS NULL
            """
        )
    ).scalar_one()

    if incomplete_count:
       raise RuntimeError(
            "Cannot downgrade while transaction status records "
            "have missing conversation identifiers. Resolve them first."
        )

    op.drop_index(
        "uq_mpesa_status_check_active_payment",
        table_name="mpesa_transaction_status_checks",
    )

    op.alter_column(
        "mpesa_transaction_status_checks",
        "conversation_id",
        existing_type=sa.VARCHAR(length=100),
        nullable=False,
    )

    op.alter_column(
        "mpesa_transaction_status_checks",
        "originator_conversation_id",
        existing_type=sa.VARCHAR(length=100),
        nullable=False,
    )

    op.drop_constraint(
        "ck_mpesa_status_check_status_valid",
        "mpesa_transaction_status_checks",
        type_="check",
    )

    op.create_check_constraint(
        "ck_mpesa_status_check_status_valid",
        "mpesa_transaction_status_checks",
        "status IN ('pending', 'succeeded', 'failed', "
        "'rejected', 'timed_out')",
    )
    op.alter_column(
        "mpesa_transaction_status_checks",
        "status",
        existing_type=sa.VARCHAR(length=20),
        server_default=sa.text("'pending'"),
    )
