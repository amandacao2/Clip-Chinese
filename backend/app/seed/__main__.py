"""Seed data: `python -m app.seed [reference|grammar|demo|all] [--force]`.

reference: CC-CEDICT + HSK 3.0 word list. grammar: the grammar knowledge base, chunked
and embedded with the configured embedding provider (re-embedded when it changes).
demo: a demo account (CLIPZH_DEMO_EMAIL / CLIPZH_DEMO_PASSWORD) with one queued clip.
`all` seeds reference and grammar data, plus the demo account when a password is set.
"""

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


async def seed_grammar_kb(force: bool) -> None:
    from app.services.grammar_kb import seed_grammar
    from app.services.nlp import get_segmenter
    from app.workers.providers import build_embedder

    settings = get_settings()
    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    try:
        async with sm() as s:
            segmenter = await get_segmenter(s, settings.jieba_user_dict)
            await seed_grammar(s, build_embedder(settings), segmenter, force=force)
    finally:
        await engine.dispose()


async def run(what: str, force: bool) -> None:
    if what in {"reference", "all"}:
        await seed_reference(force)
    if what in {"grammar", "all"}:
        await seed_grammar_kb(force)
    if what in {"demo", "all"}:
        from app.seed.demo import seed_demo

        await seed_demo(get_settings())


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed")
    parser.add_argument(
        "what", choices=["reference", "grammar", "demo", "all"], nargs="?", default="all"
    )
    parser.add_argument("--force", action="store_true", help="reload even if already present")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    asyncio.run(run(args.what, args.force))
    log.info("seed_done", what=args.what)


if __name__ == "__main__":
    main()
