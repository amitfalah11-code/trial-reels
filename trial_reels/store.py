"""Durable storage on the `state` git branch (checked out at config.STATE_DIR).

Every write is a commit + push. A rejected push means someone else wrote first:
we rebase and retry. The lock uses the same mechanism, which makes it a real
compare-and-swap that any other run (agent, guard, test) can see."""
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone

from . import config


class StateError(RuntimeError):
    pass


def _git(*args, check=True):
    r = subprocess.run([config.GIT, "-C", str(config.STATE_DIR), *args],
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise StateError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r


def _remote_enabled():
    return os.environ.get("TR_STORE_OFFLINE") != "1"


def pull():
    if _remote_enabled():
        _git("pull", "--rebase", "--quiet", "origin", config.STATE_BRANCH)


def read_json(name, required=True):
    p = config.STATE_DIR / name
    if not p.exists():
        if required:
            raise StateError(f"{name} is missing from the state branch")
        return None
    raw = p.read_text(encoding="utf-8").strip()
    if not raw:
        raise StateError(f"{name} is empty")
    return json.loads(raw)


def write_json(name, data, message, delete=False):
    """Write (or delete) one file and push. Retries on concurrent pushes."""
    p = config.STATE_DIR / name
    for attempt in range(6):
        if delete:
            if p.exists():
                p.unlink()
        else:
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(tmp, p)
        _git("add", "-A")
        if not _git("diff", "--cached", "--quiet", check=False).returncode:
            return  # nothing changed
        _git("-c", "user.name=trial-reels-bot", "-c", "user.email=bot@users.noreply.github.com",
             "commit", "-q", "-m", message)
        if not _remote_enabled():
            return
        r = _git("push", "-q", "origin", f"HEAD:{config.STATE_BRANCH}", check=False)
        if r.returncode == 0:
            return
        # someone else pushed: drop our commit, take theirs, re-apply
        _git("reset", "-q", "--hard", "HEAD~1")
        _git("pull", "--rebase", "--quiet", "origin", config.STATE_BRANCH)
        time.sleep(1 + attempt)
    raise StateError(f"could not push {name} after retries")


# ---------------------------------------------------------------- lock
LOCK = "lock.json"


def _now():
    return datetime.now(timezone.utc)


def lock_status():
    """Returns (held_and_fresh: bool, info: dict|None)."""
    pull()
    info = read_json(LOCK, required=False)
    if not info:
        return False, None
    expires = datetime.fromisoformat(info["expires"])
    return expires > _now(), info


def acquire_lock(owner):
    """Atomic: the lock commit only lands if nobody else's lock commit did.
    Returns a token, or None if a fresh lock is held by someone else."""
    token = uuid.uuid4().hex
    for _ in range(4):
        fresh, info = lock_status()
        if fresh:
            return None
        data = {"owner": owner, "token": token, "acquired": _now().isoformat(),
                "expires": (_now() + timedelta(hours=config.LOCK_TTL_HOURS)).isoformat(),
                "run": os.environ.get("GITHUB_RUN_ID", "local")}
        p = config.STATE_DIR / LOCK
        p.write_text(json.dumps(data, indent=1), encoding="utf-8")
        _git("add", LOCK)
        _git("-c", "user.name=trial-reels-bot", "-c", "user.email=bot@users.noreply.github.com",
             "commit", "-q", "-m", f"lock: {owner}")
        if not _remote_enabled():
            return token
        r = _git("push", "-q", "origin", f"HEAD:{config.STATE_BRANCH}", check=False)
        if r.returncode == 0:
            return token
        _git("reset", "-q", "--hard", "HEAD~1")
        time.sleep(2)
    return None


def release_lock(token):
    pull()
    info = read_json(LOCK, required=False)
    if info and info.get("token") == token:
        write_json(LOCK, None, "unlock", delete=True)
