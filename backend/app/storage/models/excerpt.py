from datetime import UTC, datetime

from sqlmodel import Field, SQLModel

from app.core.ids import generate_id


class Excerpt(SQLModel, table=True):
    __tablename__ = "excerpts"

    id: str = Field(default_factory=generate_id, primary_key=True)
    text: str
    book_title: str = ""
    author: str = ""
    comment: str = ""
    image_key: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
