"""Thin wrapper over the gh CLI for dispatching a workflow and waiting for it."""
import json
import subprocess
import time
import uuid

from . import config


def _gh(*args):
    r = subprocess.run([config.GH, *args, "--repo", config.GITHUB_REPOSITORY],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def api(path):
    r = subprocess.run([config.GH, "api", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh api {path} failed: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


def run_and_wait(workflow, timeout=3600, **inputs):
    """Dispatch `workflow` and block until it finishes. Returns conclusion string."""
    rid = uuid.uuid4().hex[:10]
    args = ["workflow", "run", workflow, "--ref", "main", "-f", f"request_id={rid}"]
    for k, v in inputs.items():
        args += ["-f", f"{k}={v}"]
    _gh(*args)
    deadline = time.time() + timeout
    run_id = None
    while time.time() < deadline:
        time.sleep(15)
        if run_id is None:
            runs = json.loads(_gh("run", "list", "--workflow", workflow, "--limit", "20",
                                  "--json", "databaseId,displayTitle"))
            for r in runs:
                if rid in (r.get("displayTitle") or ""):
                    run_id = r["databaseId"]
                    break
            continue
        r = json.loads(_gh("run", "view", str(run_id), "--json", "status,conclusion"))
        if r["status"] == "completed":
            return r["conclusion"], run_id
    return "timeout", run_id
