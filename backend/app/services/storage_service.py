"""Permanent Private Object Storage Abstraction (Phase 9).

Supports:
1. S3-compatible private object storage (AWS S3, Cloudflare R2, Neon Object Storage, MinIO)
   implemented with pure stdlib AWS Signature V4 + httpx (zero heavy boto3 dependency).
2. Vercel Blob private/proxied object storage (`BLOB_READ_WRITE_TOKEN`).
3. Local filesystem fallback (strictly sandboxed inside UPLOAD_DIR with path-traversal guard).

All downloads flow through FastAPI ownership/share authorization checks so objects are NEVER
exposed publicly without permission.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse
import uuid

import httpx

from app.core.config import get_settings

settings = get_settings()

# Magic-byte verification for uploaded screenshots/documents
MAGIC_SIGNATURES: dict[str, list[bytes]] = {
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".gif": [b"GIF87a", b"GIF89a"],
    ".webp": [b"RIFF"],
    ".pdf": [b"%PDF-"],
}


def verify_file_signature(content: bytes, ext: str) -> bool:
    sigs = MAGIC_SIGNATURES.get(ext.lower())
    if not sigs:
        return False
    if ext.lower() == ".webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    return any(content.startswith(s) for s in sigs)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sigv4_headers(
    method: str,
    url: str,
    body: bytes,
    region: str,
    access_key: str,
    secret_key: str,
    content_type: str = "",
) -> dict[str, str]:
    parsed = urlparse(url)
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = _sha256_hex(body)

    host = parsed.netloc
    canonical_headers_map = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        canonical_headers_map["content-type"] = content_type

    sorted_keys = sorted(canonical_headers_map.keys())
    canonical_headers = "".join(f"{k}:{canonical_headers_map[k].strip()}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)
    canonical_uri = quote(parsed.path or "/", safe="/-_.~")
    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        parsed.query or "",
        canonical_headers,
        signed_headers,
        payload_hash,
    ])

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        credential_scope,
        _sha256_hex(canonical_request.encode("utf-8")),
    ])

    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, "s3")
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers = {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


class StorageBackend(ABC):
    provider_name: str

    @abstractmethod
    def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        """Persist bytes and return the canonical storage reference."""

    @abstractmethod
    def get_bytes(self, storage_ref: str) -> bytes:
        """Retrieve private object bytes."""

    @abstractmethod
    def delete(self, storage_ref: str) -> bool:
        """Delete object; return True if deleted or already gone."""


class LocalStorageBackend(StorageBackend):
    provider_name = "local"

    def _safe_path(self, rel_key: str) -> Path:
        base = settings.ensure_upload_dir().resolve()
        candidate = (base / rel_key).resolve()
        if not str(candidate).startswith(str(base)):
            raise ValueError("Invalid storage key (path traversal blocked).")
        return candidate

    def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        path = self._safe_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return str(path)

    def get_bytes(self, storage_ref: str) -> bytes:
        base = settings.ensure_upload_dir().resolve()
        p = Path(storage_ref).resolve()
        if not str(p).startswith(str(base)):
            raise FileNotFoundError("Storage path outside sandbox.")
        if not p.exists():
            raise FileNotFoundError("Attachment file missing on disk.")
        return p.read_bytes()

    def delete(self, storage_ref: str) -> bool:
        try:
            base = settings.ensure_upload_dir().resolve()
            p = Path(storage_ref).resolve()
            if str(p).startswith(str(base)) and p.exists():
                p.unlink()
            return True
        except Exception:
            return False


class VercelBlobStorageBackend(StorageBackend):
    provider_name = "vercel_blob"
    BLOB_API_BASE = "https://blob.vercel-storage.com"

    def __init__(self, token: str) -> None:
        self._token = token

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self._token}", "x-api-version": "7"}
        if extra:
            h.update(extra)
        return h

    def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        url = f"{self.BLOB_API_BASE}/{quote(key, safe='/')}"
        with httpx.Client(timeout=20.0) as client:
            resp = client.put(
                url,
                content=content,
                headers=self._headers({
                    "Content-Type": content_type,
                    "x-content-type": content_type,
                    "x-add-random-suffix": "1",
                    "x-cache-control-max-age": "0",
                }),
            )
            resp.raise_for_status()
            data = resp.json()
        return str(data["url"])

    def get_bytes(self, storage_ref: str) -> bytes:
        # Strict host allowlist check against Vercel Blob domains
        parsed = urlparse(storage_ref)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".blob.vercel-storage.com"):
            raise ValueError("Refusing to fetch non-Vercel-Blob URL.")
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(storage_ref, headers={"Authorization": f"Bearer {self._token}"})
            resp.raise_for_status()
            return resp.content

    def delete(self, storage_ref: str) -> bool:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self.BLOB_API_BASE}/delete",
                headers=self._headers({"Content-Type": "application/json"}),
                json={"urls": [storage_ref]},
            )
            return resp.status_code in (200, 204, 404)


class S3StorageBackend(StorageBackend):
    provider_name = "s3"

    def __init__(
        self,
        bucket: str,
        region: str,
        access_key: str,
        secret_key: str,
        endpoint_url: str = "",
        prefix: str = "edgeledger/",
    ) -> None:
        self.bucket = bucket
        self.region = region or "us-east-1"
        self.access_key = access_key
        self.secret_key = secret_key
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""
        if endpoint_url:
            base = endpoint_url.rstrip("/")
            if not base.startswith("https://"):
                raise ValueError("S3_ENDPOINT_URL must use HTTPS.")
            self.base_url = f"{base}/{bucket}"
        else:
            self.base_url = f"https://{bucket}.s3.{self.region}.amazonaws.com"

    def _object_url(self, key: str) -> str:
        full_key = f"{self.prefix}{key.lstrip('/')}" if not key.startswith(self.prefix) else key
        return f"{self.base_url}/{quote(full_key, safe='/')}"

    def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        url = self._object_url(key)
        headers = _sigv4_headers("PUT", url, content, self.region, self.access_key, self.secret_key, content_type)
        with httpx.Client(timeout=20.0) as client:
            resp = client.put(url, content=content, headers=headers)
            resp.raise_for_status()
        return url

    def get_bytes(self, storage_ref: str) -> bytes:
        url = storage_ref if storage_ref.startswith("https://") else self._object_url(storage_ref)
        headers = _sigv4_headers("GET", url, b"", self.region, self.access_key, self.secret_key)
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            return resp.content

    def delete(self, storage_ref: str) -> bool:
        url = storage_ref if storage_ref.startswith("https://") else self._object_url(storage_ref)
        headers = _sigv4_headers("DELETE", url, b"", self.region, self.access_key, self.secret_key)
        with httpx.Client(timeout=15.0) as client:
            resp = client.delete(url, headers=headers)
            return resp.status_code in (200, 204, 404)


def get_storage_backend(preferred: str | None = None) -> StorageBackend:
    mode = (preferred or settings.STORAGE_BACKEND or "auto").lower().strip()
    s3_ready = bool(settings.S3_BUCKET and settings.S3_ACCESS_KEY_ID and settings.S3_SECRET_ACCESS_KEY)
    blob_ready = bool(settings.BLOB_READ_WRITE_TOKEN)

    if mode == "s3" and s3_ready:
        return S3StorageBackend(
            bucket=settings.S3_BUCKET,
            region=settings.S3_REGION,
            access_key=settings.S3_ACCESS_KEY_ID,
            secret_key=settings.S3_SECRET_ACCESS_KEY,
            endpoint_url=settings.S3_ENDPOINT_URL,
            prefix=settings.S3_PREFIX,
        )
    if mode == "vercel_blob" and blob_ready:
        return VercelBlobStorageBackend(settings.BLOB_READ_WRITE_TOKEN)
    if mode == "auto":
        if s3_ready:
            return S3StorageBackend(
                bucket=settings.S3_BUCKET,
                region=settings.S3_REGION,
                access_key=settings.S3_ACCESS_KEY_ID,
                secret_key=settings.S3_SECRET_ACCESS_KEY,
                endpoint_url=settings.S3_ENDPOINT_URL,
                prefix=settings.S3_PREFIX,
            )
        if blob_ready:
            return VercelBlobStorageBackend(settings.BLOB_READ_WRITE_TOKEN)
    return LocalStorageBackend()


def get_storage_backend_by_name(name: str) -> StorageBackend:
    n = (name or "local").lower().strip()
    if n == "s3":
        return get_storage_backend("s3")
    if n == "vercel_blob":
        return get_storage_backend("vercel_blob")
    return LocalStorageBackend()


def build_user_storage_key(user_id: str, trade_id: str, ext: str) -> str:
    return f"users/{user_id}/trades/{trade_id}/{uuid.uuid4().hex}{ext.lower()}"


def is_ephemeral_storage_blocked() -> bool:
    """Block silent writes to ephemeral /tmp disks in serverless production."""
    on_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    backend = get_storage_backend()
    return (
        on_serverless
        and settings.ENVIRONMENT == "production"
        and backend.provider_name == "local"
        and not settings.ALLOW_EPHEMERAL_STORAGE
    )


def storage_status() -> dict[str, Any]:
    backend = get_storage_backend()
    on_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    is_permanent = backend.provider_name in ("s3", "vercel_blob")
    blocked = is_ephemeral_storage_blocked()
    return {
        "active_provider": backend.provider_name,
        "is_permanent": is_permanent,
        "uploads_enabled": is_permanent or not blocked,
        "ephemeral_storage_blocked": blocked,
        "ephemeral_warning": on_serverless and not is_permanent,
        "s3_configured": bool(settings.S3_BUCKET and settings.S3_ACCESS_KEY_ID and settings.S3_SECRET_ACCESS_KEY),
        "vercel_blob_configured": bool(settings.BLOB_READ_WRITE_TOKEN),
        "required_env_vars": {
            "vercel_blob": ["BLOB_READ_WRITE_TOKEN"],
            "s3": ["S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_ENDPOINT_URL (optional)"],
        },
        "message": (
            "Permanent private object storage is active."
            if is_permanent
            else "Attachment uploads are disabled in serverless production until Vercel Blob (BLOB_READ_WRITE_TOKEN) or S3 credentials are configured."
            if blocked
            else "Local sandboxed storage active (development/testing only)."
        ),
    }
