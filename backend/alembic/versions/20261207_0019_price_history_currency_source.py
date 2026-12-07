"""price_history: quote currency and source

Revision ID: 20261207_0019
Revises: 20261206_0018
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "20261207_0019"
down_revision = "20261206_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("price_history", sa.Column("currency", sa.String(length=3), nullable=True))
    op.add_column("price_history", sa.Column("source", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("price_history", "source")
    op.drop_column("price_history", "currency")
