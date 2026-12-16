"""Publication site URL and brief category/tags.

Revision ID: 0009_site_scopes
Revises: 0008_profile_site
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_site_scopes"
down_revision: str | None = "0008_profile_site"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "publications",
        sa.Column("site_url", sa.String(length=500), nullable=False, server_default=""),
    )
    op.add_column(
        "research_briefs",
        sa.Column("category", sa.String(length=120), nullable=False, server_default=""),
    )
    op.add_column(
        "research_briefs",
        sa.Column("tags", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("research_briefs", "tags")
    op.drop_column("research_briefs", "category")
    op.drop_column("publications", "site_url")
