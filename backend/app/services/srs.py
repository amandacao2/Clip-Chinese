"""FSRS scheduling (py-fsrs) wrapped for JSON persistence."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler

RATINGS: dict[str, Rating] = {
    "again": Rating.Again,
    "hard": Rating.Hard,
    "good": Rating.Good,
    "easy": Rating.Easy,
}


def scheduler(desired_retention: float = 0.9, fuzz: bool = True) -> Scheduler:
    return Scheduler(desired_retention=desired_retention, enable_fuzzing=fuzz)


def to_rating(value: str | int) -> Rating:
    if isinstance(value, int):
        return Rating(value)
    return RATINGS[value]


def new_card(now: datetime | None = None) -> dict[str, Any]:
    card = FsrsCard(due=now or datetime.now(UTC))
    return dict(card.to_dict())


def review(
    sched: Scheduler, state: dict[str, Any], rating: Rating, now: datetime | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    card = FsrsCard.from_dict(state)  # type: ignore[arg-type]
    new, log = sched.review_card(card, rating, now or datetime.now(UTC))
    return new.to_dict(), log.to_dict()  # type: ignore[return-value]


def humanize(delta: timedelta) -> str:
    s = max(int(delta.total_seconds()), 0)
    if s < 3600:
        return f"{max(s // 60, 1)}m"
    if s < 86400:
        return f"{s // 3600}h"
    if s < 86400 * 30:
        return f"{s // 86400}d"
    if s < 86400 * 365:
        return f"{s // (86400 * 30)}mo"
    return f"{s / (86400 * 365):.1f}y"


def preview(sched: Scheduler, state: dict[str, Any], now: datetime | None = None) -> dict[str, str]:
    """Interval each rating would produce, e.g. {"again": "1m", "good": "10m", ...}."""
    now = now or datetime.now(UTC)
    out: dict[str, str] = {}
    for name, rating in RATINGS.items():
        nxt, _ = review(sched, state, rating, now)
        out[name] = humanize(datetime.fromisoformat(nxt["due"]) - now)
    return out
