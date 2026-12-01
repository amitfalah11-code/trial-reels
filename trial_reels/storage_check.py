"""Storage test used by the guard: write a fresh test file (not an existing
video, those are deleted after every run), deploy, HEAD it with size compare."""
import json
import secrets
import sys

from . import config, storage

PLAN = config.WORK_DIR / "storage-check.json"


def write():
    config.WORK_DIR.mkdir(parents=True, exist_ok=True)
    storage.reset_site()
    payload = secrets.token_hex(2048).encode()
    name = f"healthcheck-{secrets.token_hex(4)}.bin"
    (config.SITE_DIR / "v" / name).write_bytes(payload)
    PLAN.write_text(json.dumps({"rel": f"v/{name}", "size": len(payload)}))
    return 0


def verify():
    p = json.loads(PLAN.read_text())
    ok, head = storage.verify_public(storage.public_url(p["rel"]), p["size"], wait_seconds=300)
    print(f"storage check: ok={ok} head={head}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit({"write": write, "verify": verify}[sys.argv[1]]())
