"""Articles metadata, versions, feedback and the prompt store.

Revision ID: 0005_prompt_store
Revises: 0004_run_deletion
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_prompt_store"
down_revision: str | None = "0004_run_deletion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("agent_usage", sa.JSON(), nullable=False, server_default="{}"))

    op.add_column(
        "articles",
        sa.Column("category", sa.String(length=120), nullable=False, server_default=""),
    )
    op.add_column("articles", sa.Column("tags", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column(
        "articles", sa.Column("storyboard", sa.JSON(), nullable=False, server_default="{}")
    )
    op.add_column(
        "articles", sa.Column("seo_review", sa.JSON(), nullable=False, server_default="{}")
    )
    op.add_column("articles", sa.Column("blocks", sa.JSON(), nullable=False, server_default="[]"))

    op.create_table(
        "article_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("markdown", sa.Text(), nullable=False, server_default=""),
        sa.Column("author", sa.String(length=32), nullable=False, server_default="drafter"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "run_id", "version", name="uq_versions_tenant_run_ver"),
    )
    op.create_index("ix_article_versions_tenant_id", "article_versions", ["tenant_id"])
    op.create_index("ix_article_versions_run_id", "article_versions", ["run_id"])
    op.create_index("ix_versions_tenant_run", "article_versions", ["tenant_id", "run_id"])

    op.create_table(
        "feedback",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=100), nullable=True),
        sa.Column("verdict", sa.String(length=32), nullable=False, server_default="note"),
        sa.Column("reasons", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_feedback_tenant_id", "feedback", ["tenant_id"])
    op.create_index("ix_feedback_run_id", "feedback", ["run_id"])
    op.create_index("ix_feedback_tenant_run", "feedback", ["tenant_id", "run_id"])

    op.create_table(
        "prompt_fragments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("scope_type", sa.String(length=32), nullable=False, server_default="global"),
        sa.Column("scope_value", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("agent_role", sa.String(length=32), nullable=False, server_default="drafter"),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_prompt_fragments_tenant_id", "prompt_fragments", ["tenant_id"])
    op.create_index("ix_fragments_tenant_role", "prompt_fragments", ["tenant_id", "agent_role"])

    op.create_table(
        "prompt_fragment_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("fragment_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("provenance", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_prompt_fragment_versions_tenant_id", "prompt_fragment_versions", ["tenant_id"]
    )
    op.create_index(
        "ix_fragment_versions_tenant_fragment",
        "prompt_fragment_versions",
        ["tenant_id", "fragment_id"],
    )

    op.create_table(
        "prompt_commits",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("snapshot", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("tag", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_prompt_commits_tenant_id", "prompt_commits", ["tenant_id"])
    op.create_index("ix_commits_tenant", "prompt_commits", ["tenant_id", "id"])


def downgrade() -> None:
    op.drop_table("prompt_commits")
    op.drop_table("prompt_fragment_versions")
    op.drop_table("prompt_fragments")
    op.drop_table("feedback")
    op.drop_table("article_versions")
    op.drop_column("articles", "blocks")
    op.drop_column("articles", "seo_review")
    op.drop_column("articles", "storyboard")
    op.drop_column("articles", "tags")
    op.drop_column("articles", "category")
    op.drop_column("runs", "agent_usage")
