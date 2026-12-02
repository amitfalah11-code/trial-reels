"""The single selection function. The agent uses it to choose what to upload,
the guard uses the very same function to ask "is anything overdue?"."""
from dataclasses import dataclass
from datetime import datetime, date

from . import config
from .state import local_date, uploads_today


@dataclass
class Candidate:
    key: str
    shortcode: str
    media_id: str
    round_no: int
    views: int
    caption: str


def target_for(now: datetime) -> int:
    """Cumulative target: how many uploads must exist today by `now`."""
    local = now.astimezone(config.TZ)
    hm = (local.hour, local.minute)
    t = 0
    for (h, m), n in config.TARGETS:
        if hm >= (h, m):
            t = n
    return t


def _days(a: date, b: date) -> int:
    return (a - b).days


def eligible(catalog, st, now: datetime):
    """All reels allowed to go up right now, best first."""
    today = local_date(now)
    excluded = {k.lower() for k in st.get("excluded", [])}
    excluded |= set(st.get("unavailable", {}))   # Instagram serves no file for these
    out = []
    for k, item in catalog["items"].items():
        if k in excluded:                                   # 1. manually removed
            continue
        ups = st["uploads"].get(k, [])
        if len(ups) >= config.MAX_ROUNDS:                   # 2. finished all rounds
            continue
        last_dates = [date.fromisoformat(u["date"]) for u in ups]
        posted = local_date(datetime.fromisoformat(item["posted_at"]))
        last = max(last_dates + [posted])                   # 3. 7-day window, counted from the
        if _days(today, last) < config.MIN_GAP_DAYS:        #    last upload AND the feed post
            continue                                        #    (also guarantees max 1/day)
        out.append(Candidate(k, item["shortcode"], item["media_id"], len(ups) + 1,
                             int(item.get("views") or 0), item.get("caption") or ""))
    # fewest uploads first, then strongest by views
    out.sort(key=lambda c: (c.round_no, -c.views, c.key))
    return out


def due_now(catalog, st, now: datetime):
    """What should be uploaded now to reach the cumulative target."""
    need = max(0, target_for(now) - uploads_today(st, now))
    if need == 0:
        return []
    return eligible(catalog, st, now)[:need]
