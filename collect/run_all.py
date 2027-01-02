"""Everything, in the order the scripts need each other.

    python collect/run_all.py [--fast | --auto] [--config data/collect.json] [--out data/readings]

Without --config and --out it reads data/collect.json and writes data/readings, where the app's server looks: data/
is out of git, so neither a personal setting nor a real reading enters the repository.

coverage.py first (the tower and the security view read which repos have a CI that says nothing), then tower.py, departures.py (it reads tower.json),
release_train.py (it reads tower.json), ops_state.py, sessions.py (it reads tower.json too), dependencies.py, engine.py, tokens.py, inventory_state.py, doors.py,
machine_state.py, publications.py (some minutes: one call per version), runner_load.py and security_posture.py (it reads coverage.json; about
three minutes for the two: --fast skips the three and the app keeps their last reading), then trends.py (no call: a few
figures of each reading kept over time) and the standalone page again so that it shows the readings of one pass.
--auto is what a schedule runs (schedule.py): the pull requests, the sessions and the rest each time; the CI
coverage, the CI load and the security posture only once one of them is older than SLOW_HOURS. The publications ride with
those three and their own file starts no slow pass: missing, it comes with the next one, and a publications.py that keeps
failing never makes the three be read every hour.
A script that fails is said and the others still run: the app shows what there is.

One pass at a time: a pass that finds another one running leaves at once (exit 3), however long that one takes. Each pass writes collect.json
beside the readings, its start, its end and what failed, so that the app can say a collection went wrong.
A script still running after STEP_MINUTES is stopped with what it started, counted as failed, and the next one runs.
The script under way is written too: a pass cut short (the computer switched off, the pass stopped) is told apart
from one still running, and the next pass keeps where it stopped.
"""

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SLOW_HOURS = 6        # --auto: the CI load and the security posture are read again once older than this
STEP_MINUTES = 45     # one script; every script at its limit still ends before LOCK_MAX_HOURS
LOCK_HOURS = 2        # a lock whose pass cannot be asked whether it lives is dead once older than this
LOCK_MAX_HOURS = 14   # and no pass lives longer than this, whatever answers for its process id
SLOW = ["publications.py", "runner_load.py", "security_posture.py"]
SLOW_READINGS = ("coverage.json", "runners.json", "security.json")


def steps_of(mode: str, out: Path, now: float) -> list[list[str]]:
    """The scripts of one pass. mode: full, fast, or auto. In auto the three readings that cost the most calls (the
    CI coverage, the CI load, the security posture) are read again only once one of them is old or missing: an
    hourly pass then reads the pull requests, the sessions and the rest against the coverage map it already has."""
    fast = [["tower.py"], ["departures.py"], ["release_train.py"], ["ops_state.py"], ["sessions.py"], ["dependencies.py"], ["engine.py"], ["tokens.py"],
            ["inventory_state.py"], ["doors.py"], ["machine_state.py"]]
    slow = mode == "full"
    if mode == "auto":
        ages = [now - (out / name).stat().st_mtime if (out / name).exists() else None for name in SLOW_READINGS]
        slow = any(a is None or a > SLOW_HOURS * 3600 for a in ages)
    steps = ([["coverage.py"]] if slow or mode == "fast" else []) + fast
    if slow:
        steps += [[s] for s in SLOW]
    return steps + [["trends.py"], ["tower.py", "--render-only"]]


def alive(pid: int):
    """Whether a process with this id runs: True, False, or None when this machine cannot say."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            handle = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION: a read, nothing else
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(handle, ctypes.byref(code))
            k.CloseHandle(handle)
            return bool(ok) and code.value == 259           # STILL_ACTIVE
        except (OSError, AttributeError, ValueError):
            return None
    try:
        os.kill(pid, 0)                                     # POSIX only: signal 0 asks, it sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def lock_is_dead(text: str, age_seconds: float, is_alive=alive) -> bool:
    """A lock is dead when its pass ended without removing it. The pass that wrote it is asked first: while it
    lives the lock holds, however long the pass takes, up to LOCK_MAX_HOURS. When it cannot be asked (no id in the
    file, a machine that cannot say), the lock's age decides as before."""
    if age_seconds > LOCK_MAX_HOURS * 3600:
        return True
    try:
        living = is_alive(int(text.split()[0]))
    except (ValueError, IndexError):
        living = None
    return age_seconds > LOCK_HOURS * 3600 if living is None else not living


def take_lock(lock: Path, now: float) -> bool:
    """True when this pass may run. The lock is a file created whole or not at all; a stale one is replaced."""
    try:
        if lock_is_dead(lock.read_text(encoding="utf-8", errors="replace"), now - lock.stat().st_mtime):
            lock.unlink()
    except OSError:
        pass
    try:
        with open(lock, "x", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec='seconds')}\n")
    except FileExistsError:
        return False
    return True


def units_elsewhere(config: Path):
    """The settings' `inventory.elsewhere`: `{"cmd": [...], "cwd": "..."}`, a command of another tool that computes
    the units' state and writes its own file. None when it is not set or not a list of words."""
    try:
        got = (json.loads(config.read_text(encoding="utf-8")).get("inventory") or {}).get("elsewhere")
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(got, dict) and isinstance(got.get("cmd"), list) and got["cmd"] and all(
            isinstance(w, str) for w in got["cmd"]):
        return {"cmd": got["cmd"], "cwd": got.get("cwd") if isinstance(got.get("cwd"), str) else None}
    return None


def run_elsewhere(elsewhere: dict, timeout: int = 900) -> int:
    try:
        return subprocess.run(elsewhere["cmd"], cwd=elsewhere["cwd"], timeout=timeout, shell=False).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def stop_tree(p: subprocess.Popen) -> None:
    """Stops a script this pass started, and what that script started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=60, shell=False)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    p.kill()


def run_step(cmd: list[str], seconds: float) -> tuple[int, bool]:
    """The script's exit code, and whether it was stopped for taking too long."""
    try:
        p = subprocess.Popen(cmd, shell=False, start_new_session=os.name != "nt")
    except OSError:
        return 1, False
    try:
        return p.wait(timeout=seconds), False
    except subprocess.TimeoutExpired:
        stop_tree(p)
        p.wait()
        return 1, True


def cut_short(out: Path) -> dict | None:
    """Where the pass before this one stopped, when it never wrote its end. Asked once this pass holds the lock: no
    other one is running."""
    try:
        last = json.loads((out / "collect.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(last, dict) or last.get("ended") or not last.get("started"):
        return None
    return {"started": last["started"], "step": last.get("step")}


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
    elsewhere = units_elsewhere(Path(args[args.index("--config") + 1]))
    out.mkdir(parents=True, exist_ok=True)
    lock = out / "collect.lock"
    if not take_lock(lock, time.time()):
        print("another collection is running (collect.lock): nothing done")
        return 3
    status = {"started": stamp(), "ended": None, "mode": mode, "ran": [], "failed": [], "too_long": [],
              "step": None, "step_started": None, "step_minutes": STEP_MINUTES, "cut_short": cut_short(out)}
    try:
        write_status(out, status)
        for step in steps_of(mode, out, time.time()):
            if not (here / step[0]).exists():
                continue
            name = " ".join(step)
            print(f"--- {name}", flush=True)
            status["step"], status["step_started"] = name, stamp()
            write_status(out, status)
            if step[0] == "inventory_state.py" and elsewhere:
                # the units' state is computed elsewhere: that command is run in place of this collector, which
                # stays the fallback when it fails
                print("    " + " ".join(elsewhere["cmd"]), flush=True)
                if run_elsewhere(elsewhere) == 0:
                    status["ran"].append("inventory (elsewhere)")
                    continue
                status["failed"].append("inventory (elsewhere)")
            code, too_long = run_step([sys.executable, str(here / step[0]), *step[1:], *args], STEP_MINUTES * 60)
            if too_long:
                print(f"    stopped after {STEP_MINUTES} minutes", flush=True)
                status["too_long"].append(name)
            status["ran"].append(name)
            if code:
                status["failed"].append(name)
        status["step"] = status["step_started"] = None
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
