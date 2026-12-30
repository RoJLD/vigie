"""The departures board: per active repository, its queue of pull requests, how long one takes from its opening to its
merge, how long its tests wait and last, and what that says of the days to come.

Usage:  python departures.py [--config config.json] [--out out]

It tells two causes of a slow queue apart. A lack of room: the tests wait longer than they run. A repository grown
heavy: the tests themselves are long, and the open pull requests change the same files. No model, no write anywhere but
--out (departures.json). GitHub only. tower.json says which repositories merged lately, so tower.py runs first.

One query lists every repository of the owners, with its open pull requests counted. Those that have some, or that
merged lately, are then read one by one; the others are named only (`others`). A repository where nothing moved since
the last pass keeps its row for a while. One query per repository read, one more per 60 open pull requests past the
first 60, and none once the account has fewer than `keep_calls` points left for the hour: the last reading stays. The
reading says what the pass cost.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pr_tests
import tower

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "max_repos": 60,        # the most repositories read in one pass, the longest queues first
    "keep_minutes": 45,     # a repository where nothing moved keeps its row this long; 0: all are read at each pass
    "fast_minutes": 10,     # merged sooner than this after its opening: the page shows it leaving as a jet
    "days": 2,              # the window of what came in and what went out
    "keep_calls": 1500,     # nothing is read when fewer calls than this are left for the hour
    "duration": r"\bin (\d+) s\b",   # how a commit status says how long its run took, when it does
    # [watch, stuck], each in minutes: from opening to merge (median), the tests' wait (9 in 10 under), their run (median)
    "limits": {"lead": [30, 120], "wait": [20, 60], "run": [10, 30]},
    "crossing": 0.4,        # this share of the ready pull requests changing a file another one changes: watch
    "growth": 10,           # this many more opened than closed in the window: watch
    **pr_tests.DEFAULTS,    # how a check becomes a category of the page
}
FEW = 8                     # under this many pull requests, a share or a range is not said
FEW_RUNS = 15               # under this many timed test runs, the tests' times are not said
PAGES = 5                   # of 60 open pull requests; past them the row says how many were read
CALL_SECONDS = 60           # one call that lasts longer is given up: that repository is not read
SHARE = 1000                # points an hour the board may take when it is read again and again: a fifth of GitHub's 5,000

OPEN = """totalCount pageInfo{hasNextPage endCursor}
   nodes{number title isDraft mergeable createdAt headRefOid additions deletions changedFiles labels(first:100){totalCount nodes{name}}
    files(first:50){nodes{path additions deletions}}
    commits(last:1){nodes{commit{statusCheckRollup{contexts(first:50){totalCount nodes{__typename
     ... on CheckRun{name status conclusion} ... on StatusContext{context state description}}}}}}}}"""
MORE = """query($o:String!,$n:String!,$after:String!){ rateLimit{cost remaining} repository(owner:$o,name:$n){
  open:pullRequests(states:OPEN,first:60,after:$after,orderBy:{field:CREATED_AT,direction:DESC}){%s}}}""" % OPEN

ALL = """query($o:String!,$after:String){ rateLimit{cost remaining}
 repositoryOwner(login:$o){repositories(first:100,after:$after,ownerAffiliations:OWNER){pageInfo{hasNextPage endCursor}
  nodes{nameWithOwner url isPrivate isFork isArchived pushedAt
   pullRequests(states:OPEN,first:1,orderBy:{field:UPDATED_AT,direction:DESC}){totalCount nodes{updatedAt}}}}}}"""

QUERY = """query($o:String!,$n:String!,$opened:String!,$closed:String!){ rateLimit{cost remaining}
 opened:search(type:ISSUE,query:$opened){issueCount} closed:search(type:ISSUE,query:$closed){issueCount}
 repository(owner:$o,name:$n){ url
  open:pullRequests(states:OPEN,first:60,orderBy:{field:CREATED_AT,direction:DESC}){%s}
  merged:pullRequests(states:MERGED,first:60,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number createdAt mergedAt mergeCommit{oid}
   commits(last:1){nodes{commit{committedDate status{contexts{description createdAt}}
    checkSuites(first:8){nodes{createdAt checkRuns(first:20){nodes{startedAt completedAt conclusion}}}}}}}}}
 }}""" % OPEN


# ---------------------------------------------------------------- rules (no command: test_departures.py)

def when(iso: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso else None


def minutes(a: dt.datetime, b: dt.datetime) -> float:
    return max(0.0, (b - a).total_seconds() / 60)


def share_under(values: list[float], share: float) -> float | None:
    """The value that this share of them stays under (0.5: the median)."""
    ranked = sorted(values)
    return round(ranked[min(len(ranked) - 1, int(share * len(ranked)))], 1) if ranked else None


def test_times(commit: dict, duration: str, jobs: bool = True) -> list[tuple[float, float]]:
    """[(wait, run)] in minutes of the tests of one commit. The check runs of a suite count as one run, from the first
    start to the last end. A commit status has no start: its wait is what is left between the commit and the status
    once the run it names is taken out, so it also holds the time before the push. Without `jobs` the check runs are
    left out: the code host refuses to start them, what they say is not a test."""
    said = []
    for c in (commit.get("status") or {}).get("contexts") or []:
        found = re.search(duration, c.get("description") or "")
        if found:
            run = int(found[1]) / 60
            said.append((max(0.0, minutes(when(commit["committedDate"]), when(c["createdAt"])) - run), run))
    if said or not jobs:
        return said
    for suite in (commit.get("checkSuites") or {}).get("nodes") or []:
        ran = [r for r in suite["checkRuns"]["nodes"]
               if r["startedAt"] and r["completedAt"] and r["conclusion"] not in ("SKIPPED", "CANCELLED")]
        if ran:
            start, end = min(when(r["startedAt"]) for r in ran), max(when(r["completedAt"]) for r in ran)
            if minutes(start, end) >= 0.3:      # a job refused before its first step ends at once: it tested nothing
                said.append((minutes(when(suite["createdAt"]), start), minutes(start, end)))
    return said


def judge(row: dict, opts: dict) -> tuple[str, list[str]]:
    """(state, reasons). stuck: one of the three times is past its second limit. The time to merge counts only where
    something went out in the window: a repository asleep is not a slow one. The reasons are codes, the page words them."""
    t = row["tests"] or {}
    level = {k: 0 if v is None else sum(v >= x for x in opts["limits"][k])
             for k, v in (("lead", (row["lead"] or {}).get("median") if row["closed"] else None), ("wait", t.get("wait_high")), ("run", t.get("run")))}
    ready = row["read"] - row["drafts"]
    crossed = ready >= FEW and row["crossing"] / ready >= opts["crossing"]
    grows = row["opened"] - row["closed"] >= opts["growth"]
    why = [code for code, on in (("no_room", level["wait"] == 2), ("long_tests", level["run"] == 2),
                                 ("same_files", crossed), ("grows", grows)) if on]
    if not why and level["lead"]:
        why = ["slow"]
    top = max(level.values())
    return "stuck" if top == 2 else "watch" if top or crossed or grows else "ok", why


def planes_of(repo: dict, meets: dict, name: str, opts: dict, silent: bool) -> list[dict]:
    """The open pull requests read, each with its state, where its tests are and where it stands (pr_tests.zone_of)."""
    out = []
    for p in repo["open"]["nodes"]:
        with_ = sorted(meets.get(f"{name}#{p['number']}", ()))
        state = ("draft" if p["isDraft"] else "conflict" if p["mergeable"] == "CONFLICTING" else "crossing" if with_ else "free")
        last = p["commits"]["nodes"]
        rollup = last[0]["commit"]["statusCheckRollup"] if last else None
        tests = pr_tests.tests_of(rollup, opts, jobs=not silent)
        steps = pr_tests.steps_of(rollup, tests["state"], name, opts)
        proto = pr_tests.is_prototype(p, opts)
        lacks = pr_tests.missing(state, tests["state"], steps, proto)
        out.append({"number": p["number"], "title": p["title"], "opened_at": p["createdAt"], "head": p.get("headRefOid"), "state": state,
                    "meets": with_[:8], "tests": tests, "steps": steps, "missing": lacks, "prototype": proto,
                    "zone": pr_tests.zone_of(tests["state"], lacks), **pr_tests.size_of(p, opts)})
    return out


def row_of(name: str, data: dict, opts: dict, shared: list[str], ci_says_nothing: str = "") -> dict:
    repo = data["repository"]
    opened, merged = repo["open"]["nodes"], repo["merged"]["nodes"]
    prs = [{"repo": name, "number": p["number"], "draft": p["isDraft"] or pr_tests.is_prototype(p, opts), "files": [f["path"] for f in p["files"]["nodes"]]}
           for p in opened]
    meets = tower.find_overlaps(prs, shared)
    lead = [minutes(when(p["createdAt"]), when(p["mergedAt"])) for p in merged]
    times = [x for p in merged for c in p["commits"]["nodes"]
             for x in test_times(c["commit"], opts["duration"], jobs=not ci_says_nothing)]
    row = {
        "repo": name, "url": repo["url"], "open": repo["open"]["totalCount"],
        "read": len(opened),       # fewer than `open`: the drafts, conflicts and crossings are those of the ones read
        "drafts": sum(p["isDraft"] for p in opened),
        "conflicts": sum(p["mergeable"] == "CONFLICTING" and not p["isDraft"] for p in opened),
        "crossing": len(meets),
        "opened": data["opened"]["issueCount"], "closed": data["closed"]["issueCount"],
        "lead": {"median": share_under(lead, .5), "low": share_under(lead, .1), "high": share_under(lead, .9),
                 "n": len(lead)} if len(lead) >= FEW else None,
        "tests": {"wait": share_under([w for w, _ in times], .5), "wait_high": share_under([w for w, _ in times], .9),
                  "run": share_under([r for _, r in times], .5), "n": len(times)} if len(times) >= FEW_RUNS else None,
        "tests_unread": "" if len(times) >= FEW_RUNS else ci_says_nothing or "trop peu de tests chronométrés",
    }
    row["prs"] = planes_of(repo, meets, name, opts, bool(ci_says_nothing))
    # What left the queue by the runway since yesterday: the page tells a merge from a pull request closed.
    row["merged"] = [{"number": p["number"], "commit": (p.get("mergeCommit") or {}).get("oid"),
                      "minutes": round(minutes(when(p["createdAt"]), when(p["mergedAt"])), 1)} for p in merged if p.get("number") and NOW - when(p["mergedAt"]) < dt.timedelta(days=1)]
    row["state"], row["why"] = judge(row, opts)
    # How long the queue takes to empty at the window's pace if nothing came in. Said only when enough went out.
    ready = row["open"] - row["drafts"]
    row["empty_h"] = round(ready / row["closed"] * opts["days"] * 24, 1) if row["closed"] >= 10 * opts["days"] else None
    return row


def about(node: dict) -> dict:
    """What the list says of one repository. `private`, `fork` and `archived` are for the page of this machine only."""
    prs = node["pullRequests"]
    return {"url": node["url"], "private": node["isPrivate"], "fork": node["isFork"], "archived": node["isArchived"],
            "pushed_at": node["pushedAt"], "open": prs["totalCount"], "moved_at": prs["nodes"][0]["updatedAt"] if prs["nodes"] else None}


def still(row: dict | None, seen: list, opts: dict) -> bool:
    """Whether a row of the last reading still holds: nothing moved since, no test under way in it, and it is not old. A
    commit status changes nothing the list shows, so a repository touched within the hour is always read again."""
    if not row or row.get("seen") != seen or not row.get("read_at"):
        return False
    lately = [when(x) for x in seen[1:3] if x]
    return (minutes(when(row["read_at"]), NOW) < opts["keep_minutes"] and all(minutes(x, NOW) > 60 for x in lately)
            and not any(p["tests"]["state"] in ("running", "queued") or "run" in p["steps"].values() for p in row["prs"]))


def active(doc: dict, source: str, most: int, alone: bool = True, known: dict | None = None) -> list[str]:
    """The source's repositories with an open pull request, or with a merge yesterday or today; the longest queues first.
    `known`, the list of all of them, has the last word on what is open; an archived one is never read.
    The tower's merges do not say which host they come from: with more than one GitHub source (`alone` false) they are
    left out, so that a repository's name is never sent to a host that is not its own."""
    n: dict = {}
    for r in doc.get("rows", []):
        if r.get("source") == source and r.get("cat") != "branch":
            n[r["repo"]] = n.get(r["repo"], 0) + 1
    for repo, days in (doc.get("flow") or {}).items() if alone else ():
        if sum(days[-2:]):
            n.setdefault(repo, 0)
    for repo, k in (known or {}).items():
        if k["archived"] or not k["open"] and n.get(repo):
            n.pop(repo, None)
        elif k["open"]:
            n[repo] = k["open"]
    return sorted(n, key=lambda r: (-n[r], r))[:most]


# ---------------------------------------------------------------- reading

def run(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CALL_SECONDS,
                           shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, type(e).__name__
    return p.returncode, p.stdout


def floor_minutes(cost: int) -> int:
    """How often the board may be read at most, from what this pass cost, to stay under SHARE points an hour."""
    return max(5, math.ceil(cost * 60 / SHARE))


def ask(cmd: list[str], host: str) -> dict | None:
    if host:
        cmd = [*cmd[:2], "--hostname", host, *cmd[2:]]
    code, out = run(cmd)
    try:
        return None if code else json.loads(out)
    except ValueError:
        return None


def fetch(name: str, since: str, host: str, spent: dict) -> dict:
    """One repository's data, its open pull requests read to the last page (PAGES at most). Raises when the host answers
    anything else than what was asked: the caller counts that repository as not read. `spent` keeps the points."""
    owner, repo = name.split("/", 1)

    def query(text: str, **values: str) -> dict:
        cmd = ["gh", "api", "graphql", "-f", "query=" + text, "-f", "o=" + owner, "-f", "n=" + repo]
        for k, v in values.items():
            cmd += ["-f", f"{k}={v}"]
        data = ask(cmd, host)["data"]
        limit = data.get("rateLimit") or {}         # a host without limits answers null
        spent["cost"] += limit.get("cost") or 0
        spent["remaining"] = limit.get("remaining", spent["remaining"])
        return data

    data = query(QUERY, opened=f"repo:{name} is:pr created:>={since}", closed=f"repo:{name} is:pr closed:>={since}")
    first = page = data["repository"]["open"]
    for _ in range(PAGES - 1):
        if not page["pageInfo"]["hasNextPage"]:
            break
        page = query(MORE, after=page["pageInfo"]["endCursor"])["repository"]["open"]
        first["nodes"] += page["nodes"]
    return data


def everything(owners: list[str], host: str, spent: dict) -> dict | None:
    """Every repository of these owners, by name (`about`); None when the host did not say them all."""
    known: dict = {}
    for owner in owners:
        after = ""
        while True:
            cmd = ["gh", "api", "graphql", "-f", "query=" + ALL, "-f", "o=" + owner, *(["-f", "after=" + after] if after else [])]
            try:
                data = ask(cmd, host)["data"]
                spent["cost"] += (data.get("rateLimit") or {}).get("cost") or 0
                page = data["repositoryOwner"]["repositories"]
                known.update({x["nameWithOwner"]: about(x) for x in page["nodes"]})
                after = page["pageInfo"]["endCursor"] if page["pageInfo"]["hasNextPage"] else ""
            except (KeyError, TypeError, AttributeError, IndexError):
                return None
            if not after:
                break
    return known


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg, out = json.loads(Path(args.config).read_text(encoding="utf-8")), Path(args.out)
    mine = cfg.get("departures") or {}
    opts = {**DEFAULTS, **mine, "limits": {**DEFAULTS["limits"], **(mine.get("limits") or {})}}
    doc = tower.read_json(out / "tower.json")
    if not doc:
        print("tower.json is missing: run tower.py first")
        return 1
    silent = {c["match"]: c["reason"] for c in cfg.get("ci_unusable", [])}
    for r in (tower.read_json(out / "coverage.json") or {}).get("repos", []):
        if r["verdict"] == "phantom":
            silent.setdefault(r["repo"], "l’hébergeur refuse de lancer les jobs")
    since = (NOW - dt.timedelta(days=opts["days"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    rows, others, errors, tried, cost, kept = [], [], [], 0, 0, 0
    steps = opts["sizes"]
    if not (isinstance(steps, list) and len(set(map(str, steps))) == 4 and all(type(x) in (int, float) and x > 0 for x in steps)):
        errors.append("Réglage « sizes » ignoré : il faut quatre seuils différents, pour cinq avions")
        opts["sizes"] = DEFAULTS["sizes"]
    try:
        before = {r["repo"]: r for r in tower.read_json(out / "departures.json")["repos"]}
    except (ValueError, KeyError, TypeError):       # none yet, or one that cannot be read: every row is made again
        before = {}
    # A changed setting changes the rows: it is part of what a row was read from.
    settings = hashlib.sha256(json.dumps([opts, silent, cfg.get("shared_files")], sort_keys=True).encode()).hexdigest()[:12]
    hosts = [s for s in cfg["sources"] if s["type"] == "github"]
    for src in hosts:
        host = src.get("host", "")
        left = ask(["gh", "api", "rate_limit"], host)
        try:
            spent = {"cost": 0, "remaining": left["resources"]["graphql"]["remaining"]}
        except (KeyError, TypeError):
            spent = {"cost": 0, "remaining": None}
        enough = spent["remaining"] is None or spent["remaining"] >= opts["keep_calls"]
        known = everything(src.get("owners") or [], host, spent) if enough else {}
        if known is None:
            errors.append(f"{src['name']} : liste des dépôts non lue, seuls les actifs sont montrés")
            known = {}
        names = active(doc, src["name"], opts["max_repos"], alone=len(hosts) == 1, known=known)
        others += [{"repo": n, **k} for n, k in known.items() if n not in names]
        for name in names:
            k = known.get(name) or {}
            seen = [k.get("open"), k.get("moved_at"), k.get("pushed_at"), settings]
            if k and still(before.get(name), seen, opts):
                rows.append(before[name])
                tried, kept = tried + 1, kept + 1
                continue
            if spent["remaining"] is not None and spent["remaining"] < opts["keep_calls"]:
                print(f"{src['name']}: {spent['remaining']} points left for the hour, {opts['keep_calls']} are kept: stopped, the last reading stays")
                return 0
            tried += 1
            quiet = next((why for m, why in silent.items() if fnmatch.fnmatch(name, m)), "")
            try:
                row = row_of(name, fetch(name, since, host, spent), opts, cfg.get("shared_files", []), quiet)
                rows.append({**row, **{x: k.get(x) for x in ("private", "fork")}, "read_at": NOW.isoformat(), "seen": seen})
            except (KeyError, TypeError, ValueError, AttributeError):   # an answer cut short, or of another shape
                errors.append(f"{name} : non lu")
        cost += spent["cost"]
    if tried and not rows:
        print("no repository could be read: the last reading stays")
        return 1
    rank = {"stuck": 0, "watch": 1, "ok": 2}
    rows.sort(key=lambda r: (rank[r["state"]], -r["open"], r["repo"]))
    others.sort(key=lambda r: (r["archived"], r["repo"].lower()))
    text = json.dumps({"at": NOW.isoformat(), "days": opts["days"], "limits": opts["limits"], "sizes": sorted(opts["sizes"])[:4], "cost": cost, "fast_minutes": opts["fast_minutes"],
                       "floor_minutes": floor_minutes(cost), "repos": rows, "others": others,
                       "errors": errors}, ensure_ascii=False, indent=1)
    part = out / f"departures.{os.getpid()}.tmp"    # changed in one go: the server may read it, another pass may write it
    part.write_text(text, encoding="utf-8")
    part.replace(out / "departures.json")
    print(f"departures: {len(rows)} repositories, {sum(r['state'] == 'stuck' for r in rows)} stuck, {kept} unchanged, {len(others)} without any, {len(errors)} not read, {cost} points")
    return 0


if __name__ == "__main__":
    sys.exit(main())
