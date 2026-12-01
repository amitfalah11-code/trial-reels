"""The guard, one hour after each agent run (11:00, 15:00, 19:00).

It does not compare a count to 7. It asks the agent's own selection function
whether anything that should be up by now is still waiting. End of a cycle, or
a day where every reel is inside its 7-day window, has no candidates: fine.

It never touches anything while a fresh lock is held."""
import subprocess
import sys
import traceback
from datetime import datetime, timedelta, timezone

from . import alerts, config, gh, meta, selection, state, store
from .agent import now_utc


def diagnose_tools():
    problems = []
    for name, path, arg in [("ffmpeg", config.FFMPEG, "-version"), ("ffprobe", config.FFPROBE, "-version"),
                            ("openssl", config.OPENSSL, "version"), ("git", config.GIT, "--version"),
                            ("gh", config.GH, "--version")]:
        try:
            r = subprocess.run([path, arg], capture_output=True, text=True)
            ok = r.returncode == 0
        except OSError:
            ok = False
        print(f"{'ok  ' if ok else 'FAIL'} {name} at {path}")
        if not ok:
            problems.append(f"הכלי {name} לא עובד בנתיב {path}")
    return problems


def storage_selftest():
    """Write-and-delete test file round trip. Self-repair: redeploy once."""
    for attempt in (1, 2):
        concl, run_id = gh.run_and_wait("storage-test.yml", timeout=1800)
        print(f"storage test attempt {attempt}: {concl} (run {run_id})")
        if concl == "success":
            return None
    return f"בדיקת האחסון הציבורי נכשלה פעמיים (ריצה {run_id}). ייתכן ש-GitHub Pages כבוי או לא ציבורי."


def monitor_alive(now):
    runs = gh.api(f"repos/{config.GITHUB_REPOSITORY}/actions/workflows/monitor.yml/runs?per_page=5")
    for r in runs.get("workflow_runs", []):
        if r.get("conclusion") == "success":
            t = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            return now - t < timedelta(hours=30)
    return False


def run():
    now = now_utc()
    fresh, info = store.lock_status()
    if fresh:
        print(f"agent is running (lock by {info.get('owner')} run {info.get('run')}): leaving quietly")
        return 0

    faults = diagnose_tools()
    st = cat = None
    try:
        st, cat = state.load_state(), state.load_catalog()
    except store.StateError as e:
        faults.append(f"קריאת המצב נכשלה: {e}")
    token_ok = False
    try:
        meta.check_token(meta.load_token())
        token_ok = True
    except Exception as e:
        faults.append(f"הטוקן של מטא לא עובד: {e}. צריך להריץ שוב את bootstrap עם טוקן קצר חדש.")
    f = storage_selftest()
    if f:
        faults.append(f)
    try:
        from .monitor import load_registry
        mon = next(a for a in load_registry() if a["workflow"] == "monitor.yml")
        installed = datetime.fromisoformat(mon["installed"])
        if now - installed > timedelta(hours=30) and not monitor_alive(now):
            faults.append("סוכן הניטור לא רץ בהצלחה ב-30 השעות האחרונות.")
    except Exception as e:
        print(f"::warning::monitor check skipped: {e}")

    # gap: same selection function as the agent
    gap = []
    if st is not None and token_ok:
        gap = selection.due_now(cat, st, now)
        attempts = 0
        while gap and attempts < 2:
            attempts += 1
            print(f"gap of {len(gap)} vs target {selection.target_for(now)}: running the agent (attempt {attempts})")
            concl, run_id = gh.run_and_wait("agent.yml", timeout=3600)
            print(f"agent run {run_id}: {concl}")
            store.pull()
            st = state.load_state()
            gap = selection.due_now(cat, st, now_utc())
            if gap and concl != "success":
                faults.append(f"הרצה חוזרת של הסוכן נכשלה (ריצה {run_id}).")
                break

        # quiet day: no uploads and no candidates -> full-path test, the day breakage hides
        if state.uploads_today(st, now) == 0 and not selection.eligible(cat, st, now):
            concl, run_id = gh.run_and_wait("e2e.yml", timeout=3600)
            print(f"full-path test on a quiet day: {concl} (run {run_id})")
            if concl != "success":
                faults.append(f"מבחן המסלול המלא נכשל ביום שקט (ריצה {run_id}).")

    local_hour = now.astimezone(config.TZ).hour
    run_url = f"https://github.com/{config.GITHUB_REPOSITORY}/actions"
    if faults:
        alerts.send("fault", "\n".join(f"- {x}" for x in faults) + f"\n\n{run_url}", now)
    elif gap and local_hour >= config.GUARD_FINAL_HOUR:
        alerts.send("gap", f"אחרי ההרצה האחרונה של היום נשארו {len(gap)} רילסים שהיו צריכים לעלות: "
                           f"{', '.join(c.shortcode for c in gap)}.\n\n{run_url}", now)
    elif gap:
        print(f"gap of {len(gap)} before the last run: not an alert, the next run will fill it")
    print(f"guard done: faults={len(faults)} gap={len(gap)}")
    return 0


def main():
    try:
        return run()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
