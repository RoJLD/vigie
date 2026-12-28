"""Where the tests of one open pull request are, by category, and where that puts it on its way to the merge.

And how big it is (size_of), which gives it its plane.

Rules only: departures.py reads the code host and calls them. Two kinds of checks come together on a commit.

The jobs the code host runs itself (check runs) are read one by one while they run, so each category says how many of
its jobs are over. A commit status says one thing: its state, and a line of text. While a run is under way that line may
name its step, « step 3 of 7: The bus's tests, 12 of 40 files »: it is then read as a progress; any other text is not.
"""

from __future__ import annotations

import fnmatch
import re

DEFAULTS = {
    # The category of a job, by its name: the first rule that fits; none: OTHER.
    "categories": [
        ["Compatibilité", r"compat|contract|schema|migration"],
        ["Garde-fous et dépendances", r"supply|harness|secur|audit|depend|licen"],
        ["Installation et version", r"install|preflight|release|scope|build|package"],
        ["Écriture du code", r"lint|type|format|style"],
        ["Tests sous Windows", r"windows"],
        ["Tests sous Linux", r"linux|ubuntu"],
        ["Tests", r"test|unit|e2e"],
    ],
    "status_names": {},             # {"ci/quick": "Suite courte"}: what a commit status is called on the page
    "not_tests": ["*review*"],      # commit statuses that say nothing of a test
    # Files a tool writes: their lines say nothing of how much there is to read.
    "generated": ["*pnpm-lock.yaml", "*package-lock.json", "*yarn.lock", "*uv.lock", "*poetry.lock", "*_generated*",
                  "*.min.js", "*.min.css", "*.svg", "*.snap", "vendor/*", "*/vendor/*", "dist/*", "*/dist/*"],
    "sizes": [50, 300, 1000, 5000],     # lines changed: where one plane gives way to the next, five in all
}
OTHER = "Autres vérifications"
BAD = ("FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED", "CANCELLED")
STEP = re.compile(r"^step (\d+) of (\d+): (.+?)(?:, (\d+) of (\d+) files)?$")
SECONDS = re.compile(r"\bin (\d+) s\b")


def of_status(ctx: dict, names: dict) -> dict:
    """One commit status as a category of its own."""
    text, state = ctx.get("description") or "", ctx["state"]
    cat = {"name": names.get(ctx["context"], ctx["context"]), "total": 1, "done": 0, "bad": 0, "run": 0, "step": "",
           "files": None, "seconds": None}
    if state in ("PENDING", "EXPECTED"):
        cat["run"] = 1
        step = STEP.match(text)
        if step:
            n, m = max(1, int(step[1])), max(1, int(step[1]), int(step[2]))
            cat.update(total=m, done=n - 1, step=step[3], files=[int(step[4]), int(step[5])] if step[4] else None)
        return cat
    took = SECONDS.search(text)
    return {**cat, "done": 1, "bad": int(state != "SUCCESS"), "seconds": int(took[1]) if took else None}


def tests_of(rollup: dict | None, opts: dict, jobs: bool = True) -> dict:
    """{"state": green|red|running|queued|none|refused, "cats": [...], "partial"}. `queued`: some jobs are left and not
    one is under way, so they wait for a machine: the lack of room this board looks for, never shown as work. Without
    `jobs` the check runs are left out: the code host refuses to start them, and `refused` says that nothing else
    speaks for this pull request."""
    found = (rollup or {}).get("contexts") or {"totalCount": 0, "nodes": []}
    cats, by_name = [], {}
    for x in found["nodes"]:
        if x["__typename"] == "StatusContext":
            if not any(fnmatch.fnmatch(x["context"], g) for g in opts["not_tests"]):
                cats.append(of_status(x, opts["status_names"]))
        elif jobs and x["conclusion"] != "SKIPPED":
            name = next((c for c, rule in opts["categories"] if re.search(rule, x["name"], re.I)), OTHER)
            c = by_name.setdefault(name, {"name": name, "total": 0, "done": 0, "bad": 0, "run": 0, "step": "", "files": None,
                                          "seconds": None})
            c["total"] += 1
            c["done"] += x["status"] == "COMPLETED"
            c["run"] += x["status"] == "IN_PROGRESS"
            c["bad"] += x["conclusion"] in BAD
    order = [c for c, _ in opts["categories"]] + [OTHER]
    cats = sorted(cats, key=lambda c: c["name"]) + sorted(by_name.values(), key=lambda c: order.index(c["name"]))
    partial = found["totalCount"] > len(found["nodes"])
    state = ("running" if any(c["run"] for c in cats) else "queued" if any(c["done"] < c["total"] for c in cats) else "red" if any(c["bad"] for c in cats)
             else "none" if partial or not cats and jobs else "green" if cats else "refused")
    return {"state": state, "cats": cats, "partial": partial}


def size_of(pr: dict, opts: dict) -> dict:
    """How big a pull request is to read: its lines changed, without those of the files a tool writes. `size`: 0 to 4, by
    `sizes`. `sure`: every changed file was seen; else a generated one may be left in the count."""
    seen = pr["files"]["nodes"]
    whole = pr["additions"] + pr["deletions"]
    by_tool = sum(f["additions"] + f["deletions"] for f in seen if any(fnmatch.fnmatch(f["path"], g) for g in opts["generated"]))
    lines = max(0, whole - by_tool)
    return {"size": sum(lines >= step for step in sorted(opts["sizes"])[:4]), "lines": lines, "by_tool": whole - lines,
            "files": pr["changedFiles"], "sure": pr["changedFiles"] <= len(seen)}


def zone_of(state: str, tests: str, tested: bool) -> str:
    """Where a pull request stands. `state`: free, crossing, conflict or draft. `tested`: the repository's pull requests
    do get tests, so one without any result still waits for them; elsewhere nothing holds it. Jobs that wait for a
    machine are not in the hall of the tests: they are behind it."""
    if state == "draft":
        return "parked"
    if tests == "running":
        return "control"
    if state == "conflict" or tests in ("red", "queued") or tests == "none" and tested:
        return "waiting"
    return "ready"
