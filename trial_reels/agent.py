"""The uploader. Runs as three workflow steps around the Pages deploy:

  prepare  lock, intake, select, fetch fresh URLs, download, build variants into site/
  (workflow deploys site/ in one action)
  publish  HEAD-verify each file, create container, publish, verify trial, record
  release  lock off (always runs)

Success is the process exit code, decided in one place: main()."""
import json
import os
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import alerts, catalog as catalog_mod, config, meta, selection, state, storage, store, video

LOCK_TOKEN_FILE = Path(os.environ.get("TR_LOCK_TOKEN_FILE", "work/lock_token"))


def _out(name, value):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a") as f:
            f.write(f"{name}={value}\n")
    print(f"[output] {name}={value}")


def _summary(text):
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def now_utc():
    override = os.environ.get("TR_NOW")          # tests only
    return datetime.fromisoformat(override) if override else datetime.now(timezone.utc)


# ------------------------------------------------------------------ prepare
def prepare():
    config.WORK_DIR.mkdir(parents=True, exist_ok=True)
    tok_lock = store.acquire_lock("agent")
    if not tok_lock:
        print("lock is held by another run: nothing to do")
        _out("busy", "true")
        _out("has_work", "false")
        return 0
    LOCK_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOCK_TOKEN_FILE.write_text(tok_lock)
    _out("busy", "false")

    now = now_utc()
    st = state.load_state()
    cat = state.load_catalog()
    tok = meta.load_token()

    today = state.local_date(now).isoformat()
    if st.get("last_intake") != today:
        added = catalog_mod.ingest_new(tok, cat, st)
        if added is not None:
            if added:
                state.save_catalog(cat, f"intake: +{len(added)} {' '.join(added)}")
                print(f"intake: added {added}")
            st["last_intake"] = today
            state.save_state(st, "intake: done for today")

    need = max(0, selection.target_for(now) - state.uploads_today(st, now))
    print(f"target {selection.target_for(now)}, uploaded today {state.uploads_today(st, now)}, need {need}")
    storage.reset_site()
    plan = {"created": now.isoformat(), "items": [], "errors": []}
    if need:
        quota = meta.publishing_quota(tok)
        if quota is not None and quota + need > config.DAILY_PUBLISH_LIMIT:
            raise RuntimeError(f"publishing quota would be exceeded ({quota} used)")
        for c in selection.eligible(cat, st, now):
            if len(plan["items"]) >= need:
                break
            try:
                src = video.download(meta.fresh_media_url(tok, c.media_id),
                                     config.WORK_DIR / f"{c.key}.src.mp4")
                out = config.WORK_DIR / f"{c.key}.r{c.round_no}.mp4"
                info = video.build_variant(src, c.round_no, out)
                name = f"{c.key}-r{c.round_no}-{int(time.time())}.mp4"
                rel = storage.place(out, name)
                plan["items"].append({"key": c.key, "shortcode": c.shortcode, "round": c.round_no,
                                      "rel": rel, "size": out.stat().st_size, "caption": c.caption,
                                      "views": c.views, "video": info})
                print(f"prepared {c.shortcode} round {c.round_no} "
                      f"{info['source']['width']}x{info['source']['height']} -> "
                      f"{info['output']['width']}x{info['output']['height']}")
                src.unlink(missing_ok=True)
            except meta.MetaError as e:
                if "no media_url" in str(e):
                    # Instagram withholds the file (typically licensed music): permanent,
                    # so take it out of rotation instead of retrying it every day
                    st.setdefault("unavailable", {})[c.key] = f"{now.date()}: no media_url"
                    state.save_state(st, f"unavailable: {c.shortcode} (no media_url)")
                    print(f"::notice::{c.shortcode} has no downloadable file; removed from rotation")
                else:
                    plan["errors"].append(f"{c.shortcode}: {e}")
                    print(f"::warning::skip {c.shortcode}: {e}")
            except Exception as e:  # one bad reel must not block the others
                plan["errors"].append(f"{c.shortcode}: {e}")
                print(f"::warning::skip {c.shortcode}: {e}")
    config.PLAN_FILE.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    _out("has_work", "true" if plan["items"] else "false")
    if plan["errors"]:
        print(f"::warning::prepared {len(plan['items'])} of {need}; errors: {plan['errors']}")
    # with items, publish() runs and reports the errors in its exit code;
    # with no items at all, this is the step that must fail
    return 1 if (plan["errors"] and not plan["items"]) else 0


# ------------------------------------------------------------------ publish
def publish():
    plan = json.loads(config.PLAN_FILE.read_text())
    if not plan["items"]:
        return 0
    tok = meta.load_token()
    store.pull()
    st = state.load_state()
    cat = state.load_catalog()
    failures = list(plan["errors"])
    rows = []
    for it in plan["items"]:
        now = now_utc()
        # re-derive from state: never upload something that is no longer due
        still = {c.key: c for c in selection.eligible(cat, st, now)}
        if it["key"] not in still or still[it["key"]].round_no != it["round"]:
            print(f"skip {it['shortcode']}: no longer eligible")
            continue
        if state.uploads_today(st, now) >= selection.target_for(now):
            print("target already met")
            break
        url = storage.public_url(it["rel"])
        ok, head = storage.verify_public(url, it["size"])
        if not ok:
            failures.append(f"{it['shortcode']}: public URL check failed {head}")
            continue
        try:
            cid = meta.create_container(tok, url, it["caption"])
            media_id = meta.publish(tok, cid)
        except meta.MetaError as e:
            failures.append(f"{it['shortcode']}: {e}")
            continue
        state.record_upload(st, it["key"], now=now, round_no=it["round"], media_id=media_id,
                            container_id=cid)
        state.save_state(st, f"upload {it['shortcode']} r{it['round']} -> {media_id}")
        check = _verify_trial(tok, media_id)
        rec = st["uploads"][it["key"]][-1]
        rec["shortcode"] = check.get("shortcode")
        rec["trial_verified"] = check.get("is_shared_to_feed") is False
        state.save_state(st, f"verify {media_id} trial={rec['trial_verified']}")
        rows.append((it["shortcode"], it["round"], media_id, check.get("is_shared_to_feed"),
                     check.get("permalink"), it["video"]["output"]))
        if not rec["trial_verified"]:
            failures.append(f"{it['shortcode']}: media {media_id} is_shared_to_feed="
                            f"{check.get('is_shared_to_feed')}")
            alerts.send("feed", f"הריל {it['shortcode']} (סבב {it['round']}) עלה כמדיה {media_id} "
                                f"ו-is_shared_to_feed חזר {check.get('is_shared_to_feed')}.\n"
                                f"{check.get('permalink')}\nכדאי לבדוק באפליקציה.")
    _summary("| ריל מקור | סבב | מדיה חדשה | is_shared_to_feed | רזולוציה | קישור |\n|---|---|---|---|---|---|")
    for sc, rnd, mid, feed, link, o in rows:
        _summary(f"| {sc} | {rnd} | {mid} | {feed} | {o['width']}x{o['height']} | {link} |")
    _summary(f"\nהיום הועלו {state.uploads_today(st, now_utc())} מתוך יעד {selection.target_for(now_utc())}")
    met = state.uploads_today(st, now_utc()) >= selection.target_for(now_utc())
    for f in failures:
        print(f"::error::{f}" if not met or "is_shared_to_feed" in f else f"::warning::{f}")
    # a skipped reel that another one replaced is not a failure; a missed target or
    # a reel that reached the feed is
    hard = [f for f in failures if "is_shared_to_feed" in f]
    return 1 if (hard or (failures and not met)) else 0


def _verify_trial(tok, media_id, tries=6):
    d = {}
    for i in range(tries):
        d = meta.trial_check(tok, media_id)
        if "is_shared_to_feed" in d:
            return d
        time.sleep(10)
    return d


# ------------------------------------------------------------------ release
def release():
    if LOCK_TOKEN_FILE.exists():
        store.release_lock(LOCK_TOKEN_FILE.read_text().strip())
    return 0


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    fn = {"prepare": prepare, "publish": publish, "release": release}.get(cmd)
    if not fn:
        print("usage: python -m trial_reels.agent prepare|publish|release")
        return 2
    try:
        return fn()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
