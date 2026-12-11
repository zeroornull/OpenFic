import base64
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from langchain_core.messages import HumanMessage
from loguru import logger
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.background.llm.resolver import BackgroundModelUnavailableError, resolve_background_llm
from app.core.errors import NotFoundError
from app.core.ids import generate_id
from app.models.clients import LLMClient
from app.storage.models.excerpt import Excerpt
from app.storage.services.excerpt_s3 import (
    ExcerptStorageError,
    ExcerptStorageUnavailable,
    delete_object,
    put_object,
    storage_ready,
)

_IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
_TRANSCRIBE_PROMPT = (
    "把图片中的正文按阅读顺序原样抄写。保留标点和换行。"
    "不要加说明。如果没有可辨认的文字，只返回空字符串。"
)


async def list_excerpts(session: AsyncSession, query: str = "") -> list[Excerpt]:
    statement = select(Excerpt).order_by(col(Excerpt.created_at).desc(), col(Excerpt.id).desc())
    if query:
        statement = statement.where(
            or_(
                *(
                    col(field).icontains(query, autoescape=True)
                    for field in (Excerpt.text, Excerpt.book_title, Excerpt.author, Excerpt.comment)
                )
            )
        )
    return list((await session.execute(statement)).scalars().all())


async def get_excerpt(session: AsyncSession, excerpt_id: str) -> Excerpt:
    excerpt = await session.get(Excerpt, excerpt_id)
    if excerpt is None:
        raise NotFoundError(f"摘抄不存在: {excerpt_id}")
    return excerpt


async def create_excerpts(
    session: AsyncSession,
    *,
    texts: list[str],
    book_title: str,
    author: str,
    comment: str,
    image_key: str = "",
) -> list[Excerpt]:
    now = datetime.now(UTC)
    # Newest-first lists show a batch in the order its texts were given.
    excerpts = [
        Excerpt(
            text=text,
            book_title=book_title,
            author=author,
            comment=comment,
            image_key=image_key,
            created_at=now - timedelta(microseconds=index),
            updated_at=now,
        )
        for index, text in enumerate(texts)
    ]
    session.add_all(excerpts)
    await session.flush()
    return excerpts


async def update_excerpt(
    session: AsyncSession,
    excerpt_id: str,
    *,
    text: str,
    book_title: str,
    author: str,
    comment: str,
    image_key: str = "",
) -> Excerpt:
    excerpt = await get_excerpt(session, excerpt_id)
    excerpt.text = text
    excerpt.book_title = book_title
    excerpt.author = author
    excerpt.comment = comment
    excerpt.image_key = image_key
    excerpt.updated_at = datetime.now(UTC)
    session.add(excerpt)
    await session.flush()
    return excerpt


async def delete_excerpt(session: AsyncSession, excerpt_id: str) -> None:
    excerpt = await get_excerpt(session, excerpt_id)
    image_key = excerpt.image_key
    await session.delete(excerpt)
    await session.flush()
    if not image_key:
        return
    remaining = await session.scalar(
        select(func.count()).select_from(Excerpt).where(col(Excerpt.image_key) == image_key)
    )
    if not remaining:
        await delete_object(image_key)


def image_extension(content_type: str) -> str | None:
    return _IMAGE_TYPES.get(content_type.split(";", 1)[0].strip().lower())


async def recognize_photo(session: AsyncSession, data: bytes, content_type: str) -> tuple[str, str]:
    if not storage_ready():
        raise ExcerptStorageUnavailable("摘抄照片的 S3 还没配置")
    extension = image_extension(content_type)
    if extension is None:
        raise ExcerptStorageError("只接受 jpg、png、webp 或 gif")
    image_key = f"excerpts/{generate_id()}.{extension}"
    await put_object(image_key, data, content_type.split(";", 1)[0])
    return image_key, await _transcribe(session, data, content_type)


async def _transcribe(session: AsyncSession, data: bytes, content_type: str) -> str:
    try:
        resolved = await resolve_background_llm(session, model_policy="default_model")
    except BackgroundModelUnavailableError:
        logger.warning("摘抄识图没有可用的默认模型")
        return ""
    client = LLMClient(replace(resolved.client.config, temperature=0, max_tokens=4096))
    media_type = content_type.split(";", 1)[0]
    encoded = base64.b64encode(data).decode()
    try:
        response = await client.complete_messages(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": _TRANSCRIBE_PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{media_type};base64,{encoded}"},
                        },
                    ]
                )
            ]
        )
    except Exception:
        logger.exception("摘抄识图失败")
        return ""
    return response.content.strip()
