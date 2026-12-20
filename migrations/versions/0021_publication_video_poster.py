"""Remember the video still uploaded as the video's poster, so updates reuse it.

Revision ID: 0021_publication_video_poster
Revises: 0020_figures
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_publication_video_poster"
down_revision: str | None = "0020_figures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.add_column(sa.Column("video_poster_media_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("video_poster_url", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.drop_column("video_poster_url")
        batch.drop_column("video_poster_media_id")
