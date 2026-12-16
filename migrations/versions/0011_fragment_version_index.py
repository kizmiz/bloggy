"""Index prompt fragment versions by fragment id.

Revision ID: 0011_fragment_version_index
Revises: 0010_brief_scope_lock
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011_fragment_version_index"
down_revision: str | None = "0010_brief_scope_lock"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_prompt_fragment_versions_fragment_id",
        "prompt_fragment_versions",
        ["fragment_id"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_prompt_fragment_versions_fragment_id",
        table_name="prompt_fragment_versions",
        if_exists=True,
    )
