"""Clip upload, listing, deletion and retry."""

import asyncio
import hashlib
import shutil
import tempfile
import time
import unicodedata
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
from app.db.base import utcnow
from app.models import Clip, ClipStage, ClipStatus, Job, User
from app.providers.storage import ObjectStorage
from app.repositories.clips import ClipRepository
from app.services.media import ALLOWED_FORMATS, MediaError, probe, sniff, split_in_half
from app.workers.queue import clip_job_key, enqueue_clip

log = get_logger(__name__)
CHUNK = 1024 * 1024
MAX_PARTS = 2  # an upload over the limits of one clip is split in half
TMP_PREFIX = "upload-"


def clip_prefix(user_id: uuid.UUID, clip_id: uuid.UUID) -> str:
    return f"users/{user_id}/clips/{clip_id}/"


def clean_emoji(value: str | None) -> str | None:
    """The emoji without surrounding space, or None when blank; anything else is refused."""
    value = (value or "").strip()
    if not value:
        return None
    # Emoji are symbols, plus joiners, modifiers and the keycap mark (digits: "1\ufe0f\u20e3").
    symbol = any(unicodedata.category(c) == "So" or c == "\u20e3" for c in value)
    if not symbol or any(c.isalpha() or c.isspace() for c in value):
        raise ValidationFailedError("The icon must be an emoji")
    return value


def remove_stale_uploads(tmp_dir: str, older_than_s: float = 3600) -> None:
    """Delete temporary upload folders left behind by an API that was killed."""
    cutoff = time.time() - older_than_s
    for folder in Path(tmp_dir).glob(f"{TMP_PREFIX}*"):
        if folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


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
        self,
        user: User,
        file: UploadFile,
        title: str | None,
        declared_size: int | None,
        emoji: str | None = None,
    ) -> list[UploadResult]:
        """Store an upload and queue it: one clip, or two when it is over the limit of one."""
        emoji = clean_emoji(emoji)
        limit = self.settings.max_upload_bytes * MAX_PARTS
        max_s = self.settings.max_duration_s
        if declared_size is not None and declared_size > limit + 64 * 1024:
            raise PayloadTooLargeError(f"Uploads are limited to {limit // (1024 * 1024)} MB")
        Path(self.settings.tmp_dir).mkdir(parents=True, exist_ok=True)
        stored: list[str] = []
        try:
            with tempfile.TemporaryDirectory(dir=self.settings.tmp_dir, prefix=TMP_PREFIX) as tmp:
                path = Path(tmp) / "upload.bin"
                size = await self._spool(file, path, limit)
                await file.close()  # frees the request's own temporary copy
                if size == 0:
                    raise ValidationFailedError("The uploaded file is empty")
                mime, ext = sniff(path)
                try:
                    info = await probe(path)
                except MediaError as exc:
                    raise UnsupportedMediaError(
                        "The file could not be read as audio/video"
                    ) from exc
                if info.format_name not in ALLOWED_FORMATS:
                    raise UnsupportedMediaError(f"Unsupported container: {info.format_name}")
                if not info.has_audio:
                    raise ValidationFailedError("The file has no audio track")
                if info.duration_s > max_s * MAX_PARTS:
                    raise ValidationFailedError(
                        f"Uploads are limited to {int(max_s * MAX_PARTS // 60)} minutes "
                        f"(got {info.duration_s:.0f}s)"
                    )
                paths = [path]
                if size > self.settings.max_upload_bytes or info.duration_s > max_s:
                    try:
                        paths = await split_in_half(path, Path(tmp), mime, ext, info)
                    except MediaError as exc:
                        log.warning("clip_split_failed", error=str(exc))
                        raise ValidationFailedError(
                            "This file is too big for one clip and could not be split in two"
                        ) from exc
                    path.unlink()

                filename = (file.filename or f"clip.{ext}")[:255]
                base = title or Path(filename).stem or "Untitled clip"
                # The library lists the newest first and breaks ties by id, highest first: one
                # time and descending ids keep part 1 above part 2.
                now = utcnow()
                ids = sorted((uuid.uuid4() for _ in paths), reverse=True)
                clips = []
                for n, (clip_id, part) in enumerate(zip(ids, paths, strict=True), start=1):
                    if len(paths) > 1:
                        mime, ext = sniff(part)
                        info = await probe(part)
                    suffix = f" (part {n} of {len(paths)})" if len(paths) > 1 else ""
                    prefix = clip_prefix(user.id, clip_id)
                    clip = Clip(
                        id=clip_id,
                        user_id=user.id,
                        title=base[: 255 - len(suffix)] + suffix,
                        emoji=emoji,
                        original_filename=filename,
                        content_type=mime,
                        size_bytes=part.stat().st_size,
                        sha256=await asyncio.to_thread(_sha256, part),
                        media_key=f"{prefix}source.{ext}",
                        has_video=info.has_video,
                        duration_ms=int(info.duration_s * 1000),
                        status=ClipStatus.queued,
                        stage=ClipStage.queued,
                        attempts=1,
                        created_at=now,
                    )
                    stored.append(prefix)
                    await self.storage.upload_file(part, clip.media_key, mime)
                    part.unlink()
                    clips.append(clip)

            results = []
            for clip in clips:
                await self.repo.add(clip)
                key = clip_job_key(clip.id, 1)
                await self.repo.add_job(Job(clip_id=clip.id, kind="process", idempotency_key=key))
                results.append(UploadResult(clip, key))
            await self.s.commit()
        except Exception:
            await self.s.rollback()
            for prefix in stored:
                await self.storage.delete_prefix(prefix)
            raise
        for clip in clips:
            await enqueue_clip(self.redis, clip.id, 1)
            log.info(
                "clip_uploaded", clip_id=str(clip.id), size=clip.size_bytes, mime=clip.content_type
            )
        return results

    @staticmethod
    async def _spool(file: UploadFile, dest: Path, limit: int) -> int:
        size = 0
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise PayloadTooLargeError(
                        f"Uploads are limited to {limit // (1024 * 1024)} MB"
                    )
                out.write(chunk)
        return size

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
