"""Clip endpoints: upload, list, detail, delete, retry."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status

from app.api.deps import CurrentUser, SessionDep, StateDep, rate_limited
from app.schemas.clips import ClipAccepted, ClipDetail, ClipOut, JobOut
from app.schemas.common import Page
from app.services.clips import ClipService, UploadResult

router = APIRouter(prefix="/clips", tags=["clips"])


def _svc(session: SessionDep, state: StateDep) -> ClipService:
    return ClipService(session, state.settings, state.storage, state.redis)


Svc = Annotated[ClipService, Depends(_svc)]


def _accepted(results: list[UploadResult]) -> ClipAccepted:
    clips = [ClipOut.model_validate(r.clip) for r in results]
    return ClipAccepted(
        clip=clips[0], job=JobOut(id=results[0].job_key, status="queued"), clips=clips
    )


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ClipAccepted,
    dependencies=[Depends(rate_limited("upload"))],
)
async def upload_clip(
    request: Request,
    response: Response,
    user: CurrentUser,
    svc: Svc,
    file: Annotated[
        UploadFile,
        File(
            description="mp4/mov/webm/mp3/m4a/wav, ≤400 MB, ≤10 min. "
            "Over 200 MB or 5 min it is split into two clips."
        ),
    ],
    title: Annotated[str | None, Form(max_length=255)] = None,
    emoji: Annotated[str | None, Form(max_length=32)] = None,
) -> ClipAccepted:
    cl = request.headers.get("content-length")
    declared = int(cl) if cl and cl.isdigit() else None
    results = await svc.upload(user, file, title, declared, emoji)
    response.headers["Location"] = f"/api/v1/clips/{results[0].clip.id}"
    return _accepted(results)


@router.get("", response_model=Page[ClipOut])
async def list_clips(
    user: CurrentUser,
    svc: Svc,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> Page[ClipOut]:
    rows, nxt = await svc.list(user, limit, cursor)
    return Page[ClipOut](items=[ClipOut.model_validate(r) for r in rows], next_cursor=nxt)


@router.get("/{clip_id}", response_model=ClipDetail)
async def get_clip(clip_id: uuid.UUID, user: CurrentUser, svc: Svc) -> ClipDetail:
    clip = await svc.get(user, clip_id)
    media, audio = svc.media_urls(clip)
    out = ClipDetail.model_validate(clip)
    out.media_url, out.audio_url = media, audio
    return out


@router.delete("/{clip_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_clip(clip_id: uuid.UUID, user: CurrentUser, svc: Svc) -> None:
    await svc.delete(user, clip_id)


@router.post("/{clip_id}/retry", status_code=status.HTTP_202_ACCEPTED, response_model=ClipAccepted)
async def retry_clip(clip_id: uuid.UUID, user: CurrentUser, svc: Svc) -> ClipAccepted:
    return _accepted([await svc.retry(user, clip_id)])
