"""Full-path test on one reel, stopping one line before publish.

  prepare: read state (read-only), token, fresh URL, download, probe, upscale,
           encode into site/   -> workflow deploys site/
  finish:  public HEAD with size compare, create_container() up to FINISHED.

It calls the production functions themselves (meta.create_container is the
same function the agent uses), and never writes state, catalog or lock."""
import json
import sys
import traceback

from . import config, meta, selection, state, storage, video
from .agent import now_utc

PLAN = config.WORK_DIR / "e2e.json"


def prepare():
    config.WORK_DIR.mkdir(parents=True, exist_ok=True)
    st = state.load_state()
    cat = state.load_catalog()
    tok = meta.load_token()
    meta.check_token(tok)
    # candidates: eligible ones first, then the newest catalog items; skip any that
    # Instagram serves no file for (the agent takes those out of rotation itself)
    cands = [(c.key, c.media_id, c.round_no, c.shortcode) for c in selection.eligible(cat, st, now_utc())]
    for k, item in sorted(cat["items"].items(), key=lambda kv: kv[1]["posted_at"], reverse=True):
        if k not in st.get("unavailable", {}):
            cands.append((k, item["media_id"], 3, item["shortcode"]))
    url = None
    for k, media_id, rnd, sc in cands[:8]:
        try:
            url = meta.fresh_media_url(tok, media_id)
            break
        except meta.MetaError as e:
            print(f"e2e: {sc} has no file ({e}), trying the next reel")
    if not url:
        raise RuntimeError("no reel with a downloadable file among 8 candidates")
    rnd = 3 if rnd == 1 else rnd   # prefer a re-encoding round so ffmpeg runs for real
    src = video.download(url, config.WORK_DIR / "e2e.src.mp4")
    out = config.WORK_DIR / "e2e.out.mp4"
    info = video.build_variant(src, rnd, out)
    video.snapshot(src, config.WORK_DIR / "e2e-before.png")
    video.snapshot(out, config.WORK_DIR / "e2e-after.png")
    storage.reset_site()
    rel = storage.place(out, f"e2e-{k}.mp4")
    PLAN.write_text(json.dumps({"shortcode": sc, "round": rnd, "rel": rel,
                                "size": out.stat().st_size, "video": info}, indent=1))
    print(f"e2e prepared {sc} round {rnd}: {info['source']['width']}x{info['source']['height']} "
          f"-> {info['output']['width']}x{info['output']['height']} upscaled={info['upscaled']}")
    return 0


def finish():
    p = json.loads(PLAN.read_text())
    url = storage.public_url(p["rel"])
    ok, head = storage.verify_public(url, p["size"])
    print(f"HEAD {url}: {head}")
    if not ok:
        print("::error::public URL check failed")
        return 1
    tok = meta.load_token()
    cid = meta.create_container(tok, url, "e2e test – not published")
    print(f"container {cid} FINISHED. Stopping before publish (by design).")
    return 0


def main(argv):
    try:
        return {"prepare": prepare, "finish": finish}[argv[1]]()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
