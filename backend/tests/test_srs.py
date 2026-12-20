from datetime import UTC, datetime, timedelta

import pytest
from app.services import srs
from fsrs import Rating


def test_to_rating() -> None:
    assert srs.to_rating("again") == Rating.Again
    assert srs.to_rating(4) == Rating.Easy
    with pytest.raises(KeyError):
        srs.to_rating("meh")


@pytest.mark.parametrize(
    ("delta", "text"),
    [
        (timedelta(seconds=10), "1m"),
        (timedelta(minutes=10), "10m"),
        (timedelta(hours=5), "5h"),
        (timedelta(days=3), "3d"),
        (timedelta(days=90), "3mo"),
        (timedelta(days=730), "2.0y"),
    ],
)
def test_humanize(delta: timedelta, text: str) -> None:
    assert srs.humanize(delta) == text


def test_review_progression_and_preview() -> None:
    sched = srs.scheduler(fuzz=False)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    state = srs.new_card(now)
    preview = srs.preview(sched, state, now)
    assert set(preview) == {"again", "hard", "good", "easy"}
    # Easy graduates a new card straight to days; Again keeps it in minutes.
    assert preview["again"].endswith("m")
    assert preview["easy"].endswith("d")
    good, log = srs.review(sched, state, Rating.Good, now)
    assert log["rating"] == 3
    good2, _ = srs.review(sched, good, Rating.Good, datetime.fromisoformat(good["due"]))
    assert datetime.fromisoformat(good2["due"]) > datetime.fromisoformat(good["due"])
    again, _ = srs.review(sched, good2, Rating.Again, datetime.fromisoformat(good2["due"]))
    assert datetime.fromisoformat(again["due"]) - datetime.fromisoformat(good2["due"]) < timedelta(
        hours=1
    )
