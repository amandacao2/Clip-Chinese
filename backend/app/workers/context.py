"""Resources a worker process loads once and shares across jobs."""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.providers.storage import ObjectStorage


@dataclass
class WorkerContext:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    storage: ObjectStorage
    providers: dict[str, Any] = field(default_factory=dict)
    # Speech recognition and OCR each use several cores, so clips take turns at them.
    inference: asyncio.Lock = field(default_factory=asyncio.Lock)
