"""Remember the narration a WordPress publication carries, so updates reuse the upload.

Revision ID: 0017_publication_audio
Revises: 0016_fragment_version_named_sources
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_publication_audio"
down_revision: str | None = "0016_fragment_version_named_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.add_column(
            sa.Column("audio_key", sa.String(length=500), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("audio_media_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("audio_url", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.drop_column("audio_url")
        batch.drop_column("audio_media_id")
        batch.drop_column("audio_key")
