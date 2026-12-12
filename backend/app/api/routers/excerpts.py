from datetime import datetime
import re
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.storage.database import get_session
from app.storage.models.excerpt import Excerpt
from app.storage.services import excerpt_service
from app.storage.services.excerpt_s3 import (
    ExcerptStorageError,
    ExcerptStorageUnavailable,
    delete_object,
    get_object,
)
from app.storage.services.excerpt_service import ExcerptRecognitionError

router = APIRouter(tags=["excerpts"])

ExcerptText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
BookField = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
ImageKey = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=200,
        pattern=r"^(excerpts/[A-Za-z0-9_-]{8,32}\.(?:jpg|jpeg|png|webp|gif))?$",
    ),
]
_MAX_PHOTO_BYTES = 8 * 1024 * 1024
_PHOTO_KEY_RE = re.compile(r"^excerpts/[A-Za-z0-9_-]{8,32}\.(?:jpg|jpeg|png|webp|gif)$")
_PHOTO_CACHE = "private, max-age=31536000, immutable"


class ExcerptSource(BaseModel):
    book_title: BookField = ""
    author: BookField = ""
    comment: Comment = ""
    image_key: ImageKey = ""


class ExcerptInput(ExcerptSource):
    text: ExcerptText


class ExcerptBatchInput(ExcerptSource):
    texts: list[ExcerptText] = Field(min_length=1, max_length=50)


class ExcerptResponse(ExcerptInput):
    id: str
    created_at: datetime
    updated_at: datetime


class ExcerptRecognition(BaseModel):
    text: str


class ExcerptPhoto(BaseModel):
    image_key: str


async def _read_photo(file: UploadFile) -> tuple[bytes, str]:
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if excerpt_service.image_extension(content_type) is None:
        raise HTTPException(status_code=415, detail="只接受 jpg、png、webp 或 gif")
    data = await file.read(_MAX_PHOTO_BYTES + 1)
    if len(data) > _MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="照片不能超过 8MB")
    if not data:
        raise HTTPException(status_code=415, detail="只接受 jpg、png、webp 或 gif")
    return data, content_type


def _require_photo_key(image_key: str) -> str:
    if not _PHOTO_KEY_RE.fullmatch(image_key):
        raise HTTPException(status_code=404, detail="照片读不出来")
    return image_key


@router.get("/excerpts", response_model=list[ExcerptResponse])
async def list_excerpts(
    session: Annotated[AsyncSession, Depends(get_session)], q: str = ""
) -> list[Excerpt]:
    return await excerpt_service.list_excerpts(session, q.strip())


@router.post("/excerpts", response_model=ExcerptResponse, status_code=201)
async def create_excerpt(
    data: ExcerptInput, session: Annotated[AsyncSession, Depends(get_session)]
) -> Excerpt:
    [excerpt] = await excerpt_service.create_excerpts(session, texts=[data.text], **data.model_dump(exclude={"text"}))
    return excerpt


@router.post("/excerpts/batch", response_model=list[ExcerptResponse], status_code=201)
async def create_excerpts(
    data: ExcerptBatchInput, session: Annotated[AsyncSession, Depends(get_session)]
) -> list[Excerpt]:
    return await excerpt_service.create_excerpts(session, **data.model_dump())


@router.put("/excerpts/{excerpt_id}", response_model=ExcerptResponse)
async def update_excerpt(
    excerpt_id: str, data: ExcerptInput, session: Annotated[AsyncSession, Depends(get_session)]
) -> Excerpt:
    try:
        return await excerpt_service.update_excerpt(session, excerpt_id, **data.model_dump())
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/excerpts/recognize", response_model=ExcerptRecognition)
async def recognize_excerpt(
    file: Annotated[UploadFile, File()],
) -> ExcerptRecognition:
    data, content_type = await _read_photo(file)
    try:
        text = await excerpt_service.recognize_photo(data, content_type)
    except ExcerptRecognitionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ExcerptRecognition(text=text)


@router.post("/excerpts/photos", response_model=ExcerptPhoto, status_code=201)
async def store_excerpt_photo(file: Annotated[UploadFile, File()]) -> ExcerptPhoto:
    data, content_type = await _read_photo(file)
    try:
        image_key = await excerpt_service.store_photo(data, content_type)
    except ExcerptStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ExcerptStorageError as exc:
        raise HTTPException(status_code=502, detail="照片没有存上，请再试") from exc
    return ExcerptPhoto(image_key=image_key)


@router.get("/excerpts/images/{image_key:path}")
async def excerpt_image(
    image_key: str, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    image_key = _require_photo_key(image_key)
    referenced = await excerpt_service.photo_is_referenced(session, image_key)
    await session.commit()
    if not referenced:
        raise HTTPException(status_code=404, detail="照片读不出来")
    try:
        stored = await get_object(image_key)
    except (ExcerptStorageUnavailable, ExcerptStorageError) as exc:
        raise HTTPException(status_code=404, detail="照片读不出来") from exc
    return Response(
        content=stored.body,
        media_type=stored.media_type,
        headers={"Cache-Control": _PHOTO_CACHE},
    )


@router.delete("/excerpts/images/{image_key:path}", status_code=status.HTTP_204_NO_CONTENT)
async def discard_excerpt_photo(
    image_key: str,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Drop a photo that no saved excerpt uses, such as one left by a failed save."""
    image_key = _require_photo_key(image_key)
    referenced = await excerpt_service.photo_is_referenced(session, image_key)
    await session.commit()
    if not referenced:
        await delete_object(image_key)


@router.delete("/excerpts/{excerpt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_excerpt(
    excerpt_id: str, session: Annotated[AsyncSession, Depends(get_session)]
) -> None:
    try:
        image_key = await excerpt_service.delete_excerpt(session, excerpt_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    if image_key:
        await delete_object(image_key)
