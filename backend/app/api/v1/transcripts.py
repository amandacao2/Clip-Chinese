"""Transcript, analysis, segment edits and dictionary lookups."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from app.api.deps import CurrentUser, SessionDep, StateDep
from app.models import ScriptPref, VocabState
from app.repositories.dictionary import DictionaryRepository
from app.repositories.vocab import VocabRepository
from app.schemas.transcript import (
    ClipAnalysis,
    DictionaryOut,
    SegmentEdited,
    SegmentPatch,
    TranscriptOut,
)
from app.services.nlp import get_segmenter
from app.services.segments import SegmentService
from app.services.textnorm import to_simplified
from app.services.transcript_read import TranscriptReader

router = APIRouter(tags=["transcripts"])


@router.get("/clips/{clip_id}/transcript", response_model=TranscriptOut)
async def get_transcript(
    clip_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    script: Annotated[ScriptPref | None, Query(description="Override display script")] = None,
) -> TranscriptOut:
    return await TranscriptReader(session).transcript(user, clip_id, script)


@router.get("/clips/{clip_id}/analysis", response_model=ClipAnalysis)
async def get_analysis(
    clip_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    state: StateDep,
    top: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ClipAnalysis:
    segmenter = await get_segmenter(session, state.settings.jieba_user_dict)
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


@router.get("/dictionary/{word}", response_model=DictionaryOut)
async def lookup_word(
    word: Annotated[str, Path(min_length=1, max_length=32)],
    user: CurrentUser,
    session: SessionDep,
) -> DictionaryOut:
    repo = DictionaryRepository(session)
    simp = to_simplified(word)
    entries = await repo.lookup(simp)
    states = await VocabRepository(session).states(user.id, {simp})
    return DictionaryOut(
        word=simp,
        hsk_level=await repo.hsk(simp),
        vocab_state=states.get(simp, VocabState.unknown),
        entries=[
            {
                "simplified": e.simplified,
                "traditional": e.traditional,
                "pinyin": e.pinyin,
                "definitions": e.definitions,
            }
            for e in entries
        ],
    )
