"""Versioned API router."""

from fastapi import APIRouter

from app.api.v1 import auth, cards, clips, explain, internal, media, transcripts

router = APIRouter()
router.include_router(auth.router)
router.include_router(clips.router)
router.include_router(transcripts.router)
router.include_router(explain.router)
router.include_router(cards.router)
router.include_router(media.router)
router.include_router(internal.router)
