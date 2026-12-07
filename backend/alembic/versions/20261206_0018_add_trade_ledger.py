"""Add the trade ledger: investment_accounts and trade_events (#155)

Revision ID: 20261206_0018
Revises: 20261123_0017
Create Date: 2026-12-06

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20261206_0018"
down_revision = "20261123_0017"
branch_labels = None
depends_on = None

ACCOUNT_TYPES = "'tfsa', 'rrsp', 'fhsa', 'resp', 'rrif', 'lira', 'non_registered'"
EVENT_TYPES = "'BUY', 'SELL', 'DIV', 'FEE', 'TRANSFER_IN', 'TRANSFER_OUT', 'SPLIT', 'DEPOSIT', 'WITHDRAW'"


def upgrade() -> None:
    """Create the investment account and trade event tables."""
    op.create_table(
        "investment_accounts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("broker", sa.String(50), nullable=False),
        sa.Column("account_type", sa.String(20), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("label", name="uq_investment_accounts_label"),
        sa.CheckConstraint(f"account_type IN ({ACCOUNT_TYPES})", name="ck_investment_accounts_account_type"),
    )

    op.create_table(
        "trade_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("investment_accounts.id"), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("settlement_date", sa.Date(), nullable=True),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), nullable=True),
        sa.Column("quantity", sa.Numeric(28, 12), nullable=True),
        sa.Column("price", sa.Numeric(28, 12), nullable=True),
        sa.Column("amount", sa.Numeric(20, 6), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("fees", sa.Numeric(20, 6), server_default="0", nullable=False),
        sa.Column("fx_rate_to_cad", sa.Numeric(18, 8), nullable=True),
        sa.Column("transfer_id", sa.String(64), nullable=True),
        sa.Column("source", sa.String(20), server_default="manual", nullable=False),
        sa.Column("source_ref", sa.String(128), nullable=True),
        sa.Column("import_batch_id", sa.String(36), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"type IN ({EVENT_TYPES})", name="ck_trade_events_type"),
        sa.CheckConstraint("account_id IS NOT NULL OR type = 'SPLIT'", name="ck_trade_events_account"),
    )
    op.create_index("ix_trade_events_account_id", "trade_events", ["account_id"])
    op.create_index("ix_trade_events_date", "trade_events", ["date"])
    op.create_index("ix_trade_events_asset_id", "trade_events", ["asset_id"])
    op.create_index("ix_trade_events_transfer_id", "trade_events", ["transfer_id"])
    op.create_index("ix_trade_events_import_batch_id", "trade_events", ["import_batch_id"])
    op.create_index(
        "uq_trade_events_source_ref",
        "trade_events",
        ["source", "source_ref"],
        unique=True,
        postgresql_where=sa.text("source_ref IS NOT NULL"),
    )


def downgrade() -> None:
    """Drop the trade ledger tables."""
    op.drop_index("uq_trade_events_source_ref", table_name="trade_events")
    op.drop_index("ix_trade_events_import_batch_id", table_name="trade_events")
    op.drop_index("ix_trade_events_transfer_id", table_name="trade_events")
    op.drop_index("ix_trade_events_asset_id", table_name="trade_events")
    op.drop_index("ix_trade_events_date", table_name="trade_events")
    op.drop_index("ix_trade_events_account_id", table_name="trade_events")
    op.drop_table("trade_events")
    op.drop_table("investment_accounts")
