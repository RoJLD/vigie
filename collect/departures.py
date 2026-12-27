"""The departures board: per active repository, its queue of pull requests, how long one takes from its opening to its
merge, how long its tests wait and last, and what that says of the days to come.

Usage:  python departures.py [--config config.json] [--out out]

It tells two causes of a slow queue apart. A lack of room: the tests wait longer than they run. A repository grown
heavy: the tests themselves are long, and the open pull requests change the same files. No model, no write anywhere but
--out (departures.json). Which repositories are active comes from tower.json, so tower.py runs first. GitHub only.

One query per repository, and none once the account has fewer than `keep_calls` calls left for the hour: the last
reading stays.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import re
import sys
from pathlib import Path

import tower

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "max_repos": 20,        # the most repositories read in one pass, the longest queues first
    "days": 2,              # the window of what came in and what went out
    "keep_calls": 1500,     # nothing is read when fewer calls than this are left for the hour
    "duration": r"\bin (\d+) s\b",   # how a commit status says how long its run took, when it does
    # [watch, stuck], each in minutes: from opening to merge (median), the tests' wait (9 in 10 under), their run (median)
    "limits": {"lead": [30, 120], "wait": [20, 60], "run": [10, 30]},
    "crossing": 0.4,        # this share of the ready pull requests changing a file another one changes: watch
    "growth": 10,           # this many more opened than closed in the window: watch
}
FEW = 8                     # under this many pull requests, a share or a range is not said
FEW_RUNS = 15               # under this many timed test runs, the tests' times are not said

QUERY = """query($o:String!,$n:String!,$opened:String!,$closed:String!){ rateLimit{remaining}
 opened:search(type:ISSUE,query:$opened){issueCount} closed:search(type:ISSUE,query:$closed){issueCount}
 repository(owner:$o,name:$n){ url
  open:pullRequests(states:OPEN,first:60,orderBy:{field:CREATED_AT,direction:DESC}){totalCount
   nodes{number isDraft mergeable files(first:50){nodes{path}}}}
  merged:pullRequests(states:MERGED,first:60,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{createdAt mergedAt
   commits(last:1){nodes{commit{committedDate status{contexts{description createdAt}}
    checkSuites(first:8){nodes{createdAt checkRuns(first:20){nodes{startedAt completedAt conclusion}}}}}}}}}
 }}"""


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
    ready = row["open"] - row["drafts"]
    crossed = ready >= FEW and row["crossing"] / ready >= opts["crossing"]
    grows = row["opened"] - row["closed"] >= opts["growth"]
    why = [code for code, on in (("no_room", level["wait"] == 2), ("long_tests", level["run"] == 2),
                                 ("same_files", crossed), ("grows", grows)) if on]
    if not why and level["lead"]:
        why = ["slow"]
    top = max(level.values())
    return "stuck" if top == 2 else "watch" if top or crossed or grows else "ok", why


def row_of(name: str, data: dict, opts: dict, shared: list[str], ci_says_nothing: str = "") -> dict:
    repo = data["repository"]
    opened, merged = repo["open"]["nodes"], repo["merged"]["nodes"]
    prs = [{"repo": name, "number": p["number"], "draft": p["isDraft"], "files": [f["path"] for f in p["files"]["nodes"]]}
           for p in opened]
    lead = [minutes(when(p["createdAt"]), when(p["mergedAt"])) for p in merged]
    times = [x for p in merged for c in p["commits"]["nodes"]
             for x in test_times(c["commit"], opts["duration"], jobs=not ci_says_nothing)]
    row = {
        "repo": name, "url": repo["url"], "open": repo["open"]["totalCount"],
        "drafts": sum(p["isDraft"] for p in opened),
        "conflicts": sum(p["mergeable"] == "CONFLICTING" and not p["isDraft"] for p in opened),
        "crossing": len(tower.find_overlaps(prs, shared)),
        "opened": data["opened"]["issueCount"], "closed": data["closed"]["issueCount"],
        "lead": {"median": share_under(lead, .5), "low": share_under(lead, .1), "high": share_under(lead, .9),
                 "n": len(lead)} if len(lead) >= FEW else None,
        "tests": {"wait": share_under([w for w, _ in times], .5), "wait_high": share_under([w for w, _ in times], .9),
                  "run": share_under([r for _, r in times], .5), "n": len(times)} if len(times) >= FEW_RUNS else None,
        "tests_unread": "" if len(times) >= FEW_RUNS else ci_says_nothing or "trop peu de tests chronométrés",
    }
    row["state"], row["why"] = judge(row, opts)
    # How long the queue takes to empty at the window's pace if nothing came in. Said only when enough went out.
    ready = row["open"] - row["drafts"]
    row["empty_h"] = round(ready / row["closed"] * opts["days"] * 24, 1) if row["closed"] >= 10 * opts["days"] else None
    return row


def active(doc: dict, source: str, most: int, alone: bool = True) -> list[str]:
    """The source's repositories with an open pull request, or with a merge yesterday or today; the longest queues first.
    The tower's merges do not say which host they come from: with more than one GitHub source (`alone` false) they are
    left out, so that a repository's name is never sent to a host that is not its own."""
    n: dict = {}
    for r in doc.get("rows", []):
        if r.get("source") == source and r.get("cat") != "branch":
            n[r["repo"]] = n.get(r["repo"], 0) + 1
    for repo, days in (doc.get("flow") or {}).items() if alone else ():
        if sum(days[-2:]):
            n.setdefault(repo, 0)
    return sorted(n, key=lambda r: (-n[r], r))[:most]


# ---------------------------------------------------------------- reading

def ask(cmd: list[str], host: str) -> dict | None:
    if host:
        cmd = [*cmd[:2], "--hostname", host, *cmd[2:]]
    code, out = tower.run(cmd)
    try:
        return None if code else json.loads(out)
    except ValueError:
        return None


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

    rows, errors, tried = [], [], 0
    hosts = [s for s in cfg["sources"] if s["type"] == "github"]
    for src in hosts:
        host = src.get("host", "")
        left = ask(["gh", "api", "rate_limit"], host)
        remaining = left["resources"]["graphql"]["remaining"] if left else None
        for name in active(doc, src["name"], opts["max_repos"], alone=len(hosts) == 1):
            if remaining is not None and remaining < opts["keep_calls"]:
                print(f"{src['name']}: {remaining} calls left for the hour, {opts['keep_calls']} are kept: stopped, the last reading stays")
                return 0
            tried += 1
            owner, repo = name.split("/", 1)
            got = ask(["gh", "api", "graphql", "-f", "query=" + QUERY, "-f", "o=" + owner, "-f", "n=" + repo,
                       "-f", f"opened=repo:{name} is:pr created:>={since}", "-f", f"closed=repo:{name} is:pr closed:>={since}"], host)
            data = (got or {}).get("data")
            if not data or not data.get("repository"):
                errors.append(f"{name} : non lu")
                continue
            remaining = data["rateLimit"]["remaining"]
            quiet = next((why for m, why in silent.items() if fnmatch.fnmatch(name, m)), "")
            rows.append(row_of(name, data, opts, cfg.get("shared_files", []), quiet))
    if tried and not rows:
        print("no repository could be read: the last reading stays")
        return 1
    rank = {"stuck": 0, "watch": 1, "ok": 2}
    rows.sort(key=lambda r: (rank[r["state"]], -r["open"], r["repo"]))
    text = json.dumps({"at": NOW.isoformat(), "days": opts["days"], "limits": opts["limits"], "repos": rows,
                       "errors": errors}, ensure_ascii=False, indent=1)
    part = out / "departures.json.tmp"      # the server may read while this writes: the file changes in one go
    part.write_text(text, encoding="utf-8")
    part.replace(out / "departures.json")
    print(f"departures: {len(rows)} repositories, {sum(r['state'] == 'stuck' for r in rows)} stuck, {len(errors)} not read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
