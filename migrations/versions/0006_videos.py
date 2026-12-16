"""Video render jobs and outputs.

Revision ID: 0006_videos
Revises: 0005_prompt_store
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_videos"
down_revision: str | None = "0005_prompt_store"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "videos",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("quality", sa.String(length=32), nullable=False, server_default="final"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("preview_key", sa.String(length=500), nullable=True),
        sa.Column("final_key", sa.String(length=500), nullable=True),
        sa.Column("thumbnail_key", sa.String(length=500), nullable=True),
        sa.Column("source_key", sa.String(length=500), nullable=True),
        sa.Column("logs_key", sa.String(length=500), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("scene_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_videos_tenant_id", "videos", ["tenant_id"])
    op.create_index("ix_videos_run_id", "videos", ["run_id"])
    op.create_index("ix_videos_article_id", "videos", ["article_id"])
    op.create_index("ix_videos_tenant_run", "videos", ["tenant_id", "run_id"])


def downgrade() -> None:
    op.drop_index("ix_videos_tenant_run", table_name="videos")
    op.drop_index("ix_videos_article_id", table_name="videos")
    op.drop_index("ix_videos_run_id", table_name="videos")
    op.drop_index("ix_videos_tenant_id", table_name="videos")
    op.drop_table("videos")
