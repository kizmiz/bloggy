"""Audio narration, publishing, performance loop and Telegram links.

Revision ID: 0007_integrations
Revises: 0006_videos
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_integrations"
down_revision: str | None = "0006_videos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audio_tracks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="elevenlabs"),
        sa.Column("voice", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("format", sa.String(length=16), nullable=False, server_default="mp3"),
        sa.Column("script", sa.Text(), nullable=False, server_default=""),
        sa.Column("audio_key", sa.String(length=500), nullable=True),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audio_tracks_tenant_id", "audio_tracks", ["tenant_id"])
    op.create_index("ix_audio_tracks_run_id", "audio_tracks", ["run_id"])
    op.create_index("ix_audio_tracks_article_id", "audio_tracks", ["article_id"])
    op.create_index("ix_audio_tenant_run", "audio_tracks", ["tenant_id", "run_id"])

    op.create_table(
        "publications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("target", sa.String(length=32), nullable=False, server_default="wordpress"),
        sa.Column("mode", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("wp_post_id", sa.Integer(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_publications_tenant_id", "publications", ["tenant_id"])
    op.create_index("ix_publications_run_id", "publications", ["run_id"])
    op.create_index("ix_publications_article_id", "publications", ["article_id"])
    op.create_index("ix_publications_tenant_run", "publications", ["tenant_id", "run_id"])

    op.create_table(
        "performance_metrics",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("clicks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("impressions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("avg_position", sa.Float(), nullable=True),
        sa.Column("raw", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_performance_metrics_tenant_id", "performance_metrics", ["tenant_id"])
    op.create_index("ix_performance_metrics_run_id", "performance_metrics", ["run_id"])
    op.create_index("ix_metrics_tenant_run", "performance_metrics", ["tenant_id", "run_id"])

    op.create_table(
        "edit_proposals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="proposed"),
        sa.Column("headline", sa.Text(), nullable=False, server_default=""),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_markdown", sa.Text(), nullable=False, server_default=""),
        sa.Column("applied_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_edit_proposals_tenant_id", "edit_proposals", ["tenant_id"])
    op.create_index("ix_edit_proposals_run_id", "edit_proposals", ["run_id"])
    op.create_index("ix_proposals_tenant_run", "edit_proposals", ["tenant_id", "run_id"])

    op.create_table(
        "channel_links",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False, server_default="telegram"),
        sa.Column("chat_id", sa.String(length=100), nullable=True),
        sa.Column("username", sa.String(length=200), nullable=True),
        sa.Column("pairing_code", sa.String(length=64), nullable=True),
        sa.Column("code_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_channel_links_tenant_id", "channel_links", ["tenant_id"])
    op.create_index("ix_channels_tenant", "channel_links", ["tenant_id", "channel"])


def downgrade() -> None:
    for table, indexes in (
        ("channel_links", ["ix_channels_tenant", "ix_channel_links_tenant_id"]),
        (
            "edit_proposals",
            ["ix_proposals_tenant_run", "ix_edit_proposals_run_id", "ix_edit_proposals_tenant_id"],
        ),
        (
            "performance_metrics",
            ["ix_metrics_tenant_run", "ix_performance_metrics_run_id", "ix_performance_metrics_tenant_id"],
        ),
        (
            "publications",
            ["ix_publications_tenant_run", "ix_publications_article_id", "ix_publications_run_id", "ix_publications_tenant_id"],
        ),
        (
            "audio_tracks",
            ["ix_audio_tenant_run", "ix_audio_tracks_article_id", "ix_audio_tracks_run_id", "ix_audio_tracks_tenant_id"],
        ),
    ):
        for index in indexes:
            op.drop_index(index, table_name=table)
        op.drop_table(table)
