"""Add audio_key to videos so renders remember their synced narration track.

Revision ID: 0015_video_audio_key
Revises: 0014_sectional_feedback_taxonomy
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_video_audio_key"
down_revision: str | None = "0014_sectional_feedback_taxonomy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "videos",
        sa.Column("audio_key", sa.String(length=500), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("videos", "audio_key")
