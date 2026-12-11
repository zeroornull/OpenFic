from datetime import datetime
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
    get_object,
)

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
    image_key: str
    text: str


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
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File()],
) -> ExcerptRecognition:
    content_type = file.content_type or ""
    if excerpt_service.image_extension(content_type) is None:
        raise HTTPException(status_code=415, detail="只接受 jpg、png、webp 或 gif")
    data = await file.read(_MAX_PHOTO_BYTES + 1)
    if len(data) > _MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="照片不能超过 8MB")
    try:
        image_key, text = await excerpt_service.recognize_photo(session, data, content_type)
    except ExcerptStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ExcerptStorageError as exc:
        raise HTTPException(status_code=502, detail="照片没有存上，请再试") from exc
    return ExcerptRecognition(image_key=image_key, text=text)


@router.get("/excerpts/{excerpt_id}/image")
async def excerpt_image(
    excerpt_id: str, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    try:
        excerpt = await excerpt_service.get_excerpt(session, excerpt_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not excerpt.image_key:
        raise HTTPException(status_code=404, detail="这句摘抄没有照片")
    try:
        stored = await get_object(excerpt.image_key)
    except (ExcerptStorageUnavailable, ExcerptStorageError) as exc:
        raise HTTPException(status_code=404, detail="照片读不出来") from exc
    return Response(content=stored.body, media_type=stored.media_type)


@router.delete("/excerpts/{excerpt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_excerpt(
    excerpt_id: str, session: Annotated[AsyncSession, Depends(get_session)]
) -> None:
    try:
        await excerpt_service.delete_excerpt(session, excerpt_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
