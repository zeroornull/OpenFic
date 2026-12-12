"""Add excerpts.

Revision ID: excerpt_tables
Revises: 1031
"""

from alembic import op
import sqlalchemy as sa

revision = "excerpt_tables"
down_revision = "1031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "excerpts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("book_title", sa.String(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("comment", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_excerpts_created_at", "excerpts", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_excerpts_created_at", table_name="excerpts")
    op.drop_table("excerpts")
