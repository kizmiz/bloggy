"""Figures: images the drafter asks for, made by an image model or drawn with Manim.

Revision ID: 0020_figures
Revises: 0019_publication_video
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_figures"
down_revision: str | None = "0019_publication_video"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "figures",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("engine", sa.String(length=16), nullable=False, server_default="image"),
        sa.Column("alt", sa.Text(), nullable=False, server_default=""),
        sa.Column("caption", sa.Text(), nullable=False, server_default=""),
        sa.Column("prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("aspect_ratio", sa.String(length=16), nullable=False, server_default="16:9"),
        sa.Column("scene", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("asset_key", sa.String(length=500), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("wp_site", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("wp_asset_key", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("wp_media_id", sa.Integer(), nullable=True),
        sa.Column("wp_url", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "run_id", "key", name="uq_figures_tenant_run_key"),
    )
    op.create_index("ix_figures_tenant_id", "figures", ["tenant_id"])
    op.create_index("ix_figures_run_id", "figures", ["run_id"])
    op.create_index("ix_figures_tenant_run", "figures", ["tenant_id", "run_id"])


def downgrade() -> None:
    op.drop_index("ix_figures_tenant_run", table_name="figures")
    op.drop_index("ix_figures_run_id", table_name="figures")
    op.drop_index("ix_figures_tenant_id", table_name="figures")
    op.drop_table("figures")
