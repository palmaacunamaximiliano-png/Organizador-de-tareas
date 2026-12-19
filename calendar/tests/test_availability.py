from datetime import UTC, datetime

from app.availability import free_slots, merge, night_blocks


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_merge_joins_overlapping_blocks():
    blocks = [(at(1, 12), at(1, 14)), (at(1, 9), at(1, 10)), (at(1, 13), at(1, 15))]
    assert merge(blocks) == [(at(1, 9), at(1, 10)), (at(1, 12), at(1, 15))]


def test_free_slots_skips_short_gaps():
    busy = [(at(1, 9), at(1, 10)), (at(1, 10, 15), at(1, 12))]
    assert free_slots(busy, at(1, 8), at(1, 13), 30) == [
        (at(1, 8), at(1, 9)),
        (at(1, 12), at(1, 13)),
    ]


def test_free_slots_when_busy_covers_everything():
    assert free_slots([(at(1, 0), at(2, 0))], at(1, 8), at(1, 13), 30) == []


def test_night_uses_the_persons_own_time_zone():
    # 22:00 in Santiago (UTC-3 in December) is 01:00 UTC the next day.
    assert (at(2, 1), at(2, 11)) in night_blocks("America/Santiago", at(1, 12), at(2, 12))
