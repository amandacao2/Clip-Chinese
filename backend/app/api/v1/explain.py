"""Grammar explanations and sentence search."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, SessionDep, StateDep, rate_limited
from app.core.errors import ValidationFailedError
from app.schemas.explain import ExplanationOut, SearchPage
from app.services.explain import ExplainService
from app.services.nlp import get_segmenter
from app.services.search import SearchService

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
    segmenter = await get_segmenter(session, st.jieba_user_dict)
    svc = ExplainService(
        session,
        state.providers.llm,
        state.providers.embedder,
        segmenter,
        st.retrieval_min_score,
        st.retrieval_min_dense,
    )
    return await svc.explain(user, segment_id, refresh)


@router.get("/search", response_model=SearchPage)
async def search(
    user: CurrentUser,
    session: SessionDep,
    state: StateDep,
    word: Annotated[
        str | None, Query(max_length=32, description="Sentences containing this word")
    ] = None,
    similar_to: Annotated[
        uuid.UUID | None, Query(description="Sentences similar to this one")
    ] = None,
    q: Annotated[str | None, Query(max_length=200, description="Free-text semantic search")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> SearchPage:
    given = [x for x in (word, similar_to, q) if x]
    if len(given) != 1:
        raise ValidationFailedError("Pass exactly one of: word, similar_to, q")
    segmenter = await get_segmenter(session, state.settings.jieba_user_dict)
    svc = SearchService(session, state.providers.embedder, segmenter)
    if word:
        return await svc.by_word(user, word, limit, cursor)
    if similar_to:
        return await svc.similar_to(user, similar_to, limit)
    assert q is not None
    return await svc.query(user, q, limit)
