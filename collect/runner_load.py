"""Runner load: where the CI jobs ran over the last days, how long they waited and how long they took.

Usage:  python runner_load.py [--config config.json] [--out out]

Per pool of runners (the code host's hosted runners by label, each self-hosted runner by name): the jobs it ran, the
minutes it was busy, how long a job waited before it started, what is queued or running now. Per repository: the same,
plus the runs the code host refused before any step. Then the jobs that cost the most time. No model, no write anywhere
but --out (runners.json, runners.html).

Sources: the `github` sources of config.json (the gh CLI). It reads a job's timings, never its log. A runner another
code host or a machine holds (Forgejo, a cluster, a local CI) is not read here and the page says so.
It reads out/coverage.json when it exists, to skip the job reads of a repository whose runs are all refused.
Everything tunable is under the optional `runners` key; DEFAULTS is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import html
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "days": 7,                # the window read
    "runs_per_repo": 25,      # newest runs of the window whose jobs are read, per repository
    "include_forks": False,
    "ignore": [],             # globs on owner/name
    "workers": 8,
    "slow_wait_seconds": 120,  # a pool whose 9 jobs in 10 start later than this is short of runners
    # hosted labels and what a minute on them counts for a private repository (the code host's own multipliers)
    "weights": {"ubuntu": 1, "windows": 2, "macos": 10},
    # [{name, note}]: pools this cannot read, shown so that nobody takes the page for the whole picture
    "unread": [],
}


def run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def parse(iso: str) -> dt.datetime:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))


# ---------------------------------------------------------------- rules (no network: test_runner_load.py)

def pool_of(job: dict) -> tuple[str, str]:
    """(pool name, kind) of a job: a hosted runner is pooled by its label, a self-hosted one stands alone."""
    labels = [x.lower() for x in job.get("labels") or []]
    if (job.get("runner_group_name") or "") == "GitHub Actions" or (not job.get("runner_name") and
                                                                    "self-hosted" not in labels):
        label = next((x for x in labels if x.split("-")[0] in ("ubuntu", "windows", "macos")), labels[0] if labels
                     else "inconnu")
        return f"hébergé · {label}", "hosted"
    return job.get("runner_name") or "auto-hébergé · " + ",".join(x for x in labels if x != "self-hosted"), "self"


def shape(job: dict) -> dict | None:
    """What is kept of a job: its timings and where it ran. None for a job that never started."""
    if not job.get("started_at") or not job.get("steps"):
        return None
    created, started = parse(job["created_at"]), parse(job["started_at"])
    done = parse(job["completed_at"]) if job.get("completed_at") else None
    pool, kind = pool_of(job)
    return {"name": job["name"], "pool": pool, "kind": kind, "day": started.date().isoformat(),
            "wait": max(0.0, (started - created).total_seconds()),
            "took": max(0.0, (done - started).total_seconds()) if done else None,
            "state": "running" if not done else job.get("conclusion") or ""}


def weight_of(pool: str, private: bool, weights: dict) -> float:
    """What a minute of this pool counts on the bill: nothing for a public repository or a self-hosted runner."""
    if not private or not pool.startswith("hébergé"):
        return 0.0
    return next((w for k, w in weights.items() if k in pool), 1.0)


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def summarise(jobs: list[dict], days: list[str], slow_wait: int) -> dict:
    """The figures of a set of jobs (a pool's or a repository's)."""
    done = [j for j in jobs if j["took"] is not None]
    waits = [j["wait"] for j in jobs]
    per_day = {d: 0.0 for d in days}
    for j in done:
        if j["day"] in per_day:
            per_day[j["day"]] += j["took"] / 60
    p90 = percentile(waits, 0.9)
    return {"jobs": len(jobs), "running": sum(j["took"] is None for j in jobs),
            "minutes": round(sum(j["took"] for j in done) / 60, 1),
            "billed": round(sum(j["took"] / 60 * j.get("weight", 0) for j in done), 1),
            "wait_median": round(statistics.median(waits), 1) if waits else 0.0, "wait_p90": round(p90, 1),
            "short": bool(jobs) and p90 > slow_wait, "per_day": [round(per_day[d], 1) for d in days]}


def heaviest(jobs: list[dict], top: int = 12) -> list[dict]:
    """The jobs that cost the most time over the window, grouped by repository and job name."""
    groups: dict = {}
    for j in jobs:
        if j["took"] is not None:
            groups.setdefault((j["repo"], j["name"], j["pool"]), []).append(j["took"])
    rows = [{"repo": r, "job": n, "pool": p, "runs": len(t), "minutes": round(sum(t) / 60, 1),
             "median": round(statistics.median(t) / 60, 1), "longest": round(max(t) / 60, 1)}
            for (r, n, p), t in groups.items()]
    return sorted(rows, key=lambda x: -x["minutes"])[:top]


def wanted(name: str, fork: bool, cfg: dict) -> bool:
    return not ((fork and not cfg["include_forks"]) or any(fnmatch.fnmatch(name, g) for g in cfg["ignore"]))


# ---------------------------------------------------------------- github

def gh_json(path: str, host: str):
    code, out = run(["gh", "api", *(["--hostname", host] if host else []), path])
    return None if code or not out.strip() else json.loads(out)


def github_repo(n: dict, rl: dict, since: str, refused_all: set[str], host: str) -> dict:
    name = n["nameWithOwner"]
    listing = gh_json(f"repos/{name}/actions/runs?created=%3E%3D{since}&per_page=100", host) or {}
    page = listing.get("workflow_runs", [])
    runs = [r for r in page if r.get("event") != "dynamic"]
    # the code host's own count of the window, less the dependency updates seen on this page
    total = max(len(runs), listing.get("total_count", 0) - (len(page) - len(runs)))
    out = {"repo": name, "url": n["url"], "private": n["isPrivate"], "runs": total,
           "queued": sum(r["status"] in ("queued", "waiting", "pending", "requested") for r in runs),
           "refused": 0, "unread_runs": 0, "jobs": []}
    if name.lower() in refused_all:       # every run there is refused before a step: nothing ran on any runner
        out["refused"] = sum(r["status"] == "completed" for r in runs)
        return out
    for r in runs[:rl["runs_per_repo"]]:
        jobs = (gh_json(f"repos/{name}/actions/runs/{r['id']}/jobs?per_page=100", host) or {}).get("jobs", [])
        kept = [s for s in (shape(j) for j in jobs) if s]
        if jobs and not kept and r["status"] == "completed":
            out["refused"] += 1
        for s in kept:
            out["jobs"].append({**s, "repo": name, "weight": weight_of(s["pool"], n["isPrivate"], rl["weights"])})
    out["unread_runs"] = max(0, total - rl["runs_per_repo"])
    return out


def github(src: dict, rl: dict, since: str, refused_all: set[str]) -> tuple[list[dict], list[dict], str]:
    repos, host = [], src.get("host", "")
    for owner in src["owners"]:
        code, out = run(["gh", "repo", "list", owner, "--limit", "1000", "--no-archived", "--json",
                         "nameWithOwner,isFork,isPrivate,pushedAt,url"])
        if code or not out.strip():
            return [], [], "gh n'a pas répondu (gh auth status ?)"
        repos += json.loads(out)
    keep = [r for r in repos if wanted(r["nameWithOwner"], r.get("isFork", False), rl) and r["pushedAt"][:10] >= since]
    with ThreadPoolExecutor(rl["workers"]) as pool:
        got = list(pool.map(lambda r: github_repo(r, rl, since, refused_all, host), keep))
        runners = list(pool.map(lambda r: (r["nameWithOwner"], (gh_json(
            f"repos/{r['nameWithOwner']}/actions/runners", host) or {}).get("runners", [])), keep))
    own = [{"name": x["name"], "repo": repo, "online": x.get("status") == "online", "busy": bool(x.get("busy")),
            "labels": [l["name"] for l in x.get("labels", [])]} for repo, lst in runners for x in lst]
    return [g for g in got if g["runs"]], own, ""


# ---------------------------------------------------------------- page

def refused_everywhere(out_dir: Path) -> set[str]:
    """Repositories whose every workflow is refused before a step, from the coverage map's last run."""
    try:
        repos = json.loads((out_dir / "coverage.json").read_text(encoding="utf-8"))["repos"]
    except (OSError, ValueError, KeyError):
        return set()
    return {r["repo"].lower() for r in repos
            if r["verdict"] == "phantom" and not any(w["state"] in ("ok", "red", "running") for w in r["workflows"])}


def settings(cfg: dict) -> dict:
    user = cfg.get("runners", {})
    return {**DEFAULTS, **user, "weights": {**DEFAULTS["weights"], **user.get("weights", {})}}


def page(doc: dict) -> str:
    tpl = (Path(__file__).parent / "runners_page.html").read_text(encoding="utf-8")
    data = json.dumps(doc, ensure_ascii=False).replace("<", "\\u003c")
    return tpl.replace("__TITLE__", html.escape(doc["title"])).replace("__DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    rl, out = settings(cfg), Path(args.out)
    days = [(NOW - dt.timedelta(days=i)).date().isoformat() for i in range(rl["days"] - 1, -1, -1)]

    repos, own, sources = [], [], []
    for src in cfg["sources"]:
        if src["type"] != "github":
            if src["type"] != "git":
                sources.append({"name": src["name"], "type": src["type"], "count": 0,
                                "error": "runners non lus : cet hébergeur n'est pas relevée ici"})
            continue
        got, runners, err = github(src, rl, days[0], refused_everywhere(out))
        for g in got:
            g["source"] = src["name"]
        repos, own = repos + got, own + runners
        sources.append({"name": src["name"], "type": "github", "count": len(got), "error": err})

    jobs = [j for r in repos for j in r["jobs"]]
    pools = []
    for name in sorted({j["pool"] for j in jobs} | {x["name"] for x in own}):
        mine = [j for j in jobs if j["pool"] == name]
        runner = next((x for x in own if x["name"] == name), None)
        pools.append({"name": name, "kind": "self" if runner else (mine[0]["kind"] if mine else "self"),
                      "online": runner["online"] if runner else None, "busy_now": runner["busy"] if runner else None,
                      **summarise(mine, days, rl["slow_wait_seconds"])})
    pools.sort(key=lambda p: -p["minutes"])
    rows = [{k: r[k] for k in ("source", "repo", "url", "private", "runs", "queued", "refused", "unread_runs")}
            | summarise(r["jobs"], days, rl["slow_wait_seconds"]) for r in repos]
    rows.sort(key=lambda r: (-r["minutes"], -r["refused"], r["repo"].lower()))
    doc = {"at": NOW.isoformat(timespec="minutes"), "title": rl.get("title", "Charge des runners"),
           "settings": {k: rl[k] for k in ("days", "runs_per_repo", "slow_wait_seconds")}, "days": days,
           "sources": sources, "unread": rl["unread"], "total": summarise(jobs, days, rl["slow_wait_seconds"]),
           "refused": sum(r["refused"] for r in repos), "pools": pools, "repos": rows, "heaviest": heaviest(jobs)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "runners.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "runners.html").write_text(page(doc), encoding="utf-8")
    t = doc["total"]
    print(f"{t['jobs']} jobs, {t['minutes']} min sur {rl['days']} j, attente médiane {t['wait_median']} s, "
          f"9 sur 10 démarrent en moins de {t['wait_p90']} s ; {doc['refused']} exécution(s) refusée(s)")
    for p in pools:
        print(f"  {p['name']:28} {p['jobs']:5} jobs {p['minutes']:8} min  attente p90 {p['wait_p90']} s"
              + ("  À COURT" if p["short"] else ""))
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
