"""All tunables and paths. Every path to an external tool or data file can be
overridden with an environment variable, so nothing is hard-wired to one machine."""
import os
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo


def _env(name, default):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _tool(env_name, binary):
    """Resolve a tool to an absolute path once. The guard and selfcheck test this
    exact path, not whatever happens to be first on PATH later."""
    explicit = os.environ.get(env_name)
    if explicit:
        return explicit
    found = shutil.which(binary)
    return found or binary


TZ = ZoneInfo(_env("TR_TIMEZONE", "Asia/Jerusalem"))

# Tools
FFMPEG = _tool("TR_FFMPEG", "ffmpeg")
FFPROBE = _tool("TR_FFPROBE", "ffprobe")
OPENSSL = _tool("TR_OPENSSL", "openssl")
GIT = _tool("TR_GIT", "git")
GH = _tool("TR_GH", "gh")

# Data locations
STATE_DIR = Path(_env("TR_STATE_DIR", ".state"))          # checkout of the `state` branch
SITE_DIR = Path(_env("TR_SITE_DIR", "site"))              # what gets deployed to the public host
WORK_DIR = Path(_env("TR_WORK_DIR", "work"))              # scratch for downloads / encodes
PLAN_FILE = Path(_env("TR_PLAN_FILE", "work/plan.json"))
STATE_BRANCH = _env("TR_STATE_BRANCH", "state")

# Public host (GitHub Pages). Example: https://amitfalah.github.io/trial-reels
PUBLIC_BASE_URL = _env("TR_PUBLIC_BASE_URL", "").rstrip("/")

# Meta
GRAPH_VERSION = _env("TR_GRAPH_VERSION", "v23.0")
GRAPH_BASE = _env("TR_GRAPH_BASE", f"https://graph.facebook.com/{GRAPH_VERSION}")
META_APP_ID = os.environ.get("META_APP_ID", "").strip()
META_APP_SECRET = os.environ.get("META_APP_SECRET", "").strip()
IG_USERNAME = _env("TR_IG_USERNAME", "amitfalahh")

# Rules (the four non-negotiables live in selection.py; numbers here)
CATALOG_SINCE = _env("TR_CATALOG_SINCE", "2025-06-01")
MAX_ROUNDS = int(_env("TR_MAX_ROUNDS", "3"))
MIN_GAP_DAYS = int(_env("TR_MIN_GAP_DAYS", "7"))
# cumulative targets: (hour, minute) local -> uploads that must exist today by then
TARGETS = [((10, 0), 3), ((14, 0), 5), ((18, 0), 7)]
GUARD_FINAL_HOUR = int(_env("TR_GUARD_FINAL_HOUR", "19"))
LOCK_TTL_HOURS = float(_env("TR_LOCK_TTL_HOURS", "3"))
DAILY_PUBLISH_LIMIT = 100

# Encoding
X264_PRESET = _env("TR_X264_PRESET", "veryfast")
X264_CRF = _env("TR_X264_CRF", "18")
TARGET_W, TARGET_H = 1080, 1920

# Alerts
ALERT_EMAIL_TO = os.environ.get("ALERT_EMAIL_TO", "")
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(_env("SMTP_PORT", "465"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
