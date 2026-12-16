"""Profile blog website and publisher.

Revision ID: 0008_profile_site
Revises: 0007_integrations
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_profile_site"
down_revision: str | None = "0007_integrations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column("website", sa.String(length=500), nullable=False, server_default=""),
    )
    op.add_column(
        "profiles",
        sa.Column("publisher", sa.String(length=100), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("profiles", "publisher")
    op.drop_column("profiles", "website")
