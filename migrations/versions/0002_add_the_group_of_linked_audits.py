"""add the group of linked audits

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("audits", sa.Column("group_id", sa.String(), nullable=True))
    op.create_index("ix_audits_group_id", "audits", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_audits_group_id", table_name="audits")
    op.drop_column("audits", "group_id")
