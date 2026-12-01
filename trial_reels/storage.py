"""Public host = GitHub Pages. A deploy publishes the whole `site/` folder in one
action (the workflow does that step). This module prepares the folder and runs
the acceptance test: a HEAD on the public URL with the size compared to what we
deployed. The deploy tool's exit code proves nothing; a live file does."""
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config


def reset_site(placeholder=True):
    if config.SITE_DIR.exists():
        shutil.rmtree(config.SITE_DIR)
    (config.SITE_DIR / "v").mkdir(parents=True)
    if placeholder:
        (config.SITE_DIR / "index.html").write_text("<!doctype html><title>.</title>", encoding="utf-8")
        (config.SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")


def place(local: Path, name: str) -> str:
    """Copy a file into the site and return its public URL path ('v/<name>')."""
    rel = f"v/{name}"
    shutil.copyfile(local, config.SITE_DIR / rel)
    return rel


def public_url(rel: str) -> str:
    if not config.PUBLIC_BASE_URL:
        raise RuntimeError("TR_PUBLIC_BASE_URL is not set")
    return f"{config.PUBLIC_BASE_URL}/{rel}"


def head_size(url):
    req = urllib.request.Request(url, method="HEAD", headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, int(r.headers.get("Content-Length") or -1), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, -1, ""
    except (urllib.error.URLError, TimeoutError):
        return 0, -1, ""


def verify_public(url, expected_size, wait_seconds=240, every=10):
    """True only when the public URL answers 200 with exactly the deployed size."""
    deadline = time.time() + wait_seconds
    last = None
    while True:
        status, size, ctype = head_size(url)
        last = (status, size, ctype)
        if status == 200 and size == expected_size:
            return True, last
        if time.time() >= deadline:
            return False, last
        time.sleep(every)
