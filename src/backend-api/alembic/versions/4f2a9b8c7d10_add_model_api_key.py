"""add model api key storage

Revision ID: 4f2a9b8c7d10
Revises: dd5ac2a49170
Create Date: 2026-05-09 22:40:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "4f2a9b8c7d10"
down_revision: str | None = "dd5ac2a49170"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "model_configs",
        sa.Column("api_key_encrypted", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("model_configs", "api_key_encrypted")

