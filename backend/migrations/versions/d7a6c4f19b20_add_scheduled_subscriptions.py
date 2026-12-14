"""add scheduled subscriptions

Revision ID: d7a6c4f19b20
Revises: 1703422326e2
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7a6c4f19b20"
down_revision: Union[str, Sequence[str], None] = "1703422326e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_subscriptions_status_valid",
        "subscriptions",
        type_="check",
    )

    op.create_check_constraint(
        "ck_subscriptions_status_valid",
        "subscriptions",
        "status IN ('trialing', 'active', 'past_due', "
        "'scheduled', 'cancelled', 'expired')",
    )

    op.create_index(
        "uq_subscriptions_one_scheduled_per_org",
        "subscriptions",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'scheduled' AND ended_at IS NULL"
        ),
    )


def downgrade() -> None:
    connection = op.get_bind()

    scheduled_count = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM subscriptions "
            "WHERE status = 'scheduled'"
        )
    ).scalar_one()

    if scheduled_count:
        raise RuntimeError(
            "Cannot downgrade while scheduled subscriptions exist. "
            "Resolve scheduled subscriptions first."
        )

    op.drop_index(
        "uq_subscriptions_one_scheduled_per_org",
        table_name="subscriptions",
    )

    op.drop_constraint(
        "ck_subscriptions_status_valid",
        "subscriptions",
        type_="check",
    )

    op.create_check_constraint(
        "ck_subscriptions_status_valid",
        "subscriptions",
        "status IN ('trialing', 'active', 'past_due', "
        "'scheduled', 'cancelled', 'expired')",
    )