import pytest
from httpx import AsyncClient

from app.settings import settings
from app.storage.services import excerpt_service

URL = "/api/v1/excerpts"


async def _listed_texts(client: AsyncClient, q: str | None = None) -> list[str]:
    response = await client.get(URL, params=None if q is None else {"q": q})
    assert response.status_code == 200
    return [item["text"] for item in response.json()]


def _fields(item: dict) -> tuple[str, str, str, str]:
    return item["text"], item["book_title"], item["author"], item["comment"]


async def test_create_strips_fields_and_lists_newest_first(client: AsyncClient) -> None:
    response = await client.post(
        URL,
        json={"text": "  第一句。 ", "book_title": " 活着 ", "author": " 余华 ", "comment": " 喜欢 "},
    )
    assert response.status_code == 201
    assert _fields(response.json()) == ("第一句。", "活着", "余华", "喜欢")
    second = await client.post(URL, json={"text": "第二句"})
    assert second.status_code == 201
    assert _fields(second.json()) == ("第二句", "", "", "")
    assert await _listed_texts(client) == ["第二句", "第一句。"]


async def test_search_matches_every_field_and_escapes_wildcards(client: AsyncClient) -> None:
    for payload in (
        {"text": "人生就像一场旅行", "book_title": "活着", "author": "余华"},
        {"text": "满分是100%", "comment": "a_b 备注"},
        {"text": "Stay hungry", "author": "Jobs"},
    ):
        assert (await client.post(URL, json=payload)).status_code == 201
    assert await _listed_texts(client, "旅行") == ["人生就像一场旅行"]
    assert await _listed_texts(client, "活着") == ["人生就像一场旅行"]
    assert await _listed_texts(client, "Jobs") == ["Stay hungry"]
    assert await _listed_texts(client, "备注") == ["满分是100%"]
    assert await _listed_texts(client, "%") == ["满分是100%"]
    assert await _listed_texts(client, "_") == ["满分是100%"]
    assert len(await _listed_texts(client, "   ")) == 3


async def test_batch_applies_source_to_every_row_in_order(client: AsyncClient) -> None:
    response = await client.post(
        f"{URL}/batch",
        json={"book_title": "边城", "author": "沈从文", "comment": "渡口", "texts": [" 一 ", "二", "三"]},
    )
    assert response.status_code == 201
    assert [_fields(item) for item in response.json()] == [
        ("一", "边城", "沈从文", "渡口"),
        ("二", "边城", "沈从文", "渡口"),
        ("三", "边城", "沈从文", "渡口"),
    ]
    assert await _listed_texts(client) == ["一", "二", "三"]


@pytest.mark.parametrize(
    "texts",
    [["好句子", "   "], ["好句子", "x" * 8001], [], ["好句子"] * 51],
)
async def test_batch_rejects_whole_request_and_writes_nothing(
    client: AsyncClient, texts: list[str]
) -> None:
    response = await client.post(f"{URL}/batch", json={"book_title": "边城", "texts": texts})
    assert response.status_code == 422
    assert await _listed_texts(client) == []


async def test_update_replaces_fields(client: AsyncClient) -> None:
    created = (
        await client.post(URL, json={"text": "旧", "book_title": "书", "author": "人", "comment": "注"})
    ).json()
    response = await client.put(f"{URL}/{created['id']}", json={"text": " 新 ", "book_title": "新书"})
    assert response.status_code == 200
    updated = response.json()
    assert updated["id"] == created["id"]
    assert _fields(updated) == ("新", "新书", "", "")
    assert updated["updated_at"] != created["updated_at"]
    assert await _listed_texts(client) == ["新"]
    assert (await client.put(f"{URL}/missing", json={"text": "新"})).status_code == 404


async def test_delete_then_second_delete_is_404(client: AsyncClient) -> None:
    excerpt_id = (await client.post(URL, json={"text": "删掉我"})).json()["id"]
    assert (await client.delete(f"{URL}/{excerpt_id}")).status_code == 204
    assert await _listed_texts(client) == []
    assert (await client.delete(f"{URL}/{excerpt_id}")).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "   "},
        {"text": "x" * 8001},
        {"text": "好句子", "book_title": "x" * 201},
        {"text": "好句子", "comment": "x" * 2001},
    ],
)
async def test_create_rejects_invalid_fields(client: AsyncClient, payload: dict) -> None:
    assert (await client.post(URL, json=payload)).status_code == 422
    assert await _listed_texts(client) == []


async def test_image_key_is_stored_and_rejected_when_invalid(client: AsyncClient) -> None:
    response = await client.post(URL, json={"text": "有照片", "image_key": "excerpts/abc12345.jpg"})
    assert response.status_code == 201
    assert response.json()["image_key"] == "excerpts/abc12345.jpg"
    assert (await client.post(URL, json={"text": "坏照片", "image_key": "../secret.jpg"})).status_code == 422


async def test_recognize_reports_missing_s3(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "excerpt_s3_endpoint", "")
    monkeypatch.setattr(settings, "excerpt_s3_bucket", "")
    monkeypatch.setattr(settings, "excerpt_s3_access_key_id", "")
    monkeypatch.setattr(settings, "excerpt_s3_secret_access_key", "")
    response = await client.post(
        f"{URL}/recognize", files={"file": ("page.jpg", b"image-bytes", "image/jpeg")}
    )
    assert response.status_code == 503
    assert await _listed_texts(client) == []


async def test_recognize_returns_model_text_and_photo_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "excerpt_s3_endpoint", "https://s3.example")
    monkeypatch.setattr(settings, "excerpt_s3_bucket", "openfic-excerpts")
    monkeypatch.setattr(settings, "excerpt_s3_access_key_id", "key")
    monkeypatch.setattr(settings, "excerpt_s3_secret_access_key", "secret")
    stored: dict[str, bytes] = {}

    async def fake_put(key: str, body: bytes, content_type: str) -> None:
        assert content_type == "image/jpeg"
        stored[key] = body

    async def fake_transcribe(session, data: bytes, content_type: str) -> str:
        assert data == b"image-bytes"
        return "春风又绿江南岸"

    monkeypatch.setattr(excerpt_service, "put_object", fake_put)
    monkeypatch.setattr(excerpt_service, "_transcribe", fake_transcribe)
    response = await client.post(
        f"{URL}/recognize", files={"file": ("page.jpg", b"image-bytes", "image/jpeg")}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "春风又绿江南岸"
    assert body["image_key"] in stored
    assert stored[body["image_key"]] == b"image-bytes"


async def test_create_accepts_text_at_limit_after_strip(client: AsyncClient) -> None:
    response = await client.post(URL, json={"text": f"  {'x' * 8000}  "})
    assert response.status_code == 201
    assert response.json()["text"] == "x" * 8000
