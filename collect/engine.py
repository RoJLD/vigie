"""The engine at work: how its guards ran this week, and whether its main branch is green.

Usage:  python engine.py [--config config.json] [--out out]

Two things the other readings do not hold. The guards: how many times they ran, how many runs were slow, and which
kind of call is the slowest, from the engine's own timing (`brain perf --categories --json`). The main branch: the
checks of its head commit on the code host, read through the gh CLI. No model, no write anywhere but --out
(engine.json). Its release, who calls it and its alerts are in the release train, the dependencies and the
operations readings: the page puts them together.

Everything tunable is under the optional `engine` key; DEFAULTS is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "brain": None,          # {"cmd": "brain", "cwd": "/path/to/its/checkout"}; absent: `ops.brain`, else nothing is asked
    "repo": "",             # owner/name of the engine on the code host; absent: its main branch is not read
    "host": "",             # a GitHub host other than github.com
    "branch": "main",
    "days": 7,              # the window of the guards' timing
    "top": 6,               # categories kept, the most run first
    "timeout": 300,
}


def run(cmd: list[str], cwd: str | None, timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd,
                           timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, type(e).__name__
    return p.returncode, p.stdout


def parsed(code: int, out: str):
    if code:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


# ---------------------------------------------------------------- rules (no command: test_engine.py)

def guards_of(perf: dict | None, top: int) -> dict | None:
    """The guards' week from the engine's timing: runs, slow runs, and per category the ones that weigh the most.
    A category is the kind of call a hook judged; `slow` counts its runs past the engine's own threshold."""
    if not isinstance(perf, dict):
        return None
    cats = [c for c in perf.get("categories") or [] if isinstance(c, dict)]
    rows = [{"hook": str(c.get("hook", "")), "category": str(c.get("category", "")), "runs": int(c.get("runs") or 0),
             "slow": int(c.get("slow") or 0), "killed": int(c.get("killed") or 0),
             "p95_s": c.get("p95_s"), "max_s": c.get("max_s")} for c in cats]
    slowest = sorted((r for r in rows if r["slow"]), key=lambda r: (-r["slow"], -(r["max_s"] or 0)))
    return {"since": perf.get("since"), "until": perf.get("until"), "runs": int(perf.get("runs") or 0),
            "slow_s": perf.get("slow_s"), "slow": sum(r["slow"] for r in rows),
            "kills_read": bool(perf.get("kills_read")), "killed": sum(r["killed"] for r in rows),
            "busiest": sorted(rows, key=lambda r: -r["runs"])[:top], "slowest": slowest[:top]}


def main_of(runs: list | None) -> dict | None:
    """The head commit's checks: how many passed, failed, are still running or were skipped, and which failed."""
    if not isinstance(runs, list):
        return None
    out = {"success": 0, "failure": 0, "running": 0, "skipped": 0, "failing": []}
    for r in runs:
        if not isinstance(r, dict):
            continue
        if r.get("status") != "completed":
            out["running"] += 1
        elif r.get("conclusion") == "success":
            out["success"] += 1
        elif r.get("conclusion") in ("skipped", "neutral", "cancelled", "stale"):
            out["skipped"] += 1
        else:
            out["failure"] += 1
            out["failing"].append(str(r.get("name", ""))[:80])
    out["failing"] = sorted(set(out["failing"]))[:12]
    out["state"] = "red" if out["failure"] else "running" if out["running"] else "green" if out["success"] else "none"
    return out


def reading(perf, runs, st: dict, now: dt.datetime = NOW, asked_engine: bool = True) -> dict:
    errors = []
    guards = guards_of(perf, st["top"])
    if guards is None:
        errors.append("gardes non lues : " + ("le moteur n'a pas répondu" if asked_engine else
                                              "réglez la clé engine.brain (ou ops.brain)"))
    head = main_of(runs)
    if head is None:
        errors.append("branche principale non lue : " + ("l'hébergeur n'a pas répondu" if st["repo"] else
                                                         "réglez la clé engine.repo"))
    return {"at": now.isoformat(timespec="minutes"), "repo": st["repo"], "branch": st["branch"], "days": st["days"],
            "guards": guards, "main": head, "errors": errors}


# ---------------------------------------------------------------- reads

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    st = {**DEFAULTS, **cfg.get("engine", {})}
    brain = st["brain"] or (cfg.get("ops") or {}).get("brain")
    perf = runs = None
    if brain:
        perf = parsed(*run([brain.get("cmd", "brain"), "perf", "--categories", "--since", f"{int(st['days'])}d", "--json"],
                           brain.get("cwd"), st["timeout"]))
    if st["repo"]:
        cmd = ["gh", "api", f"repos/{st['repo']}/commits/{st['branch']}/check-runs?per_page=100", "--jq", ".check_runs"]
        if st["host"]:
            cmd[2:2] = ["--hostname", st["host"]]
        runs = parsed(*run(cmd, None, 60))
    doc = reading(perf, runs, st, asked_engine=bool(brain))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "engine.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    g, m = doc["guards"] or {}, doc["main"] or {}
    print(f"engine: {g.get('runs', '?')} guard runs, {g.get('slow', '?')} slow; main {m.get('state', 'non lue')}"
          + "".join("\n  " + e for e in doc["errors"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
