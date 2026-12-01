"""Building the catalog once, and the daily intake of new reels."""
from datetime import datetime, timezone

from . import config, meta
from .state import key, own_upload_ids


def _ts(m):
    return datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")


def _own_shortcodes(st):
    return {key(u["shortcode"]) for ups in st["uploads"].values() for u in ups if u.get("shortcode")}


def _acceptable(m, st, known):
    if not meta.is_reel(m):
        return False
    if m.get("is_shared_to_feed") is False:      # a trial reel (ours or made in the app)
        return False
    if str(m["id"]) in own_upload_ids(st):
        return False
    k = key(m["shortcode"])
    return k not in known and k not in _own_shortcodes(st)


def _entry(tok, m):
    return {"shortcode": m["shortcode"], "media_id": m["id"], "posted_at": _ts(m).isoformat(),
            "views": meta.views(tok, m["id"]), "caption": m.get("caption") or "",
            "permalink": m.get("permalink")}


def build_full(tok, st):
    since = datetime.fromisoformat(config.CATALOG_SINCE).replace(tzinfo=timezone.utc)
    items = {}
    for m in meta.iter_media(tok):
        if _ts(m) < since:
            break
        if _acceptable(m, st, items.keys()):
            items[key(m["shortcode"])] = _entry(tok, m)
    return items


def ingest_new(tok, catalog, st, pages=2):
    """Adds new feed reels. Returns list of added keys. Any error, or an empty
    scan, leaves the catalog untouched (returns None)."""
    try:
        recent = list(meta.iter_media(tok, max_pages=pages))
    except meta.MetaError as e:
        print(f"::warning::intake skipped, scan failed: {e}")
        return None
    if not recent:
        print("::warning::intake skipped, scan returned nothing")
        return None
    known = set(catalog["items"].keys())
    added = []
    for m in recent:
        if _acceptable(m, st, known):
            k = key(m["shortcode"])
            catalog["items"][k] = _entry(tok, m)
            known.add(k)
            added.append(k)
    return added
