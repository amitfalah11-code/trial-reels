import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

os.environ["TR_STORE_OFFLINE"] = "1"

from trial_reels import config  # noqa: E402

FFMPEG = config.FFMPEG


def israel(y, mo, d, h=12, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=config.TZ)


class TempState:
    """A throwaway git repo standing in for the state branch."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = (config.STATE_DIR, config.WORK_DIR, config.SITE_DIR, config.PLAN_FILE)
        config.STATE_DIR = root / "state"
        config.WORK_DIR = root / "work"
        config.SITE_DIR = root / "site"
        config.PLAN_FILE = root / "work" / "plan.json"
        config.STATE_DIR.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "state", str(config.STATE_DIR)], check=True)
        return root

    def __exit__(self, *a):
        config.STATE_DIR, config.WORK_DIR, config.SITE_DIR, config.PLAN_FILE = self.old
        self.tmp.cleanup()


def item(sc, posted="2024-06-01T10:00:00+00:00", views=100, mid=None):
    return {"shortcode": sc, "media_id": mid or f"id_{sc}", "posted_at": posted, "views": views,
            "caption": f"cap {sc}"}


def upload(date, rnd=1):
    return {"date": date, "at": f"{date}T08:00:00+00:00", "round": rnd, "media_id": "m", "container_id": "c",
            "shortcode": None, "trial_verified": True}


def make_video(path, w, h, seconds=4, text=True):
    vf = f"testsrc2=size={w}x{h}:rate=30:duration={seconds}"
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", vf,
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    if text:
        cmd += ["-vf", f"drawtext=text='BURNED CAPTION 123':fontsize={max(14, w // 18)}:fontcolor=white:"
                       f"box=1:boxcolor=black@0.6:x=(w-tw)/2:y=h*0.75"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 and text:
        return make_video(path, w, h, seconds, text=False)
    r.check_returncode() if hasattr(r, "check_returncode") else None
    return path
