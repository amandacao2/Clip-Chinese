"""S3-compatible object storage (MinIO in dev, any S3 in prod)."""

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import Settings

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef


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
