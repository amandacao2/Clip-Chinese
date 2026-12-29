"""Seed data: `python -m app.seed [grammar|demo|all] [--force]`.

grammar: the grammar knowledge base, chunked and embedded with the configured embedding
provider (re-embedded when it changes).
demo: a demo account (CLIPZH_DEMO_EMAIL / CLIPZH_DEMO_PASSWORD) with one queued clip.
`all` seeds the grammar knowledge base, plus the demo account when a password is set.
"""

import argparse
import asyncio

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import make_engine, make_sessionmaker

log = get_logger("seed")


async def seed_grammar_kb(force: bool) -> None:
    from app.services.grammar_kb import seed_grammar
    from app.services.nlp import get_segmenter
    from app.workers.providers import build_embedder

    settings = get_settings()
    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    try:
        async with sm() as s:
            segmenter = await get_segmenter(settings)
            await seed_grammar(s, build_embedder(settings), segmenter, force=force)
    finally:
        await engine.dispose()


async def run(what: str, force: bool) -> None:
    if what in {"grammar", "all"}:
        await seed_grammar_kb(force)
    if what in {"demo", "all"}:
        from app.seed.demo import seed_demo

        await seed_demo(get_settings())


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed")
    parser.add_argument("what", choices=["grammar", "demo", "all"], nargs="?", default="all")
    parser.add_argument("--force", action="store_true", help="re-embed even if unchanged")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    asyncio.run(run(args.what, args.force))
    log.info("seed_done", what=args.what)


if __name__ == "__main__":
    main()
