"""Opening-hours evaluation for Fuel Finder forecourts."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from .const import WEEKDAYS


def _parse(value: Any) -> tuple[int, int] | None:
    if not isinstance(value, str) or ":" not in value:
        return None
    parts = value.strip().split(":")
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (0 <= h <= 24 and 0 <= m < 60):
        return None
    return h, m


def _day_interval(day: datetime, info: dict[str, Any]) -> tuple[datetime, datetime] | None:
    start_of_day = datetime.combine(day.date(), time(0), day.tzinfo)
    if info.get("is_24_hours"):
        return start_of_day, start_of_day + timedelta(days=1)
    o, c = _parse(info.get("open")), _parse(info.get("close"))
    if o is None or c is None:
        return None
    opens = start_of_day + timedelta(hours=o[0], minutes=o[1])
    closes = start_of_day + timedelta(hours=c[0], minutes=c[1])
    if o == c:  # e.g. 00:00-00:00 is used for 24h
        return start_of_day, start_of_day + timedelta(days=1)
    if closes <= opens:  # past midnight
        closes += timedelta(days=1)
    return opens, closes


def opening_status(opening_times: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Return is_open / opens_at / closes_at for local `now` (tz-aware)."""
    days = (opening_times or {}).get("usual_days") or {}
    result: dict[str, Any] = {
        "is_open": None,
        "is_24_hours": False,
        "today": None,
        "opens_at": None,
        "closes_at": None,
    }
    if not days:
        return result

    intervals: list[tuple[datetime, datetime]] = []
    all_24 = True
    for offset in range(-1, 8):
        day = now + timedelta(days=offset)
        info = days.get(WEEKDAYS[day.weekday()]) or {}
        iv = _day_interval(day, info)
        if offset in range(0, 7) and not (iv and iv[1] - iv[0] >= timedelta(days=1)):
            all_24 = False
        if offset == 0:
            if iv is None:
                result["today"] = "Closed"
            elif iv[1] - iv[0] >= timedelta(days=1):
                result["today"] = "24 hours"
            else:
                result["today"] = f"{iv[0]:%H:%M}–{iv[1]:%H:%M}"
        if iv:
            intervals.append(iv)

    # merge touching/overlapping intervals
    intervals.sort()
    merged: list[list[datetime]] = []
    for s, e in intervals:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    result["is_24_hours"] = all_24
    result["is_open"] = False
    for s, e in merged:
        if s <= now < e:
            result["is_open"] = True
            if not all_24:
                result["closes_at"] = e
            break
    if not result["is_open"]:
        upcoming = [s for s, _ in merged if s > now]
        result["opens_at"] = min(upcoming) if upcoming else None
    return result
