"""Flashcards, reviews, vocabulary and exports."""

import shutil
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from app.api.deps import CurrentUser, SessionDep, StateDep
from app.models import VocabState
from app.schemas.cards import (
    CardCreate,
    CardOut,
    DueOut,
    ReviewIn,
    ReviewOut,
    VocabBulk,
    VocabBulkOut,
    VocabOut,
    VocabPatch,
)
from app.schemas.common import Page
from app.services.cards import CardService
from app.services.export import ExportService, make_export_dir
from app.services.vocab import VocabService

router = APIRouter()


def _cards(session: SessionDep, state: StateDep) -> CardService:
    return CardService(session, state.settings, state.storage)


Cards = Annotated[CardService, Depends(_cards)]


@router.post("/cards", status_code=status.HTTP_201_CREATED, response_model=CardOut, tags=["cards"])
async def create_card(
    body: CardCreate, user: CurrentUser, svc: Cards, response: Response
) -> CardOut:
    card = await svc.create(user, body)
    response.headers["Location"] = f"/api/v1/cards/{card.id}"
    return svc.out(card)


@router.get("/cards", response_model=Page[CardOut], tags=["cards"])
async def list_cards(
    user: CurrentUser,
    svc: Cards,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
    clip_id: uuid.UUID | None = None,
) -> Page[CardOut]:
    rows, nxt = await svc.list(user, limit, cursor, clip_id)
    return Page[CardOut](items=[svc.out(c) for c in rows], next_cursor=nxt)


@router.delete("/cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["cards"])
async def delete_card(card_id: uuid.UUID, user: CurrentUser, svc: Cards) -> None:
    await svc.delete(user, card_id)


@router.get("/reviews/due", response_model=DueOut, tags=["reviews"])
async def due_cards(
    user: CurrentUser, svc: Cards, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> DueOut:
    return await svc.due(user, limit)


@router.post("/reviews/{card_id}", response_model=ReviewOut, tags=["reviews"])
async def review_card(
    card_id: uuid.UUID, body: ReviewIn, user: CurrentUser, svc: Cards
) -> ReviewOut:
    res = await svc.review(user, card_id, body.rating, body.duration_ms)
    return ReviewOut(card=svc.out(res.card), rating=res.rating, next_due=res.card.due)


@router.get("/vocab", response_model=Page[VocabOut], tags=["vocab"])
async def list_vocab(
    user: CurrentUser,
    session: SessionDep,
    state: VocabState | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> Page[VocabOut]:
    items, nxt = await VocabService(session).list_words(user, state, limit, cursor)
    return Page[VocabOut](items=items, next_cursor=nxt)


@router.patch("/vocab/{word}", response_model=VocabOut, tags=["vocab"])
async def set_vocab(
    word: str, body: VocabPatch, user: CurrentUser, session: SessionDep
) -> VocabOut:
    return await VocabService(session).set(user, word, body.state)


@router.post("/vocab/bulk", response_model=VocabBulkOut, tags=["vocab"])
async def bulk_vocab(body: VocabBulk, user: CurrentUser, session: SessionDep) -> VocabBulkOut:
    n = await VocabService(session).bulk(user, body.state, body.hsk_max_level, body.words)
    return VocabBulkOut(updated=n)


@router.get("/export/csv", tags=["export"], response_class=StreamingResponse)
async def export_csv(user: CurrentUser, session: SessionDep, state: StateDep) -> StreamingResponse:
    svc = ExportService(session, state.storage)
    return StreamingResponse(
        svc.csv_rows(user),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="clip-to-chinese.csv"'},
    )


@router.get("/export/anki", tags=["export"], response_class=FileResponse)
async def export_anki(user: CurrentUser, session: SessionDep, state: StateDep) -> FileResponse:
    out_dir = make_export_dir(state.settings.tmp_dir)
    try:
        path = await ExportService(session, state.storage).anki(user, out_dir)
    except Exception:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename="clip-to-chinese.apkg",
        background=BackgroundTask(shutil.rmtree, out_dir, ignore_errors=True),
    )
