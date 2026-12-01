"""Catalog + upload history. Everything is keyed by the reel's Instagram shortcode
(lower-cased), never by its position in a list: the catalog grows and reorders,
history must stay glued to the right video."""
from datetime import datetime

from . import config, store

CATALOG = "catalog.json"
STATE = "state.json"


def key(shortcode: str) -> str:
    return shortcode.strip().lower()


def load_catalog():
    cat = store.read_json(CATALOG)
    items = cat.get("items") if isinstance(cat, dict) else None
    if not items:
        raise store.StateError("catalog is empty: refusing to run")
    return cat


def load_state():
    st = store.read_json(STATE)
    if not isinstance(st, dict) or not st.get("initialized_at") or "uploads" not in st:
        # An empty state that passes as valid would restart every reel from round 1.
        raise store.StateError("state.json is empty or invalid: refusing to run")
    st.setdefault("excluded", [])
    return st


def save_state(st, message):
    store.write_json(STATE, st, message)


def save_catalog(cat, message):
    store.write_json(CATALOG, cat, message)


def local_date(dt: datetime):
    return dt.astimezone(config.TZ).date()


def uploads_today(st, now):
    today = local_date(now).isoformat()
    return sum(1 for ups in st["uploads"].values() for u in ups if u["date"] == today)


def own_upload_ids(st):
    ids = set()
    for ups in st["uploads"].values():
        for u in ups:
            for f in ("media_id", "container_id"):
                if u.get(f):
                    ids.add(str(u[f]))
    return ids


def record_upload(st, k, *, now, round_no, media_id, container_id, shortcode=None):
    st["uploads"].setdefault(k, []).append({
        "date": local_date(now).isoformat(),
        "at": now.isoformat(),
        "round": round_no,
        "media_id": media_id,
        "container_id": container_id,
        "shortcode": shortcode,
        "trial_verified": None,
    })
