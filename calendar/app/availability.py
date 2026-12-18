"""Pure time calculations: no network, no database. Easy to test."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

Block = tuple[datetime, datetime]  # (start, end), always in UTC

DAY_STARTS = time(8)
DAY_ENDS = time(22)


def merge(blocks: list[Block]) -> list[Block]:
    """Join blocks that overlap or touch."""
    merged: list[Block] = []
    for start, end in sorted(blocks):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def night_blocks(timezone: str, start: datetime, end: datetime) -> list[Block]:
    """The hours from 22:00 to 08:00 in the person's own time zone."""
    zone = ZoneInfo(timezone)
    day = start.astimezone(zone).date() - timedelta(days=1)
    last_day = end.astimezone(zone).date()
    blocks = []
    while day <= last_day:
        night_start = datetime.combine(day, DAY_ENDS, zone).astimezone(UTC)
        night_end = datetime.combine(day + timedelta(days=1), DAY_STARTS, zone).astimezone(UTC)
        blocks.append((night_start, night_end))
        day += timedelta(days=1)
    return blocks


def free_slots(busy: list[Block], start: datetime, end: datetime, minutes: int) -> list[Block]:
    """Gaps between busy blocks that last at least `minutes`."""
    slots = []
    cursor = start
    for busy_start, busy_end in merge(busy):
        if busy_end <= start or busy_start >= end:
            continue
        if busy_start - cursor >= timedelta(minutes=minutes):
            slots.append((cursor, busy_start))
        cursor = max(cursor, busy_end)
    if end - cursor >= timedelta(minutes=minutes):
        slots.append((cursor, end))
    return slots
