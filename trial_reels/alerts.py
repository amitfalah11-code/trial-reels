"""Alerts to Amit. Exactly three kinds, at most one per kind per day:
  fault  - something broke and self-repair did not fix it
  gap    - uploads still missing after the day's last run
  feed   - a reel reached the feed instead of staying a trial reel
A fault cancels the same day's gap alert (one problem, one email).

Delivery: an issue in the repo (GitHub emails the owner), plus SMTP mail when
SMTP_* secrets are set."""
import json
import smtplib
import subprocess
from datetime import datetime, timezone
from email.message import EmailMessage

from . import config, store
from .state import local_date

FILE = "alerts.json"
TITLES = {"fault": "תקלה בסוכן הטרייל רילס", "gap": "חסרות העלאות היום",
          "feed": "ריל הגיע לפיד במקום להישאר טרייל"}


def _load():
    return store.read_json(FILE, required=False) or {}


def already_sent(kind, now=None):
    now = now or datetime.now(timezone.utc)
    return kind in _load().get(local_date(now).isoformat(), [])


def send(kind, body, now=None):
    """Returns True if an alert went out, False if today's alert of this kind already did."""
    assert kind in TITLES
    now = now or datetime.now(timezone.utc)
    day = local_date(now).isoformat()
    data = _load()
    sent = data.get(day, [])
    if kind in sent:
        return False
    if kind == "gap" and "fault" in sent:
        return False
    title = f"{TITLES[kind]} – {day}"
    _deliver(title, body)
    sent.append(kind)
    data[day] = sent
    data = {d: data[d] for d in sorted(data)[-40:]}  # keep ~40 days
    store.write_json(FILE, data, f"alert: {kind}")
    return True


def _deliver(title, body):
    delivered = False
    if config.GITHUB_REPOSITORY:
        r = subprocess.run([config.GH, "issue", "create", "--repo", config.GITHUB_REPOSITORY,
                            "--title", title, "--body", body], capture_output=True, text=True)
        delivered = r.returncode == 0
        if not delivered:
            print(f"::warning::issue create failed: {r.stderr.strip()[:200]}")
    if config.SMTP_HOST and config.ALERT_EMAIL_TO:
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = config.SMTP_USER
        msg["To"] = config.ALERT_EMAIL_TO
        msg.set_content(body)
        with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
            s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        delivered = True
    if not delivered:
        raise RuntimeError(f"alert could not be delivered: {title}")


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1)
