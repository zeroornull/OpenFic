"""Add the stored photo key to excerpts.

Revision ID: excerpt_image_key
Revises: excerpt_tables
"""

from alembic import op
import sqlalchemy as sa

revision = "excerpt_image_key"
down_revision = "excerpt_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "excerpts",
        sa.Column("image_key", sa.String(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("excerpts", "image_key")
