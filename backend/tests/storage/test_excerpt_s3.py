import httpx
import pytest

from app.settings import settings
from app.storage.services.excerpt_s3 import ExcerptStorageError, _object_url, put_object


def _configure_s3(monkeypatch: pytest.MonkeyPatch, endpoint: str) -> None:
    monkeypatch.setattr(settings, "excerpt_s3_endpoint", endpoint)
    monkeypatch.setattr(settings, "excerpt_s3_bucket", "openfic-excerpts")
    monkeypatch.setattr(settings, "excerpt_s3_access_key_id", "key")
    monkeypatch.setattr(settings, "excerpt_s3_secret_access_key", "secret")
    monkeypatch.setattr(settings, "excerpt_s3_region", "us-east-1")


def test_object_url_keeps_endpoint_path_and_drops_default_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_s3(monkeypatch, "https://s3.example.com:443/storage/v1/s3")
    url, host, canonical_uri = _object_url("excerpts/abc12345.jpg")
    assert host == "s3.example.com"
    assert canonical_uri == "/storage/v1/s3/openfic-excerpts/excerpts/abc12345.jpg"
    assert url == f"https://{host}{canonical_uri}"


def test_object_url_keeps_a_non_default_port(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_s3(monkeypatch, "http://minio.example:9000")
    url, host, canonical_uri = _object_url("excerpts/abc12345.jpg")
    assert host == "minio.example:9000"
    assert canonical_uri == "/openfic-excerpts/excerpts/abc12345.jpg"
    assert url == f"http://{host}{canonical_uri}"


async def test_request_turns_connection_errors_into_storage_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_s3(monkeypatch, "https://s3.example")

    class RefusingClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "RefusingClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def request(self, *args: object, **kwargs: object) -> None:
            raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "AsyncClient", RefusingClient)
    with pytest.raises(ExcerptStorageError):
        await put_object("excerpts/abc12345.jpg", b"img", "image/jpeg")
