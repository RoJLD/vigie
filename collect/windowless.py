"""One scheduled pass with no console window, and its real exit code.

    pythonw collect/windowless.py        # what the task of schedule.py runs: run_all.py --auto

Started by a task, python.exe opens a console window, and so does each program it starts when it has none itself.
`conhost.exe --headless` hides them but always answers 0: a pass that failed then reads as a success. Here pythonw
has no window, and gives run_all.py a console that is not shown, which the programs it starts share. The exit code
is the pass's own: 0, 1 when a script failed, 3 when another pass was running.

What the pass prints goes to data/collect.log, written again by each pass: a crash leaves its reason there. It can
name private repositories: data/ is out of git.

A computer that wakes up has a lot to do at once, and a hot one goes back to sleep. So the pass begins only after two
minutes awake in a row, and not at all when another one began less than half an hour ago: a wake shortly before the
hour gives one collection, not the missed one and then the hour's.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

AWAKE_SECONDS = 120     # awake this long in a row before a pass begins
STEP_SECONDS = 10       # how often that is looked at
ASLEEP_SECONDS = 60     # a step that took this much longer than asked: the computer slept meanwhile
RECENT_MINUTES = 30     # a whole pass that began within this is not done again


def console_python(executable: str) -> str:
    """The python.exe beside a pythonw.exe; any other name is kept."""
    p = Path(executable)
    return str(p.with_name("python.exe")) if p.name.lower() == "pythonw.exe" else executable


def settle(clock=time.time, sleep=time.sleep) -> None:
    """Comes back once the computer has been awake for AWAKE_SECONDS in a row. A sleep in the middle is seen by the
    clock on the wall, which goes on, and the wait starts again."""
    awake = 0
    while awake < AWAKE_SECONDS:
        before = clock()
        sleep(STEP_SECONDS)
        awake = 0 if clock() - before > STEP_SECONDS + ASLEEP_SECONDS else awake + STEP_SECONDS


def just_done(status: Path, now: float) -> bool:
    """Whether a whole pass began within RECENT_MINUTES and reached its end. One cut short, or a --fast one, does not
    count: what it left out is still to be read."""
    try:
        last = json.loads(status.read_text(encoding="utf-8"))
        if not last["ended"] or last["mode"] == "fast":
            return False
        return 0 <= now - dt.datetime.fromisoformat(last["started"]).timestamp() < RECENT_MINUTES * 60
    except (OSError, ValueError, KeyError, TypeError):
        return False


def run(cmd: list[str], log: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as out:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, shell=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode


def main() -> int:
    here = Path(__file__).parent.resolve()
    data = here.parent / "data"
    settle()
    if just_done(data / "readings" / "collect.json", time.time()):
        with open(data / "collect.log", "a", encoding="utf-8") as out:      # added: the last pass's own words stay
            out.write(f"\n{dt.datetime.now().isoformat(timespec='minutes')}: not done again, the last pass began less than {RECENT_MINUTES} minutes ago\n")
        return 0
    # -X utf8: what the pass prints goes to a file, where Windows would otherwise use the machine's old code page
    return run([console_python(sys.executable), "-X", "utf8", str(here / "run_all.py"), "--auto"],
               data / "collect.log")


if __name__ == "__main__":
    sys.exit(main())
