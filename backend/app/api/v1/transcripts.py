"""Transcript, analysis and segment edits."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, SessionDep, StateDep
from app.schemas.transcript import (
    ClipAnalysis,
    SegmentEdited,
    SegmentPatch,
    TranscriptOut,
)
from app.services.nlp import get_segmenter
from app.services.segments import SegmentService
from app.services.transcript_read import TranscriptReader

router = APIRouter(tags=["transcripts"])


@router.get("/clips/{clip_id}/transcript", response_model=TranscriptOut)
async def get_transcript(
    clip_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
) -> TranscriptOut:
    return await TranscriptReader(session).transcript(user, clip_id)


@router.get("/clips/{clip_id}/analysis", response_model=ClipAnalysis)
async def get_analysis(
    clip_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    state: StateDep,
    top: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ClipAnalysis:
    segmenter = await get_segmenter(state.settings)
    return await TranscriptReader(session).analysis(user, clip_id, segmenter, top)


@router.patch(
    "/segments/{segment_id}", response_model=SegmentEdited, status_code=status.HTTP_202_ACCEPTED
)
async def edit_segment(
    segment_id: uuid.UUID,
    body: SegmentPatch,
    user: CurrentUser,
    session: SessionDep,
    state: StateDep,
) -> SegmentEdited:
    res = await SegmentService(session, state.redis).edit(user, segment_id, body.text)
    seg = res.segment
    return SegmentEdited(
        id=seg.id,
        text=seg.text,
        source=seg.source,
        reanalysis_job=res.job_key,
        updated_at=seg.updated_at,
    )
