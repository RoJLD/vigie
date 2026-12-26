"""Everything, in the order the scripts need each other.

    python collect/run_all.py [--fast] [--config data/collect.json] [--out data/readings]

Without --config and --out it reads data/collect.json and writes data/readings, where the app's server looks: data/
is out of git, so neither a personal setting nor a real reading enters the repository.

coverage.py first (the tower and the security view read which repos have a CI that says nothing), then tower.py,
release_train.py (it reads tower.json), ops_state.py, sessions.py (it reads tower.json too), runner_load.py and security_posture.py (it reads coverage.json;
about three minutes for the two: --fast skips them and the app keeps their last reading), then the standalone page
again so that it shows the readings of one pass.
A script that fails is said and the others still run: the app shows what there is.
"""

import subprocess
import sys
from pathlib import Path

here = Path(__file__).parent
data = here.parent / "data"
args = [a for a in sys.argv[1:] if a != "--fast"]
if "--config" not in args:
    args += ["--config", str(data / "collect.json")]
if "--out" not in args:
    args += ["--out", str(data / "readings")]
out = Path(args[args.index("--out") + 1])
if not Path(args[args.index("--config") + 1]).exists():
    sys.exit("no settings: copy collect/config.example.json to data/collect.json and fill it in")
steps = [["coverage.py"], ["tower.py"], ["release_train.py"], ["ops_state.py"], ["sessions.py"]]
if "--fast" not in sys.argv:
    steps += [["runner_load.py"], ["security_posture.py"]]
steps.append(["tower.py", "--render-only"])
failed = []
for step in steps:
    if not (here / step[0]).exists():
        continue
    print(f"--- {' '.join(step)}", flush=True)
    if subprocess.run([sys.executable, str(here / step[0]), *step[1:], *args]).returncode:
        failed.append(" ".join(step))
print("\nreadings: " + str(out) + (f"\nfailed: {', '.join(failed)}" if failed else ""))
sys.exit(1 if failed else 0)
