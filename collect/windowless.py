"""One scheduled pass with no console window, and its real exit code.

    pythonw collect/windowless.py        # what the task of schedule.py runs: run_all.py --auto

Started by a task, python.exe opens a console window, and so does each program it starts when it has none itself.
`conhost.exe --headless` hides them but always answers 0: a pass that failed then reads as a success. Here pythonw
has no window, and gives run_all.py a console that is not shown, which the programs it starts share. The exit code
is the pass's own: 0, 1 when a script failed, 3 when another pass was running.

What the pass prints goes to data/collect.log, written again by each pass: a crash leaves its reason there. It can
name private repositories: data/ is out of git.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def console_python(executable: str) -> str:
    """The python.exe beside a pythonw.exe; any other name is kept."""
    p = Path(executable)
    return str(p.with_name("python.exe")) if p.name.lower() == "pythonw.exe" else executable


def run(cmd: list[str], log: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as out:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, shell=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode


def main() -> int:
    here = Path(__file__).parent.resolve()
    # -X utf8: what the pass prints goes to a file, where Windows would otherwise use the machine's old code page
    return run([console_python(sys.executable), "-X", "utf8", str(here / "run_all.py"), "--auto"],
               here.parent / "data" / "collect.log")


if __name__ == "__main__":
    sys.exit(main())
