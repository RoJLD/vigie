"""Everything, in the order the scripts need each other.

    python collect/run_all.py [--fast | --auto] [--config data/collect.json] [--out data/readings]

Without --config and --out it reads data/collect.json and writes data/readings, where the app's server looks: data/
is out of git, so neither a personal setting nor a real reading enters the repository.

coverage.py first (the tower and the security view read which repos have a CI that says nothing), then tower.py,
release_train.py (it reads tower.json), ops_state.py, sessions.py (it reads tower.json too), dependencies.py, engine.py, inventory_state.py, runner_load.py and
security_posture.py (it reads coverage.json; about three minutes for the two: --fast skips them and the app keeps
their last reading), then the standalone page again so that it shows the readings of one pass.
--auto is what a schedule runs (schedule.py): fast, unless the two slow readings are older than SLOW_HOURS.
A script that fails is said and the others still run: the app shows what there is.

One pass at a time: a pass that finds another one running leaves at once (exit 3). Each pass writes collect.json
beside the readings, its start, its end and what failed, so that the app can say a collection went wrong.
"""

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SLOW_HOURS = 6        # --auto: the CI load and the security posture are read again once older than this
LOCK_HOURS = 2        # a lock older than this is a pass that died: the next one takes its place
SLOW = ["runner_load.py", "security_posture.py"]


def steps_of(mode: str, out: Path, now: float) -> list[list[str]]:
    """The scripts of one pass. mode: full, fast, or auto (slow ones only when their readings are old or missing)."""
    steps = [["coverage.py"], ["tower.py"], ["release_train.py"], ["ops_state.py"], ["sessions.py"], ["dependencies.py"], ["engine.py"], ["inventory_state.py"]]
    slow = mode == "full"
    if mode == "auto":
        ages = [now - (out / name).stat().st_mtime if (out / name).exists() else None
                for name in ("runners.json", "security.json")]
        slow = any(a is None or a > SLOW_HOURS * 3600 for a in ages)
    if slow:
        steps += [[s] for s in SLOW]
    return steps + [["tower.py", "--render-only"]]


def take_lock(lock: Path, now: float) -> bool:
    """True when this pass may run. The lock is a file created whole or not at all; a stale one is replaced."""
    try:
        if now - lock.stat().st_mtime > LOCK_HOURS * 3600:
            lock.unlink()
    except OSError:
        pass
    try:
        with open(lock, "x", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec='seconds')}\n")
    except FileExistsError:
        return False
    return True


def write_status(out: Path, status: dict) -> None:
    tmp = out / "collect.json.tmp"
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out / "collect.json")


def stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    here = Path(__file__).parent
    data = here.parent / "data"
    mode = "auto" if "--auto" in sys.argv else "fast" if "--fast" in sys.argv else "full"
    args = [a for a in sys.argv[1:] if a not in ("--fast", "--auto")]
    if "--config" not in args:
        args += ["--config", str(data / "collect.json")]
    if "--out" not in args:
        args += ["--out", str(data / "readings")]
    out = Path(args[args.index("--out") + 1])
    if not Path(args[args.index("--config") + 1]).exists():
        sys.exit("no settings: copy collect/config.example.json to data/collect.json and fill it in")
    out.mkdir(parents=True, exist_ok=True)
    lock = out / "collect.lock"
    if not take_lock(lock, time.time()):
        print("another collection is running (collect.lock): nothing done")
        return 3
    status = {"started": stamp(), "ended": None, "mode": mode, "ran": [], "failed": []}
    try:
        write_status(out, status)
        for step in steps_of(mode, out, time.time()):
            if not (here / step[0]).exists():
                continue
            name = " ".join(step)
            print(f"--- {name}", flush=True)
            try:
                code = subprocess.run([sys.executable, str(here / step[0]), *step[1:], *args]).returncode
            except OSError:
                code = 1
            status["ran"].append(name)
            if code:
                status["failed"].append(name)
        status["ended"] = stamp()
        write_status(out, status)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
    failed = status["failed"]
    print("\nreadings: " + str(out) + (f"\nfailed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
