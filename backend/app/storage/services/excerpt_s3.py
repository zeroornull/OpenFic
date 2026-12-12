"""Store excerpt photos on an S3-compatible endpoint."""

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import hmac
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from app.settings import settings

_EMPTY_PAYLOAD_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class ExcerptStorageUnavailable(RuntimeError):
    """S3 settings are incomplete, so a photo cannot be stored."""


class ExcerptStorageError(RuntimeError):
    """The S3 endpoint rejected or failed a photo request."""


@dataclass(frozen=True)
class StoredObject:
    body: bytes
    media_type: str


def storage_ready() -> bool:
    return bool(
        settings.excerpt_s3_endpoint.strip()
        and settings.excerpt_s3_bucket.strip()
        and settings.excerpt_s3_access_key_id.strip()
        and settings.excerpt_s3_secret_access_key.strip()
    )


def _require_ready() -> None:
    if not storage_ready():
        raise ExcerptStorageUnavailable("摘抄照片的 S3 还没配置")


def _object_url(key: str) -> tuple[str, str, str]:
    """Return the request URL, signed host, and canonical path for one object.

    The signed host omits the default port, and the canonical path includes any
    path prefix on the endpoint. Those are the values the HTTP client sends.
    """
    endpoint = settings.excerpt_s3_endpoint.strip().rstrip("/")
    parts = urlsplit(endpoint)
    scheme = parts.scheme or "https"
    host = parts.hostname or ""
    port = parts.port
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        host = f"{host}:{port}"
    prefix = parts.path.rstrip("/")
    bucket = quote(settings.excerpt_s3_bucket.strip(), safe="")
    object_key = quote(key, safe="/")
    canonical_uri = f"{prefix}/{bucket}/{object_key}" if prefix else f"/{bucket}/{object_key}"
    return urlunsplit((scheme, host, canonical_uri, "", "")), host, canonical_uri


def _signature(secret: str, date: str, region: str, string_to_sign: str) -> str:
    def sign(key: bytes, message: str) -> bytes:
        return hmac.new(key, message.encode(), hashlib.sha256).digest()

    signing_key = sign(sign(sign(sign(f"AWS4{secret}".encode(), date), region), "s3"), "aws4_request")
    return hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()


def _signed_headers(
    *,
    method: str,
    host: str,
    canonical_uri: str,
    payload: bytes,
    content_type: str | None,
    now: datetime,
) -> dict[str, str]:
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    payload_hash = hashlib.sha256(payload).hexdigest() if payload else _EMPTY_PAYLOAD_HASH
    header_values = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        header_values["content-type"] = content_type
    signed_names = sorted(header_values)
    canonical_headers = "".join(f"{name}:{header_values[name]}\n" for name in signed_names)
    canonical_request = "\n".join(
        (
            method,
            canonical_uri,
            "",
            canonical_headers,
            ";".join(signed_names),
            payload_hash,
        )
    )
    scope = f"{amz_date[:8]}/{settings.excerpt_s3_region.strip() or 'us-east-1'}/s3/aws4_request"
    string_to_sign = "\n".join(
        (
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        )
    )
    signature = _signature(
        settings.excerpt_s3_secret_access_key.strip(),
        amz_date[:8],
        settings.excerpt_s3_region.strip() or "us-east-1",
        string_to_sign,
    )
    headers = {
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": (
            "AWS4-HMAC-SHA256 "
            f"Credential={settings.excerpt_s3_access_key_id.strip()}/{scope}, "
            f"SignedHeaders={';'.join(signed_names)}, "
            f"Signature={signature}"
        ),
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


async def _request(method: str, key: str, payload: bytes = b"", content_type: str | None = None) -> httpx.Response:
    _require_ready()
    url, host, canonical_uri = _object_url(key)
    headers = _signed_headers(
        method=method,
        host=host,
        canonical_uri=canonical_uri,
        payload=payload,
        content_type=content_type,
        now=datetime.now(UTC),
    )
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            response = await client.request(method, url, content=payload or None, headers=headers)
    except httpx.HTTPError as exc:
        raise ExcerptStorageError(f"S3 {method} failed") from exc
    if response.status_code >= 400:
        raise ExcerptStorageError(f"S3 {method} failed: {response.status_code}")
    return response


async def put_object(key: str, body: bytes, content_type: str) -> None:
    await _request("PUT", key, body, content_type)


async def get_object(key: str) -> StoredObject:
    response = await _request("GET", key)
    media_type = response.headers.get("content-type", "application/octet-stream").split(";", 1)[0]
    return StoredObject(body=response.content, media_type=media_type or "application/octet-stream")


async def delete_object(key: str) -> None:
    if not storage_ready() or not key:
        return
    try:
        await _request("DELETE", key)
    except ExcerptStorageError:
        return
