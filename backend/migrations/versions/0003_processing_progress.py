"""Processing progress: documents.processing_progress (0-100, nullable).

Additive only. Lets the UI show real embedding progress for large PDFs.

Revision ID: 0003_processing_progress
Revises: 0002_hardening
Create Date: 2026-12-10
"""
from alembic import op

revision = "0003_processing_progress"
down_revision = "0002_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS processing_progress SMALLINT")


def downgrade() -> None:
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS processing_progress")
