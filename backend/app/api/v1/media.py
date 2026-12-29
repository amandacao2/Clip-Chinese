"""Clip media when it is kept in a folder instead of S3 (`FolderStorage`)."""

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.api.deps import StateDep
from app.core.errors import NotFoundError
from app.providers.storage import FolderStorage

router = APIRouter(prefix="/media", tags=["media"], include_in_schema=False)


@router.get("/{key:path}")
async def media(key: str, expires: int, sig: str, state: StateDep) -> FileResponse:
    """The signature stands in for a login, since <video> can't send one. Supports ranges."""
    storage = state.storage
    if (
        not isinstance(storage, FolderStorage)
        or not storage.verify(key, expires, sig)
        or not await storage.exists(key)
    ):
        raise NotFoundError("Media not found")
    return FileResponse(storage.path(key))
