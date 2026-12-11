"""Password reset tokens.

Additive only: a new table, nothing existing is changed.
Only a SHA-256 hash of each reset token is stored, never the token itself.

Revision ID: 0004_password_reset_tokens
Revises: 0003_processing_progress
Create Date: 2026-12-11
"""
from alembic import op

revision = "0004_password_reset_tokens"
down_revision = "0003_processing_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_id ON password_reset_tokens (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS password_reset_tokens")
