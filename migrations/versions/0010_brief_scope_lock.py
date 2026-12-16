"""Lock user-edited brief scopes.

Revision ID: 0010_brief_scope_lock
Revises: 0009_site_scopes
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_brief_scope_lock"
down_revision: str | None = "0009_site_scopes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "research_briefs",
        sa.Column(
            "scopes_locked", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("research_briefs", "scopes_locked")
