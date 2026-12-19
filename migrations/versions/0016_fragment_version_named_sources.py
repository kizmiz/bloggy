"""Record whether an instruction revision names the decisions it came from.

Early revisions stored every decision the refiner looked at; newer ones store only the
decisions it named. The flag tells the two apart when the history is shown.

Revision ID: 0016_fragment_version_named_sources
Revises: 0015_video_audio_key
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_fragment_version_named_sources"
down_revision: str | None = "0015_video_audio_key"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "prompt_fragment_versions",
        sa.Column("named_sources", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("prompt_fragment_versions", "named_sources")
