"""The collection on a schedule: one task of this machine that runs `run_all.py --auto` every hour.

    python collect/schedule.py              # the plan: what would be set, and what is there now
    python collect/schedule.py --apply      # set it (again: same result)
    python collect/schedule.py --remove     # stop it: the task is deleted, the readings stay
    python collect/schedule.py --every 2    # with --apply: every two hours

The task belongs to whoever runs this, runs only while they are signed in, and has no window. It runs the
run_all.py beside this file, so it follows this checkout. A pass never starts over another one (run_all.py's lock),
and what a pass failed to read is written in collect.json, which the app shows. The task's own result is the pass's
exit code (windowless.py): 0, 1 when a script failed, 3 when another pass was running.
The hours missed while the computer slept are made up for by one pass: Windows starts it some time after the wake (ten
minutes unless it is set otherwise), and windowless.py waits two minutes more. On battery, none is started.
On Windows the task is made with schtasks. Elsewhere this prints the crontab line to add and changes nothing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

NAME = "Vigie collecte"
MINUTE = 7      # past the hour: not the minute every other schedule picks

# Written whole, since schtasks has no option for StartWhenAvailable (a missed start is made up for, once however many
# were missed). The rest is what schtasks sets by itself, said here: one pass at a time, nothing on battery.
TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><TimeTrigger>
    <Repetition><Interval>PT{every}H</Interval></Repetition>
    <StartBoundary>{day}T00:{minute:02d}:00</StartBoundary>
  </TimeTrigger></Triggers>
  <Principals><Principal id="Author">
    <UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>true</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
  </Settings>
  <Actions Context="Author"><Exec><Command>{python}</Command><Arguments>"{launcher}"</Arguments></Exec></Actions>
</Task>
"""


def windowless_python(python: str) -> str:
    """The pythonw.exe beside a python.exe."""
    p = Path(python)
    return str(p.with_name("pythonw.exe")) if p.name.lower() == "python.exe" else python


def task_xml(every: int, python: str, launcher: Path, user: str, day: dt.date) -> str:
    """The task. It runs windowless.py, so that no console window opens and a pass that failed is not read as a
    success (conhost --headless hides the window too, but always answers 0)."""
    return TASK.format(every=every, day=day.isoformat(), minute=MINUTE, user=escape(user), python=escape(python),
                       launcher=escape(str(launcher)))


def catches_up(xml: str) -> bool:
    return "<StartWhenAvailable>true</StartWhenAvailable>" in xml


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
    launcher = script.with_name("windowless.py")
    there = call(["schtasks", "/Query", "/TN", NAME, "/XML"])
    print(f"task     {NAME}: " + ("not there" if there[0] else "there" if catches_up(there[1]) else
                                  "there, and does not make up for a missed hour: --apply sets it again"))
    if args.remove:
        if there[0]:
            print("nothing to remove")
            return 0
        code, out = call(["schtasks", "/Delete", "/TN", NAME, "/F"])
        print("removed" if code == 0 else f"not removed: {out}")
        return code
    print(f'would run "{python}" "{launcher}"\n         every {args.every} h, at minute {MINUTE}, while you are signed in; once after a sleep'
          " for the hours it missed")
    if not args.apply:
        print("nothing changed: --apply sets it, --remove stops it")
        return 0
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "task.xml"
        file.write_text(task_xml(args.every, python, launcher, user, dt.date.today()), encoding="utf-16")
        code, out = call(["schtasks", "/Create", "/TN", NAME, "/XML", str(file), "/F"])
    print("set" if code == 0 else f"not set: {out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
