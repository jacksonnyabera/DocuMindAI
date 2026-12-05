
"""Seed the default Free subscription plan."""

from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa


revision: str = "a91c4f72d830"
down_revision: Union[str, Sequence[str], None] = "68005a395247"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


FREE_PLAN_ID = uuid.UUID("a91c4f72-d830-4a91-bc4f-72d830a91c4f")


def upgrade() -> None:
    subscription_plans = sa.table(
        "subscription_plans",
        sa.column("id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
        sa.column("currency", sa.String()),
        sa.column("monthly_price_amount", sa.BigInteger()),
        sa.column("annual_price_amount", sa.BigInteger()),
        sa.column("max_documents", sa.Integer()),
        sa.column("max_storage_bytes", sa.BigInteger()),
        sa.column("monthly_ai_queries", sa.Integer()),
        sa.column("monthly_pages_processed", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
    )

    op.bulk_insert(
        subscription_plans,
        [
            {
                "id": FREE_PLAN_ID,
                "name": "Free",
                "slug": "free",
                "currency": "KES",
                "monthly_price_amount": 0,
                "annual_price_amount": 0,
                "max_documents": 50,
                "max_storage_bytes": 500 * 1024 * 1024,
                "monthly_ai_queries": 100,
                "monthly_pages_processed": 500,
                "is_active": True,
            }
        ],
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM subscription_plans WHERE slug = 'free'"
        )
    )
