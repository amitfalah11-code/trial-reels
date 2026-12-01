"""Daily monitor. For every registered agent, every expected slot since its
install date must have a successful run. A scheduled workflow that is not in
the registry is itself an alert."""
import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import alerts, config, gh

REGISTRY = Path(__file__).resolve().parent.parent / "monitoring" / "agents.json"
WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def load_registry(path=REGISTRY):
    return json.loads(Path(path).read_text())["agents"]


def expected_slots(agent, now, days=2):
    installed = datetime.fromisoformat(agent["installed"])
    out = []
    today = now.astimezone(config.TZ).date()
    for back in range(days, -1, -1):
        d = today - timedelta(days=back)
        for s in agent["slots"]:
            h, m = map(int, s.split(":"))
            slot = datetime(d.year, d.month, d.day, h, m, tzinfo=config.TZ)
            # judge only slots after install, and whose window has fully closed
            if slot >= installed and slot + timedelta(hours=agent["window_hours"]) <= now:
                out.append(slot)
    return out


def check_agent(agent, runs, now):
    """runs: list of {created_at: datetime, conclusion: str}. Returns missed slots."""
    missed = []
    for slot in expected_slots(agent, now):
        lo, hi = slot - timedelta(minutes=15), slot + timedelta(hours=agent["window_hours"])
        if not any(lo <= r["created_at"] <= hi and r["conclusion"] == "success" for r in runs):
            missed.append(slot)
    return missed


def unregistered(agents, wf_dir=WORKFLOWS):
    registered = {a["workflow"] for a in agents}
    out = []
    for f in sorted(Path(wf_dir).glob("*.yml")):
        if "schedule:" in f.read_text() and f.name not in registered:
            out.append(f.name)
    return out


def _runs(workflow, since):
    data = gh.api(f"repos/{config.GITHUB_REPOSITORY}/actions/workflows/{workflow}/runs"
                  f"?per_page=100&created=>={since.date().isoformat()}")
    return [{"created_at": datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")),
             "conclusion": r.get("conclusion")} for r in data.get("workflow_runs", [])]


def main():
    try:
        now = datetime.now(timezone.utc)
        agents = load_registry()
        problems = [f"הסוכן {w} מתוזמן אבל לא רשום בניטור" for w in unregistered(agents)]
        for a in agents:
            if a.get("watched_by"):
                continue  # the monitor cannot vouch for itself; the guard checks it
            missed = check_agent(a, _runs(a["workflow"], now - timedelta(days=3)), now)
            if missed:
                problems.append(f"{a['name']}: אין הרצה מוצלחת במועדים " +
                                ", ".join(s.strftime('%d.%m %H:%M') for s in missed))
        for p in problems:
            print(f"::warning::{p}")
        if problems:
            alerts.send("fault", "הניטור היומי מצא:\n" + "\n".join(f"- {p}" for p in problems))
        print(f"monitor: {len(problems)} problem(s)")
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
