"""Remember the video a WordPress publication carries, so updates reuse the upload.

Revision ID: 0019_publication_video
Revises: 0018_publication_article_updated_at
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_publication_video"
down_revision: str | None = "0018_publication_article_updated_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.add_column(
            sa.Column("video_key", sa.String(length=500), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("video_media_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("video_url", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.drop_column("video_url")
        batch.drop_column("video_media_id")
        batch.drop_column("video_key")
