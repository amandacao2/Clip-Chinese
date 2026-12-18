"""Clip upload, listing, deletion and retry."""

import hashlib
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from arq.connections import ArqRedis
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedMediaError,
    ValidationFailedError,
)
from app.core.logging import get_logger
from app.core.pagination import decode_cursor, encode_cursor
from app.models import Clip, ClipStage, ClipStatus, Job, User
from app.providers.storage import ObjectStorage
from app.repositories.clips import ClipRepository
from app.services.media import ALLOWED_FORMATS, MediaError, probe, sniff
from app.workers.queue import clip_job_key, enqueue_clip

log = get_logger(__name__)
CHUNK = 1024 * 1024


def clip_prefix(user_id: uuid.UUID, clip_id: uuid.UUID) -> str:
    return f"users/{user_id}/clips/{clip_id}/"


@dataclass
class UploadResult:
    clip: Clip
    job_key: str


class ClipService:
    def __init__(
        self, session: AsyncSession, settings: Settings, storage: ObjectStorage, redis: ArqRedis
    ) -> None:
        self.s = session
        self.settings = settings
        self.storage = storage
        self.redis = redis
        self.repo = ClipRepository(session)

    async def upload(
        self, user: User, file: UploadFile, title: str | None, declared_size: int | None
    ) -> UploadResult:
        limit = self.settings.max_upload_bytes
        if declared_size is not None and declared_size > limit + 64 * 1024:
            raise PayloadTooLargeError(f"Uploads are limited to {limit // (1024 * 1024)} MB")
        Path(self.settings.tmp_dir).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.settings.tmp_dir) as tmp:
            path = Path(tmp) / "upload.bin"
            size, digest = await self._spool(file, path, limit)
            if size == 0:
                raise ValidationFailedError("The uploaded file is empty")
            mime, ext = sniff(path)
            try:
                info = await probe(path)
            except MediaError as exc:
                raise UnsupportedMediaError("The file could not be read as audio/video") from exc
            if info.format_name not in ALLOWED_FORMATS:
                raise UnsupportedMediaError(f"Unsupported container: {info.format_name}")
            if not info.has_audio:
                raise ValidationFailedError("The file has no audio track")
            if info.duration_s > self.settings.max_duration_s:
                raise ValidationFailedError(
                    f"Clips are limited to {int(self.settings.max_duration_s // 60)} minutes "
                    f"(got {info.duration_s:.0f}s)"
                )
            clip_id = uuid.uuid4()
            key = f"{clip_prefix(user.id, clip_id)}source.{ext}"
            await self.storage.upload_file(path, key, mime)

        filename = (file.filename or f"clip.{ext}")[:255]
        clip = Clip(
            id=clip_id,
            user_id=user.id,
            title=(title or Path(filename).stem or "Untitled clip")[:255],
            original_filename=filename,
            content_type=mime,
            size_bytes=size,
            sha256=digest,
            media_key=key,
            has_video=info.has_video,
            duration_ms=int(info.duration_s * 1000),
            status=ClipStatus.queued,
            stage=ClipStage.queued,
            attempts=1,
        )
        try:
            await self.repo.add(clip)
            job_key = clip_job_key(clip.id, 1)
            await self.repo.add_job(Job(clip_id=clip.id, kind="process", idempotency_key=job_key))
            await self.s.commit()
        except Exception:
            await self.s.rollback()
            await self.storage.delete_prefix(clip_prefix(user.id, clip_id))
            raise
        await enqueue_clip(self.redis, clip.id, 1)
        log.info("clip_uploaded", clip_id=str(clip.id), size=size, mime=mime)
        return UploadResult(clip, job_key)

    @staticmethod
    async def _spool(file: UploadFile, dest: Path, limit: int) -> tuple[int, str]:
        size = 0
        h = hashlib.sha256()
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise PayloadTooLargeError(
                        f"Uploads are limited to {limit // (1024 * 1024)} MB"
                    )
                h.update(chunk)
                out.write(chunk)
        return size, h.hexdigest()

    async def get(self, user: User, clip_id: uuid.UUID) -> Clip:
        clip = await self.repo.get(user.id, clip_id)
        if clip is None:
            raise NotFoundError("Clip not found")
        return clip

    async def list(
        self, user: User, limit: int, cursor: str | None
    ) -> tuple[list[Clip], str | None]:
        rows = await self.repo.list_page(user.id, limit, decode_cursor(cursor))
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            nxt = encode_cursor(rows[-1].created_at, rows[-1].id)
        return rows, nxt

    async def delete(self, user: User, clip_id: uuid.UUID) -> None:
        clip = await self.get(user, clip_id)
        await self.repo.delete(clip)
        await self.s.commit()
        await self.storage.delete_prefix(clip_prefix(user.id, clip_id))
        log.info("clip_deleted", clip_id=str(clip_id))

    async def retry(self, user: User, clip_id: uuid.UUID) -> UploadResult:
        clip = await self.get(user, clip_id)
        if clip.status != ClipStatus.failed:
            raise ConflictError(f"Only failed clips can be retried (status is {clip.status})")
        clip.attempts += 1
        clip.status = ClipStatus.queued
        clip.stage = ClipStage.queued
        clip.progress = 0.0
        clip.error = None
        job_key = clip_job_key(clip.id, clip.attempts)
        await self.repo.add_job(Job(clip_id=clip.id, kind="process", idempotency_key=job_key))
        await self.s.commit()
        await enqueue_clip(self.redis, clip.id, clip.attempts)
        return UploadResult(clip, job_key)

    def media_urls(self, clip: Clip) -> tuple[str, str | None]:
        media = self.storage.presign_get(clip.media_key)
        audio = self.storage.presign_get(clip.audio_key) if clip.audio_key else None
        return media, audio
