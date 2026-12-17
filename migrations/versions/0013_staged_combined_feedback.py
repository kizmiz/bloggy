"""Add stage and related_run_ids columns to feedback for two-stage and combined research feedback.

Revision ID: 0013_staged_combined_feedback
Revises: 0012_feedback_weights
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_staged_combined_feedback"
down_revision: str | None = "0012_feedback_weights"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "feedback",
        sa.Column("stage", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "feedback",
        sa.Column("related_run_ids", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("feedback", "related_run_ids")
    op.drop_column("feedback", "stage")
