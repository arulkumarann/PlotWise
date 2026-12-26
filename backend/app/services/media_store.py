"""Where downloaded WhatsApp media lives: a private Cloudflare R2 bucket (S3-compatible), never this server's disk.

The bucket is private. Files are only ever opened through short-lived signed links that the logged-in app asks for.
`MemoryStore` is the same interface for tests.
"""
from __future__ import annotations

from typing import Protocol

from ..config import env


class Store(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def url(self, key: str, seconds: int = 300, filename: str = "", content_type: str = "") -> str: ...
    def exists(self, key: str) -> bool: ...


class R2Store:
    def __init__(self, account_id: str, access_key: str, secret_key: str, bucket: str, endpoint: str = "") -> None:
        import boto3
        from botocore.config import Config

        self.bucket = bucket
        self.client = boto3.client(
            "s3", endpoint_url=endpoint or f"https://{account_id}.r2.cloudflarestorage.com", aws_access_key_id=access_key,
            aws_secret_access_key=secret_key, region_name="auto", config=Config(signature_version="s3v4", retries={"max_attempts": 3}))

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type or "application/octet-stream")

    def url(self, key: str, seconds: int = 300, filename: str = "", content_type: str = "") -> str:
        params = {"Bucket": self.bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'inline; filename="{filename}"'
        if content_type:
            params["ResponseContentType"] = content_type
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=seconds)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:  # noqa: BLE001 - botocore ClientError for a missing key
            return False


class MemoryStore:
    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.files[key] = (data, content_type)

    def url(self, key: str, seconds: int = 300, filename: str = "", content_type: str = "") -> str:
        return f"https://store.test/{key}?exp={seconds}"

    def exists(self, key: str) -> bool:
        return key in self.files


def get_store() -> Store | None:
    e = env()
    if not e.has_media_store:
        return None
    return R2Store(e.r2_account_id, e.r2_access_key_id, e.r2_secret_access_key, e.r2_bucket, e.r2_endpoint)
