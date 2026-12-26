"""The collection on a schedule: one task of this machine that runs `run_all.py --auto` every hour.

    python collect/schedule.py              # the plan: what would be set, and what is there now
    python collect/schedule.py --apply      # set it (again: same result)
    python collect/schedule.py --remove     # stop it: the task is deleted, the readings stay
    python collect/schedule.py --every 2    # with --apply: every two hours

The task belongs to whoever runs this, runs only while they are signed in, and has no window. It runs the
run_all.py beside this file, so it follows this checkout. A pass never starts over another one (run_all.py's lock),
and what a pass failed to read is written in collect.json, which the app shows. The task's own result is the pass's
exit code (windowless.py): 0, 1 when a script failed, 3 when another pass was running.
On Windows the task is made with schtasks. Elsewhere this prints the crontab line to add and changes nothing.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

NAME = "Vigie collecte"
MINUTE = 7      # past the hour: not the minute every other schedule picks


def windowless_python(python: str) -> str:
    """The pythonw.exe beside a python.exe."""
    p = Path(python)
    return str(p.with_name("pythonw.exe")) if p.name.lower() == "python.exe" else python


def command(python: str, launcher: Path) -> str:
    """What the task runs: windowless.py, so that no console window opens and a pass that failed is not read as a
    success (conhost --headless hides the window too, but always answers 0)."""
    return f'"{python}" "{launcher}"'


def create_args(name: str, every: int, run: str) -> list[str]:
    return ["schtasks", "/Create", "/TN", name, "/SC", "HOURLY", "/MO", str(every), "/ST", f"00:{MINUTE:02d}",
            "/TR", run, "/F"]


def cron_line(every: int, python: str, script: Path) -> str:
    hours = "*" if every == 1 else f"*/{every}"
    return f'{MINUTE} {hours} * * * "{python}" "{script}" --auto'


def call(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False)
    except OSError as e:
        return 1, type(e).__name__
    return p.returncode, (p.stdout + p.stderr).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--every", type=int, default=1, help="hours between two passes (1 to 23)")
    args = ap.parse_args()
    if not 1 <= args.every <= 23:
        ap.error("--every takes 1 to 23")
    script = Path(__file__).parent.resolve() / "run_all.py"
    if os.name != "nt":
        print("not Windows: nothing is set here. The crontab line to add yourself (crontab -e):\n  "
              + cron_line(args.every, sys.executable, script))
        return 0
    python = windowless_python(sys.executable)
    if not args.remove and not Path(python).exists():
        print(f"refused: no {python}. This Python cannot run a task without a window")
        return 2
    run = command(python, script.with_name("windowless.py"))
    there = call(["schtasks", "/Query", "/TN", NAME, "/FO", "LIST"])
    print(f"task     {NAME}: {'there' if there[0] == 0 else 'not there'}")
    if args.remove:
        if there[0]:
            print("nothing to remove")
            return 0
        code, out = call(["schtasks", "/Delete", "/TN", NAME, "/F"])
        print("removed" if code == 0 else f"not removed: {out}")
        return code
    print(f"would run {run}\n         every {args.every} h, at minute {MINUTE}, while you are signed in")
    if len(run) > 261:
        print("refused: the command is longer than the 261 characters a task takes; move the checkout to a shorter path")
        return 2
    if not args.apply:
        print("nothing changed: --apply sets it, --remove stops it")
        return 0
    code, out = call(create_args(NAME, args.every, run))
    print("set" if code == 0 else f"not set: {out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
