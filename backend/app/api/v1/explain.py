"""Grammar explanations."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, SessionDep, StateDep, rate_limited
from app.schemas.explain import ExplanationOut
from app.services.explain import ExplainService
from app.services.nlp import get_segmenter

router = APIRouter(tags=["grammar"])


@router.post(
    "/sentences/{segment_id}/explain",
    response_model=ExplanationOut,
    dependencies=[Depends(rate_limited("explain"))],
)
async def explain_sentence(
    segment_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    state: StateDep,
    refresh: Annotated[bool, Query(description="Bypass the explanation cache")] = False,
) -> ExplanationOut:
    st = state.settings
    segmenter = await get_segmenter(st)
    svc = ExplainService(
        session,
        state.providers.llm,
        state.providers.embedder,
        segmenter,
        st.retrieval_min_score,
        st.retrieval_min_dense,
    )
    return await svc.explain(user, segment_id, refresh)
