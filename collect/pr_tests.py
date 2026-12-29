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
    # Which commit statuses a merge asks for, by repository (globs): {"me/app": {"quick": ["ci/quick"], "full": ["ci/full"]}}.
    # A repository that names none: all its published tests together are its full ones.
    "proof": {},
    "prototype": ["prototype"],         # the labels (globs, any case) of a pull request that is not meant to be merged
    "review": ["review", "*/review"],   # the commit status that says this very commit was read again by someone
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


def steps_of(rollup: dict | None, tests: str, repo: str, opts: dict) -> dict:
    """The steps to the merge, each ok, bad, run, wait (for a machine) or none (nothing says it): {"quick", "full",
    "review"}. `quick` is null where the repository has no quick suite of its own. A status belongs to one commit: a new
    push starts from nothing, so a review of an older one never counts."""
    said = [(x["context"], x["state"]) for x in ((rollup or {}).get("contexts") or {"nodes": []})["nodes"]
            if x["__typename"] == "StatusContext"]

    def step(globs: list[str]) -> str:
        found = [s for c, s in said if any(fnmatch.fnmatch(c, g) for g in globs)]
        return ("none" if not found else "bad" if any(s in ("FAILURE", "ERROR") for s in found)
                else "ok" if all(s == "SUCCESS" for s in found) else "run")

    asked = next((v for g, v in opts["proof"].items() if fnmatch.fnmatch(repo, g)), {})
    whole = {"green": "ok", "red": "bad", "running": "run", "queued": "wait"}.get(tests, "none")
    return {"quick": step(asked["quick"]) if asked.get("quick") else None,
            "full": step(asked["full"]) if asked.get("full") else whole, "review": step(opts["review"])}


def is_prototype(pr: dict, opts: dict) -> bool:
    """Said by a label, by nothing else: a title or a branch is not guessed. Labels that were not read, or not all of
    them, count as one, since the label may be in what is missing: it is then not offered for merging."""
    labels = pr.get("labels")
    if not isinstance(labels, dict) or type(labels.get("totalCount")) is not int:
        return True
    names = [x["name"].lower() for x in labels.get("nodes") or [] if isinstance(x, dict) and isinstance(x.get("name"), str)]
    return labels["totalCount"] > len(names) or any(fnmatch.fnmatch(n, g.lower()) for n in names for g in opts["prototype"])


def missing(state: str, tests: str, steps: dict, prototype: bool = False) -> list[str]:
    """What still holds a pull request, as codes; empty: every step to the merge is proven on its last commit."""
    return [code for code, on in (("prototype", prototype), ("draft", state == "draft"), ("conflict", state == "conflict"), ("red", tests == "red"),
                                  ("full", steps["full"] != "ok"), ("review", steps["review"] != "ok")) if on]


def zone_of(tests: str, lacks: list[str]) -> str:
    """Where a pull request stands, from what it lacks (`missing`). By the runway, only what is proven: its full tests
    passed and its last commit was reviewed. A quick suite alone moves nothing. Jobs that wait for a machine are not in
    the hall of the tests: they are behind it."""
    if "prototype" in lacks:
        return "prototype"
    if "draft" in lacks:
        return "parked"
    if tests == "running":
        return "control"
    if set(lacks) - {"review"}:
        return "waiting"
    return "review" if lacks else "ready"
