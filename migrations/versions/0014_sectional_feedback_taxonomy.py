"""Add categories and quote columns to feedback for sectional and categorized editorial feedback.

Revision ID: 0014_sectional_feedback_taxonomy
Revises: 0013_staged_combined_feedback
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_sectional_feedback_taxonomy"
down_revision: str | None = "0013_staged_combined_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "feedback",
        sa.Column("categories", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "feedback",
        sa.Column("quote", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("feedback", "quote")
    op.drop_column("feedback", "categories")
