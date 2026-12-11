"""Add the stored photo key to excerpts.

Revision ID: 1033
Revises: 1032
"""

from alembic import op
import sqlalchemy as sa

revision = "1033"
down_revision = "1032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "excerpts",
        sa.Column("image_key", sa.String(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("excerpts", "image_key")
