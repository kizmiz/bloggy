"""Remember the article's updated_at at publish time, so staleness can be reported.

Revision ID: 0018_publication_article_updated_at
Revises: 0017_publication_audio
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_publication_article_updated_at"
down_revision: str | None = "0017_publication_audio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.add_column(sa.Column("article_updated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("publications") as batch:
        batch.drop_column("article_updated_at")
