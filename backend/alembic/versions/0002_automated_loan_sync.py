"""Add automated loan sync status, sync tracking, and historical audit tables

Revision ID: 0002_automated_loan_sync
Revises: 0001_initial
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_automated_loan_sync"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "BankSyncStatuses",
        sa.Column("sync_status_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("bank_code", sa.String(length=64), nullable=False),
        sa.Column("bank_name", sa.Unicode(length=150), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="idle"),
        sa.Column("last_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_extracted", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("inserted_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("unchanged_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("skipped_invalid_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.UnicodeText(), nullable=True),
        sa.Column("sources_json", sa.UnicodeText(), nullable=True),
        sa.Column("next_scheduled_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sync_status_id"),
        sa.UniqueConstraint("bank_code"),
    )
    op.create_index("ix_BankSyncStatuses_bank_code", "BankSyncStatuses", ["bank_code"])

    op.create_table(
        "LoanProductSyncRecords",
        sa.Column("sync_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("bank_code", sa.String(length=64), nullable=False),
        sa.Column("external_product_id", sa.String(length=120), nullable=False),
        sa.Column("canonical_source_url", sa.String(length=500), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("interest_rate_max", sa.Float(), nullable=True),
        sa.Column("rate_benchmark", sa.Unicode(length=120), nullable=True),
        sa.Column("rate_type", sa.String(length=64), nullable=True),
        sa.Column("published_effective_date", sa.String(length=64), nullable=True),
        sa.Column("strict_db_sync_eligible", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("raw_metadata_json", sa.UnicodeText(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["loan_id"], ["LoanProducts.loan_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("sync_id"),
        sa.UniqueConstraint("loan_id"),
        sa.UniqueConstraint("bank_code", "external_product_id", name="uq_sync_bank_external_product"),
    )
    op.create_index("ix_LoanProductSyncRecords_loan_id", "LoanProductSyncRecords", ["loan_id"])
    op.create_index("ix_LoanProductSyncRecords_bank_code", "LoanProductSyncRecords", ["bank_code"])
    op.create_index("ix_LoanProductSyncRecords_external_product_id", "LoanProductSyncRecords", ["external_product_id"])
    op.create_index("ix_LoanProductSyncRecords_canonical_source_url", "LoanProductSyncRecords", ["canonical_source_url"])

    op.create_table(
        "LoanProductHistories",
        sa.Column("history_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("bank_code", sa.String(length=64), nullable=False),
        sa.Column("external_product_id", sa.String(length=120), nullable=False),
        sa.Column("previous_interest_rate", sa.Float(), nullable=True),
        sa.Column("new_interest_rate", sa.Float(), nullable=True),
        sa.Column("previous_min_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("new_min_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("previous_max_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("new_max_amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("previous_tenure", sa.Integer(), nullable=True),
        sa.Column("new_tenure", sa.Integer(), nullable=True),
        sa.Column("previous_processing_fee", sa.Unicode(length=120), nullable=True),
        sa.Column("new_processing_fee", sa.Unicode(length=120), nullable=True),
        sa.Column("previous_effective_date", sa.String(length=64), nullable=True),
        sa.Column("new_effective_date", sa.String(length=64), nullable=True),
        sa.Column("change_summary", sa.UnicodeText(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["loan_id"], ["LoanProducts.loan_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("history_id"),
    )
    op.create_index("ix_LoanProductHistories_loan_id", "LoanProductHistories", ["loan_id"])
    op.create_index("ix_LoanProductHistories_bank_code", "LoanProductHistories", ["bank_code"])
    op.create_index("ix_loan_product_histories_loan_time", "LoanProductHistories", ["loan_id", "changed_at"])


def downgrade() -> None:
    for table in [
        "LoanProductHistories",
        "LoanProductSyncRecords",
        "BankSyncStatuses",
    ]:
        op.drop_table(table)
