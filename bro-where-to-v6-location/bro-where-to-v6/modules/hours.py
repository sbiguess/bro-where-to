"""Read OpenStreetMap `opening_hours` (the common patterns) and check if a place is open.

Anything we can't understand (seasons, sunrise/sunset rules, ...) is treated as
'unknown', and unknown never excludes a place."""
import re
from functools import lru_cache

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TIME = r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}"
_RULE = re.compile(
    rf"^(?P<days>[A-Za-z][A-Za-z,\- ]*?)?\s*(?P<times>off|closed|{_TIME}(?:\s*,\s*{_TIME})*)$", re.I
)


def _minutes(hhmm):
    hours, minutes = hhmm.strip().split(":")
    return int(hours) * 60 + int(minutes)


def _expand_days(spec):
    days = set()
    for token in spec.replace(" ", "").split(","):
        if not token or token.upper() in ("PH", "SH"):
            continue
        if "-" in token:
            first, last = (DAYS.index(t.title()) for t in token.split("-"))
            i = first
            while True:
                days.add(i)
                if i == last:
                    break
                i = (i + 1) % 7
        else:
            days.add(DAYS.index(token.title()))
    return days


@lru_cache(maxsize=4096)
def parse_opening_hours(text):
    """-> {weekday(0=Mon): [(start_min, end_min), ...]} or None if not understood."""
    if not text:
        return None
    text = text.strip()
    if text == "24/7":
        return {d: [(0, 1440)] for d in range(7)}
    if any(m in text for m in _MONTHS) or re.search(r"sunrise|sunset|dawn|dusk|week|\[|\+|easter", text, re.I):
        return None
    result, saw_rule = {}, False
    for raw in text.split(";"):
        rule = raw.strip()
        if not rule:
            continue
        match = _RULE.match(rule)
        if not match:
            return None
        days_spec = (match.group("days") or "").strip()
        try:
            days = _expand_days(days_spec) if days_spec else set(range(7))
        except ValueError:
            return None
        if days_spec and not days:  # a rule only about public holidays
            continue
        times = match.group("times").lower()
        if times in ("off", "closed"):
            ranges = []
        else:
            ranges = [(_minutes(a), _minutes(b)) for a, b in (pair.split("-") for pair in times.split(","))]
        for d in days:
            result[d] = ranges
        saw_rule = True
    if not saw_rule:
        return None
    return {d: result.get(d, []) for d in range(7)}


def is_open(parsed, weekday, minute):
    if parsed is None:
        return None
    for start, end in parsed.get(weekday, []):
        if end > start:
            if start <= minute < end:
                return True
        elif minute >= start:  # overnight range such as 18:00-02:00
            return True
    for start, end in parsed.get((weekday - 1) % 7, []):  # after-midnight part of yesterday's range
        if end <= start and minute < end:
            return True
    return False


def open_at(text, weekday, time_str, duration=60):
    """True / False / None (unknown). Needs the place open at the start AND `duration` minutes later."""
    parsed = parse_opening_hours(text)
    if parsed is None or weekday is None:
        return None
    start = _minutes(time_str)
    end = min(start + duration, 1439)
    return bool(is_open(parsed, weekday, start) and is_open(parsed, weekday, end))
