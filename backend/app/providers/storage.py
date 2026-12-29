"""Media storage: S3-compatible (MinIO, any S3) or a plain folder, chosen by config."""

import asyncio
import hashlib
import hmac
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from urllib.parse import quote

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import Settings

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef


class Storage(Protocol):
    async def ensure_bucket(self) -> None: ...
    async def upload_file(self, path: Path, key: str, content_type: str) -> None: ...
    async def download_file(self, key: str, path: Path) -> None: ...
    async def get_bytes(self, key: str) -> bytes: ...
    async def delete_prefix(self, prefix: str) -> int: ...
    async def exists(self, key: str) -> bool: ...
    def presign_get(self, key: str, filename: str | None = None) -> str: ...


def make_storage(settings: Settings) -> Storage:
    return ObjectStorage(settings) if settings.media_dir is None else FolderStorage(settings)


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.s3_bucket
        self.ttl = settings.presign_ttl_s
        kw = {
            "region_name": settings.s3_region,
            "aws_access_key_id": settings.s3_access_key.get_secret_value(),
            "aws_secret_access_key": settings.s3_secret_key.get_secret_value(),
            "config": Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        }
        self._client: S3Client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url, **kw)  # type: ignore[call-overload]
        # Presigned URLs must point at a host the browser can reach.
        public = settings.s3_public_endpoint_url or settings.s3_endpoint_url
        self._signer: S3Client = boto3.client("s3", endpoint_url=public, **kw)  # type: ignore[call-overload]

    async def ensure_bucket(self) -> None:
        def _ensure() -> None:
            try:
                self._client.head_bucket(Bucket=self.bucket)
            except ClientError:
                self._client.create_bucket(Bucket=self.bucket)

        await asyncio.to_thread(_ensure)

    async def upload_file(self, path: Path, key: str, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.upload_file,
            str(path),
            self.bucket,
            key,
            ExtraArgs={"ContentType": content_type},
        )

    async def download_file(self, key: str, path: Path) -> None:
        await asyncio.to_thread(self._client.download_file, self.bucket, key, str(path))

    async def get_bytes(self, key: str) -> bytes:
        def _get() -> bytes:
            return self._client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

        return await asyncio.to_thread(_get)

    async def list_keys(self) -> list[str]:
        def _list() -> list[str]:
            pages = self._client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket)
            return [o["Key"] for page in pages for o in page.get("Contents", [])]

        return await asyncio.to_thread(_list)

    async def delete_prefix(self, prefix: str) -> int:
        def _delete() -> int:
            n = 0
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                keys: list[ObjectIdentifierTypeDef] = [
                    {"Key": o["Key"]} for o in page.get("Contents", [])
                ]
                if keys:
                    self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
                    n += len(keys)
            return n

        return await asyncio.to_thread(_delete)

    async def exists(self, key: str) -> bool:
        def _head() -> bool:
            try:
                self._client.head_object(Bucket=self.bucket, Key=key)
            except ClientError:
                return False
            return True

        return await asyncio.to_thread(_head)

    def presign_get(self, key: str, filename: str | None = None) -> str:
        params: dict[str, str] = {"Bucket": self.bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'inline; filename="{filename}"'
        return self._signer.generate_presigned_url("get_object", Params=params, ExpiresIn=self.ttl)


class FolderStorage:
    """Files under `media_dir`, served by the API at signed, expiring URLs (`app.api.v1.media`)."""

    def __init__(self, settings: Settings) -> None:
        self.root = Path(settings.media_dir or "media").resolve()
        self.ttl = settings.presign_ttl_s
        self._secret = settings.jwt_secret.get_secret_value().encode()

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError(f"invalid key: {key}")
        return path

    async def ensure_bucket(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    async def upload_file(self, path: Path, key: str, content_type: str) -> None:
        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copyfile, path, dest)

    async def download_file(self, key: str, path: Path) -> None:
        await asyncio.to_thread(shutil.copyfile, self.path(key), path)

    async def get_bytes(self, key: str) -> bytes:
        return await asyncio.to_thread(self.path(key).read_bytes)

    async def delete_prefix(self, prefix: str) -> int:
        """Prefixes name a folder ("users/1/clips/2/") or a single file."""
        path = self.path(prefix)

        def _delete() -> int:
            if path.is_dir():
                n = sum(f.is_file() for f in path.rglob("*"))
                shutil.rmtree(path)
                return n
            existed = path.exists()
            path.unlink(missing_ok=True)
            return int(existed)

        return await asyncio.to_thread(_delete)

    async def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def _signature(self, key: str, expires: int) -> str:
        return hmac.new(self._secret, f"media:{expires}:{key}".encode(), hashlib.sha256).hexdigest()

    def presign_get(self, key: str, filename: str | None = None) -> str:
        expires = int(time.time()) + self.ttl
        return f"/api/v1/media/{quote(key)}?expires={expires}&sig={self._signature(key, expires)}"

    def verify(self, key: str, expires: int, sig: str) -> bool:
        return expires >= time.time() and hmac.compare_digest(sig, self._signature(key, expires))
