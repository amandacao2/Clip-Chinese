"""Seed reference data: `python -m app.seed [reference|all] [--force]`."""

import argparse
import asyncio
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import make_engine, make_sessionmaker
from app.seed.reference import fetch_hsk, load_cedict, load_hsk, parse_hsk

log = get_logger("seed")


async def seed_reference(force: bool) -> None:
    settings = get_settings()
    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    try:
        async with sm() as s:
            await load_cedict(
                s, Path(settings.cedict_path) if settings.cedict_path else None, force
            )
        async with sm() as s:
            data = await fetch_hsk(Path(settings.cache_dir), settings.hsk_url)
            await load_hsk(s, parse_hsk(data))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed")
    parser.add_argument("what", choices=["reference", "all"], nargs="?", default="all")
    parser.add_argument("--force", action="store_true", help="reload even if already present")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    asyncio.run(seed_reference(args.force))
    log.info("seed_done", what=args.what)


if __name__ == "__main__":
    main()
