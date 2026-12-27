"""PR control tower: every open pull request of every configured source, sorted by what holds it.

Usage:  python tower.py [--config config.json] [--out out]

No model, no write anywhere but --out. Everything personal (accounts, hosts, repos, holds) lives in the config file.
Sources: github (through the gh CLI), forgejo and gitlab (REST, token read from the environment variable the config
names, never from the file), git (local checkouts: branches pushed with no pull request).
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import html
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

# The order is the sorting rule: a pull request lands in the first category that fits it.
CATEGORIES = [
    ("hold", "Attend un geste"),
    ("draft", "Brouillon"),
    ("conflict", "En conflit"),
    ("stacked", "Empilée sur une autre PR"),
    ("ci_red", "CI rouge"),
    ("ci_run", "CI en cours"),
    ("ordered", "Prête, à passer dans l'ordre"),
    ("free", "Prête, voie libre"),
    ("branch", "Branche poussée sans PR"),
]


def run(cmd: list[str], cwd: str | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    return p.returncode, p.stdout


def age_days(iso: str) -> float:
    return (NOW - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 86400


# ---------------------------------------------------------------- sources

GH_QUERY = """
query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: 40, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number title url isDraft createdAt updatedAt baseRefName headRefName mergeable
      author { login }
      repository { nameWithOwner defaultBranchRef { name } }
      files(first: 100) { nodes { path } }
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 60) { nodes {
        __typename
        ... on CheckRun { name status conclusion }
        ... on StatusContext { context state }
      } } } } } }
    } }
  }
}"""


def github(src: dict) -> tuple[list[dict], str]:
    prs, after = [], None
    q = " ".join(f"user:{o}" for o in src["owners"]) + " is:pr is:open archived:false"
    while True:
        cmd = ["gh", "api", "graphql", "-f", "query=" + GH_QUERY, "-f", "q=" + q]
        if src.get("host"):
            cmd[2:2] = ["--hostname", src["host"]]
        if after:
            cmd += ["-f", "after=" + after]
        code, out = run(cmd)
        if code or not out.strip():
            return prs, "gh n'a pas répondu (gh auth status ?)"
        s = json.loads(out)["data"]["search"]
        for n in s["nodes"]:
            if not n:
                continue
            red, running, seen = [], False, False
            rollup = (n["commits"]["nodes"] or [{}])[0].get("commit", {}).get("statusCheckRollup") or {}
            for c in (rollup.get("contexts") or {}).get("nodes", []):
                seen = True
                if c["__typename"] == "CheckRun":
                    if c["status"] != "COMPLETED":
                        running = True
                    elif c["conclusion"] in ("FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"):
                        red.append(c["name"])
                else:
                    if c["state"] == "PENDING":
                        running = True
                    elif c["state"] in ("FAILURE", "ERROR"):
                        red.append(c["context"])
            prs.append({
                "repo": n["repository"]["nameWithOwner"], "number": n["number"], "title": n["title"], "url": n["url"],
                "draft": n["isDraft"], "created": n["createdAt"], "updated": n["updatedAt"],
                "base": n["baseRefName"], "head": n["headRefName"],
                "default": (n["repository"]["defaultBranchRef"] or {}).get("name") or n["baseRefName"],
                "mergeable": {"MERGEABLE": "ok", "CONFLICTING": "conflict"}.get(n["mergeable"], "unknown"),
                "ci": "none" if not seen else "red" if red else "running" if running else "green",
                "red_checks": red, "files": [f["path"] for f in n["files"]["nodes"]],
                "author": (n["author"] or {}).get("login", ""),
            })
        if not s["pageInfo"]["hasNextPage"]:
            return prs, ""
        after = s["pageInfo"]["endCursor"]


def rest(url: str, token: str, header: str) -> list | dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        req.add_unredirected_header(header, token)  # a redirect to another host never carries the token
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def forgejo(src: dict) -> tuple[list[dict], str]:
    token = os.environ.get(src.get("token_env", ""), "")
    base, prs = src["url"].rstrip("/"), []
    try:
        for repo in src["repos"]:
            info = rest(f"{base}/api/v1/repos/{repo}", "token " + token if token else "", "Authorization")
            for n in rest(f"{base}/api/v1/repos/{repo}/pulls?state=open&limit=50", "token " + token if token else "",
                          "Authorization"):
                st = rest(f"{base}/api/v1/repos/{repo}/commits/{n['head']['sha']}/status",
                          "token " + token if token else "", "Authorization").get("state", "")
                prs.append({
                    "repo": repo, "number": n["number"], "title": n["title"], "url": n["html_url"],
                    "draft": n.get("draft", False) or n["title"].lower().startswith(("wip:", "draft:")),
                    "created": n["created_at"], "updated": n["updated_at"], "base": n["base"]["ref"],
                    "head": n["head"]["ref"], "default": info.get("default_branch", n["base"]["ref"]),
                    "mergeable": "ok" if n.get("mergeable") else "conflict",
                    "ci": {"success": "green", "failure": "red", "error": "red", "pending": "running"}.get(st, "none"),
                    "red_checks": [], "files": [], "author": (n.get("user") or {}).get("login", ""),
                })
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        hint = (" : dépôt introuvable, ou privé sans jeton dans la variable " + src.get("token_env", "token_env")
                if "404" in str(e) else "")
        return prs, f"non joint ({type(e).__name__}: {e}){hint}"
    return prs, ""


def gitlab(src: dict) -> tuple[list[dict], str]:
    token = os.environ.get(src.get("token_env", ""), "")
    base, prs = src.get("url", "https://gitlab.com").rstrip("/"), []
    if not token:
        return prs, f"pas de jeton dans la variable {src.get('token_env', '(token_env absent)')}"
    try:
        for n in rest(f"{base}/api/v4/merge_requests?state=opened&scope={src.get('scope', 'created_by_me')}"
                      "&per_page=100", token, "PRIVATE-TOKEN"):
            repo = n["references"]["full"].split("!")[0]
            pipe = (n.get("head_pipeline") or {}).get("status", "")
            prs.append({
                "repo": repo, "number": n["iid"], "title": n["title"], "url": n["web_url"], "draft": n.get("draft", False),
                "created": n["created_at"], "updated": n["updated_at"], "base": n["target_branch"],
                "head": n["source_branch"], "default": n["target_branch"],
                "mergeable": "conflict" if n.get("has_conflicts") else "ok",
                "ci": {"success": "green", "failed": "red", "running": "running", "pending": "running"}.get(pipe, "none"),
                "red_checks": [], "files": [], "author": (n.get("author") or {}).get("username", ""),
            })
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        return prs, f"non joint ({type(e).__name__}: {e})"
    return prs, ""


def git_local(src: dict, known_heads: set[tuple[str, str]]) -> tuple[list[dict], str]:
    """Branches a checkout knows on its remote, ahead of the default branch, recent, with no pull request.
    Reads the refs as they are: it never fetches, so it is as fresh as the checkout's last fetch."""
    out, missing = [], []
    for entry in src["checkouts"]:
        path, name = entry["path"], entry.get("name") or Path(entry["path"]).name
        remote = entry.get("remote", "origin")
        code, head = run(["git", "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD"], cwd=path)
        if code:
            missing.append(name)
            continue
        default = head.strip()
        had_pr = set()
        if entry.get("github"):   # branches that ever had a pull request there, merged or closed included
            _, js = run(["gh", "pr", "list", "-R", entry["github"], "--state", "all", "--limit", "4000", "--json",
                         "headRefName"])
            had_pr = {x["headRefName"] for x in json.loads(js or "[]")}
        _, refs = run(["git", "for-each-ref", f"refs/remotes/{remote}", "--no-merged", default,
                       "--format=%(refname:short)\t%(committerdate:iso-strict)\t%(subject)"], cwd=path)
        for line in refs.splitlines():
            ref, date, subject = (line.split("\t") + ["", ""])[:3]
            branch = ref.split("/", 1)[1] if "/" in ref else ref
            if branch in had_pr or any(fnmatch.fnmatch(branch, g) for g in src.get("ignore_branches", [])) or (name.lower(), branch) in known_heads or age_days(date) > src.get("max_age_days", 14):
                continue
            out.append({"repo": name, "number": 0, "title": f"{branch} : {subject}", "url": "", "draft": False,
                        "created": date, "updated": date, "base": default, "head": branch, "default": default,
                        "mergeable": "unknown", "ci": "none", "red_checks": [], "files": [], "author": "",
                        "branch_only": True})
    return out, ("introuvable : " + ", ".join(missing)) if missing else ""


# ---------------------------------------------------------------- sorting

def tag_exists(src: dict, repo: str, tag: str, cache: dict) -> bool:
    """Whether the tag is there, asked of the code host the pull request comes from. A host that does not answer,
    or a tag that cannot be looked for, is a tag that is not there: the hold stays."""
    key = (src.get("name", ""), repo, tag)
    if key not in cache:
        kind, token = src.get("type", "github"), os.environ.get(src.get("token_env", ""), "")
        quoted = urllib.parse.quote(tag, safe="")
        try:
            if kind == "github":
                cmd = ["gh", "api", f"repos/{repo}/git/ref/tags/{quoted}", "--silent"]
                if src.get("host"):
                    cmd[2:2] = ["--hostname", src["host"]]
                cache[key] = run(cmd)[0] == 0
            elif kind == "forgejo":
                rest(f"{src['url'].rstrip('/')}/api/v1/repos/{repo}/tags/{quoted}", "token " + token if token else "",
                     "Authorization")
                cache[key] = True
            elif kind == "gitlab":
                rest(f"{src.get('url', 'https://gitlab.com').rstrip('/')}/api/v4/projects/"
                     f"{urllib.parse.quote(repo, safe='')}/repository/tags/{quoted}", token, "PRIVATE-TOKEN")
                cache[key] = True
            else:
                cache[key] = False
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            cache[key] = False
    return cache[key]


def classify(pr: dict, cfg: dict, overlaps: dict, cache: dict) -> tuple[str, str]:
    """(category, the reason shown). First rule that fits wins: change the order here to change the sorting."""
    ident = f"{pr['repo']}#{pr['number']}"
    if pr.get("branch_only"):
        return "branch", "aucune PR ouverte pour cette branche"
    for h in cfg.get("holds", []):
        if fnmatch.fnmatch(ident, h["match"]) or fnmatch.fnmatch(pr["repo"], h["match"]):
            src = next((s for s in cfg.get("sources", []) if s.get("name") == pr.get("source")), {})
            if h.get("until_tag") and tag_exists(src, pr["repo"], h["until_tag"], cache):
                continue
            return "hold", f"{h['who']} : {h['reason']}"
    if pr["draft"]:
        return "draft", "marquée brouillon"
    if pr["mergeable"] == "conflict":
        return "conflict", "en conflit avec " + pr["base"]
    if pr["base"] != pr["default"]:
        return "stacked", "sa base est " + pr["base"]
    quiet = next((c for c in cfg.get("ci_unusable", []) if fnmatch.fnmatch(pr["repo"], c["match"])), None)
    if pr["ci"] == "red" and not quiet:
        return "ci_red", "en échec : " + ", ".join(pr["red_checks"][:4]) or "en échec"
    if pr["ci"] == "running":
        return "ci_run", "vérifications en cours"
    note = f" (CI ignorée : {quiet['reason']})" if quiet else " (aucune CI)" if pr["ci"] == "none" else ""
    others = overlaps.get(ident)
    if others:
        return "ordered", "mêmes fichiers que " + ", ".join("#" + str(n) for n in sorted(others)[:6]) + note
    return "free", "rien ne la retient" + note


def find_overlaps(prs: list[dict], shared: list[str]) -> dict:
    """ident -> numbers of the other open pull requests of the same repo that change a file it changes.
    Files matching `shared` (logs, generated views, registries a merge driver settles) do not count."""
    by_file: dict = {}
    for pr in prs:
        if pr.get("branch_only") or pr["draft"]:
            continue
        for f in pr["files"]:
            if not any(fnmatch.fnmatch(f, g) for g in shared):
                by_file.setdefault((pr["repo"], f), []).append(pr["number"])
    out: dict = {}
    for (repo, _), nums in by_file.items():
        if len(nums) > 1:
            for n in nums:
                out.setdefault(f"{repo}#{n}", set()).update(x for x in nums if x != n)
    return out


def convoys(rows: list[dict], overlaps: dict) -> None:
    """Ready pull requests that share files travel together: each connected group of a repo is a convoy, and its
    members get a rank, oldest first (the one opened first was written against the oldest main, so it lands first
    and the others catch up once each). Writes `convoy` and `rank` on the rows."""
    ready = {f"{r['repo']}#{r['number']}": r for r in rows if r["cat"] == "ordered"}
    seen, n = set(), 0
    for start in sorted(ready, key=lambda k: -ready[k]["age"]):
        if start in seen:
            continue
        group, todo = [], [start]
        while todo:
            k = todo.pop()
            if k in seen or k not in ready:
                continue
            seen.add(k)
            group.append(k)
            repo = ready[k]["repo"]
            todo += [f"{repo}#{x}" for x in overlaps.get(k, ())]
        n += 1
        for rank, k in enumerate(sorted(group, key=lambda k: -ready[k]["age"]), 1):
            ready[k]["convoy"], ready[k]["rank"], ready[k]["convoy_size"] = n, rank, len(group)


SEARCH_CAP = 1000   # the search API gives the first 1,000 results of a query, however many it counts

FLOW_QUERY = ("query($q:String!,$after:String){search(query:$q,type:ISSUE,first:100,after:$after){issueCount "
              "pageInfo{hasNextPage endCursor} "
              "nodes{... on PullRequest{mergedAt repository{nameWithOwner}}}}}")


def merged_between(src: dict, start: dt.datetime, end: dt.datetime) -> list[dict] | None:
    """The pull requests merged from `start` to `end`, both included. A window that holds more than the search gives
    is cut in two, down to one minute. None when the host did not answer, or when one minute still holds too many."""
    q = " ".join(f"user:{o}" for o in src["owners"]) + (
        f" is:pr is:merged merged:{start:%Y-%m-%dT%H:%M:%SZ}..{end:%Y-%m-%dT%H:%M:%SZ}")
    found, after = [], None
    for _ in range(SEARCH_CAP // 100 + 1):      # a hundred a page: a host that never says « last page » is left there
        cmd = ["gh", "api", "graphql", "-f", "query=" + FLOW_QUERY, "-f", "q=" + q]
        if src.get("host"):
            cmd[2:2] = ["--hostname", src["host"]]
        if after:
            cmd += ["-f", "after=" + after]
        code, out = run(cmd)
        try:
            s = None if code else json.loads(out)["data"]["search"]
        except (ValueError, KeyError, TypeError):
            s = None
        if not s:               # no answer, or an error answered in its place: not read, never a short count
            return None
        if s["issueCount"] > SEARCH_CAP:
            if end - start < dt.timedelta(minutes=1):
                return None
            middle = start + dt.timedelta(seconds=int((end - start).total_seconds()) // 2)
            before = merged_between(src, start, middle)
            rest_of_it = merged_between(src, middle + dt.timedelta(seconds=1), end) if before is not None else None
            return None if rest_of_it is None else before + rest_of_it
        found += [n for n in s["nodes"] if n]
        if not s["pageInfo"]["hasNextPage"]:
            return found
        after = s["pageInfo"]["endCursor"]
    return None


def github_flow(src: dict, days: int = 7) -> dict | None:
    """{repo: [merged pull requests per day, oldest day first]} over the last `days` days (UTC). None when they could
    not all be read: a day cut short would show as a quiet one."""
    first = (NOW - dt.timedelta(days=days - 1)).date()
    flow: dict = {}
    # A day at a time: a busy week goes past what one search gives.
    for day in range(days):
        start = dt.datetime.combine(first + dt.timedelta(days=day), dt.time(), dt.timezone.utc)
        got = merged_between(src, start, start + dt.timedelta(days=1, seconds=-1))
        if got is None:
            return None
        for n in got:
            flow.setdefault(n["repository"]["nameWithOwner"], [0] * days)[day] += 1
    return flow


# ---------------------------------------------------------------- page

def read_json(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def render(out: Path, cfg: dict) -> None:
    """The page, from what the scripts left in `out`: tower.json (this script), and when they have run,
    coverage.json (coverage.py) and release_train.json (release_train.py). Fetches nothing."""
    t = read_json(out / "tower.json")
    cov, train = read_json(out / "coverage.json"), read_json(out / "release_train.json")
    if cov:
        cov = {"at": cov["at"], "kinds": cov["kinds"], "verdicts": cov["verdicts"],
               "repos": [{k: r[k] for k in ("repo", "url", "verdict", "why", "kinds")} for r in cov["repos"]]}
    if train:
        train = {"at": train["at"], "states": train["states"], "untagged": train["untagged"] if isinstance(train["untagged"], int) else len(train["untagged"]), "pins": train["pins"],
                 "wagons": [{k: w.get(k) for k in ("repo", "url", "state", "why", "tag", "tag_age", "ahead", "held_prs",
                                                   "signature")} for w in train["wagons"]]}
    sec = read_json(out / "security.json")
    if sec:   # states and reasons only: never the list of sensitive paths, which stays in security.json
        sec = {"at": sec["at"], "checks": sec["checks"], "verdicts": sec["verdicts"],
               "matrix_error": sec.get("matrix_error"),
               "matrix": [{**{k: m.get(k) for k in ("control", "text", "priority", "declared", "measured", "reading")},
                           "absent_n": len(m.get("absent_in") or [])} for m in sec.get("matrix") or []],
               "repos": [{"repo": r["repo"], "url": r["url"], "verdict": r["verdict"], "alerts": r["alerts"],
                          "gaps": r["gaps"], "cells": {c: {"state": v["state"], "why": v.get("why", "")}
                                                       for c, v in r["cells"].items()}} for r in sec["repos"]]}
    run = read_json(out / "runners.json")
    if run:
        fig = ("jobs", "minutes", "wait_median", "wait_p90")
        run = {"at": run["at"], "days": run["days"], "total": run["total"], "refused": run["refused"],
               "unread": run.get("unread", []),
               "pools": [{k: p.get(k) for k in ("name", "kind", "online", "busy_now", "short", *fig)} for p in run["pools"]],
               "repos": [{k: r.get(k) for k in ("repo", "refused", *fig)} for r in run["repos"][:8]],
               "heaviest": run["heaviest"][:6]}
    ops = read_json(out / "ops.json")
    if ops:   # an alert's message is raw engine text: the page takes its level, subject and age only
        ops = {"at": ops["at"], "machine": ops.get("machine"), "areas": ops["areas"], "states": ops["states"],
               "counts": ops["counts"], "cluster": ops.get("cluster"), "nodes": ops.get("nodes") or [],
               "lines": [{k: x.get(k) for k in ("area", "name", "state", "why")} for x in ops["lines"]
                         if x.get("area") != "alerts" or x.get("kind") == "cluster_policy"],
               "alerts": [{k: a.get(k) for k in ("project", "level", "subject", "since_days")}
                          for a in ops.get("worst_alerts", [])]}
    title = cfg.get("title", "Tour de contrôle des PR")
    data = json.dumps({"security": sec, "runners": run, "ops": ops,"rows": t["rows"], "cats": CATEGORIES, "sources": t["sources"], "flow": t.get("flow", {}), "flow_unread": t.get("flow_unread", []),
                       "coverage": cov, "train": train, "at": t["at"][:16] + "Z", "title": title},
                      ensure_ascii=False).replace("<", "\\u003c")
    tpl = (Path(__file__).parent / "page.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(tpl.replace("__TITLE__", html.escape(title)).replace("__DATA__", data),
                                    encoding="utf-8")
    try:   # the app mockup, built from the same template so the two never drift (app_shell.py)
        import app_shell
        (out / "app").mkdir(exist_ok=True)
        (out / "app" / "index.html").write_text(
            app_shell.build(tpl).replace("__TITLE__", html.escape(title)).replace("__DATA__", data), encoding="utf-8")
    except (ImportError, AssertionError) as e:
        print(f"app mockup not built: {e}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    ap.add_argument("--render-only", action="store_true",
                    help="rebuild the page from what is already in --out, without reading any code host")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.render_only:
        render(Path(args.out), cfg)
        return 0

    prs, sources = [], []
    for src in cfg["sources"]:
        if src["type"] == "git":
            continue
        got, err = {"github": github, "forgejo": forgejo, "gitlab": gitlab}[src["type"]](src)
        for p in got:
            p["source"] = src["name"]
        prs += got
        sources.append({"name": src["name"], "type": src["type"], "count": len(got), "error": err})
    heads = {(p["repo"].split("/")[-1].lower(), p["head"]) for p in prs}
    for src in cfg["sources"]:
        if src["type"] == "git":
            got, err = git_local(src, heads)
            for p in got:
                p["source"] = src["name"]
            prs += got
            sources.append({"name": src["name"], "type": "git", "count": len(got), "error": err})

    # The coverage map (coverage.py), when it has run: a repo whose CI is refused before its first step ("phantom")
    # is a CI that says nothing, exactly like a `ci_unusable` entry written by hand.
    coverage = None
    cov_file = Path(args.out) / "coverage.json"
    if cov_file.exists():
        coverage = json.loads(cov_file.read_text(encoding="utf-8"))
        named = {c["match"] for c in cfg.get("ci_unusable", [])}
        cfg = {**cfg, "ci_unusable": cfg.get("ci_unusable", []) + [
            {"match": r["repo"], "reason": "l’hébergeur refuse de lancer les jobs"}
            for r in coverage["repos"] if r["verdict"] == "phantom" and r["repo"] not in named]}

    overlaps, cache, rows = find_overlaps(prs, cfg.get("shared_files", [])), {}, []
    no_holds = {**cfg, "holds": []}
    for p in prs:
        cat, why = classify(p, cfg, overlaps, cache)
        row = {"source": p["source"], "repo": p["repo"], "number": p["number"], "title": p["title"],
               "url": p["url"], "cat": cat, "why": why, "age": round(age_days(p["created"]), 1),
               "idle": round(age_days(p["updated"]), 1), "ci": p["ci"]}
        if cat == "hold":   # what it becomes once the gesture is done
            row["then"], row["then_why"] = classify(p, no_holds, overlaps, cache)
        rows.append(row)
    convoys(rows, overlaps)
    flow, flow_unread = {}, []
    for src in cfg["sources"]:
        if src["type"] == "github":
            got = github_flow(src)
            if got is None:
                flow_unread.append(src["name"])
            else:
                flow.update(got)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tower.json").write_text(json.dumps({"at": NOW.isoformat(), "sources": sources, "flow": flow,
                                                "flow_unread": flow_unread, "rows": rows},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / "history.jsonl").open("a", encoding="utf-8") as h:   # one line per run: the trend, later
        counts = {k: sum(r["cat"] == k for r in rows) for k, _ in CATEGORIES}
        h.write(json.dumps({"at": NOW.isoformat(timespec="minutes"), "counts": counts}) + "\n")
    render(out, cfg)
    for key, label in CATEGORIES:
        n = sum(r["cat"] == key for r in rows)
        if n:
            print(f"{n:4}  {label}")
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
