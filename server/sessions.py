"""Trading sessions inside each UTC day: Asia, London and New York.

Asia      00:00 UTC        -> London open (08:00 London time)
London    London open      -> New York open (09:30 New York time)
New York  New York open    -> 24:00 UTC

The opens follow daylight saving time in London and New York. Same rules as frontend/src/sessions.ts.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import lru_cache

import polars as pl

DAY_S = 86_400


def _sunday(year: int, month: int, n: int) -> int:
    """Day of month of the n-th (1-based) or last (n = -1) Sunday."""
    days = [d for d in range(1, calendar.monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == 6]
    return days[-1] if n < 0 else days[n - 1]


@lru_cache(maxsize=4096)
def opens(day_index: int) -> tuple[int, int]:
    """(London open, New York open) of a UTC day, in seconds after 00:00 UTC."""
    d = date(1970, 1, 1) + timedelta(days=day_index)
    key = (d.month, d.day)
    bst = (3, _sunday(d.year, 3, -1)) <= key < (10, _sunday(d.year, 10, -1))
    edt = (3, _sunday(d.year, 3, 2)) <= key < (11, _sunday(d.year, 11, 1))
    return (7 if bst else 8) * 3600, int((13.5 if edt else 14.5) * 3600)


def session_start(t: pl.Expr, frame_days: list[int]) -> pl.Expr:
    """Start (unix seconds) of the session that second `t` falls in. `frame_days` = UTC day indexes that occur."""
    lo = {d: opens(d)[0] for d in frame_days}
    ny = {d: opens(d)[1] for d in frame_days}
    day = t // DAY_S
    sec = t - day * DAY_S
    lo_s = day.replace_strict(lo, return_dtype=pl.Int64)
    ny_s = day.replace_strict(ny, return_dtype=pl.Int64)
    return (
        pl.when(sec < lo_s).then(day * DAY_S)
        .when(sec < ny_s).then(day * DAY_S + lo_s)
        .otherwise(day * DAY_S + ny_s)
    )
