"""Store decision-model significance weights on feedback.

Revision ID: 0012_feedback_weights
Revises: 0011_fragment_version_index
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_feedback_weights"
down_revision: str | None = "0011_fragment_version_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "feedback",
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
    )
    op.add_column(
        "feedback",
        sa.Column(
            "weight_source", sa.String(length=32), nullable=False, server_default="default"
        ),
    )
    op.add_column(
        "feedback",
        sa.Column("weight_model", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "feedback",
        sa.Column("weight_meta", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("feedback", "weight_meta")
    op.drop_column("feedback", "weight_model")
    op.drop_column("feedback", "weight_source")
    op.drop_column("feedback", "weight")
