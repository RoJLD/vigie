"""Coverage map: which checks each repository declares, and which of them really ran.

Usage:  python coverage.py [--config config.json] [--out out]

A check that is declared proves nothing, and neither does a red or green mark: a code host can refuse to start a job and
still report a failure in a few seconds without running a step. This reads, per repository, the workflow files, their
last runs, whether a run executed at least one step, and the commit statuses another runner posted on the default
branch. No model, no write anywhere but --out (coverage.json, coverage.html).

Sources are the tower's own (`sources` of config.json): github (the gh CLI), forgejo and gitlab (REST, token read from
the environment variable the config names), git (local checkouts with no code host named: files only, runs unknown).
Everything tunable is under the optional `coverage` key of the config; DEFAULTS below is what an absent key means.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import workflow_file

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "active_days": 30,        # a repository pushed longer ago than this is left out
    "fresh_days": 14,         # a real run older than this no longer counts as verifying
    "phantom_seconds": 30,    # a failure shorter than this is looked at: did any step run?
    "runs_sampled": 50,       # last runs read per repository
    "include_forks": False,
    "ignore": [],             # globs on owner/name
    "workers": 8,
    # what a workflow does, read from its file name and text (lower case, plain substrings)
    "kinds": {
        "test": ["pytest", "unittest", "npm test", "pnpm test", "npm run test", "pnpm run test", "vitest", "jest",
                 "playwright", "cargo test", "go test", "brain check", "ctest"],
        "lint": ["ruff", "eslint", "flake8", "mypy", "pyright", "prettier", "shellcheck", "run lint", "pnpm lint",
                 "typecheck", "tsc "],
        "security": ["gitleaks", "trivy", "semgrep", "bandit", "pip-audit", "codeql", "osv-scanner", "grype",
                     "cosign", "npm audit", "pnpm audit", "require-hashes", "supply-chain"],
        # no column of its own: the security posture reads it, since a job of the line above need not look for secrets
        "secrets": ["gitleaks", "trufflehog", "detect-secrets", "git-secrets", "secretlint", "ggshield"],
        "build": ["docker build", "buildx", "kaniko", "run build", "pnpm build", "python -m build", "vite build"],
        "deploy": ["kubectl", "helm upgrade", "argocd", "gh-pages", "deploy-pages", "upload-pages-artifact",
                   "npm publish", "twine upload", "gh release create", "docker push", "publish-"],
    },
}

KINDS = [("test", "Tests"), ("lint", "Lint et types"), ("security", "Sécurité"), ("build", "Build"),
         ("deploy", "Publication"), ("deps", "Dépendances")]

# The order is the sorting rule of the page: worst first.
VERDICTS = [
    ("phantom", "Refusée : lancée, aucune étape exécutée"),
    ("none", "Aucune vérification"),
    ("declared", "Déclarée, jamais vue tourner"),
    ("stale", "A tourné, mais plus récemment"),
    ("verified", "Vérifié pour de vrai"),
]

WORKFLOW_DIRS = [(".github/workflows", "github"), (".forgejo/workflows", "forgejo"), (".gitea/workflows", "forgejo")]
DEPS_FILES = [".github/dependabot.yml", ".github/dependabot.yaml", "renovate.json", ".renovaterc", ".renovaterc.json",
              ".github/renovate.json"]
HOOK_FILES = [".pre-commit-config.yaml", "lefthook.yml", ".husky"]


def run(cmd: list[str], cwd: str | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    return p.returncode, p.stdout


def parse(iso: str) -> dt.datetime:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))


def age_days(iso: str) -> float:
    return round((NOW - parse(iso)).total_seconds() / 86400, 1)


def fr(n: float) -> str:
    return str(n).replace(".", ",")


# ---------------------------------------------------------------- rules (no network: test_coverage.py)

def kinds_of(name: str, text: str, table: dict) -> list[str]:
    """What a workflow does, from its file name and text."""
    hay = (name + "\n" + text).lower()
    return [k for k, words in table.items() if any(w in hay for w in words)]


def workflow_kinds(path: str, text: str | None, table: dict) -> dict:
    """{kinds, and `unread` when its text could not be read}: what the jobs and steps that can run do. A word in a
    comment, in a disabled step or in a trigger's paths does nothing, and a file whose jobs are all off has no kind,
    whatever its name."""
    try:
        if text is None:
            raise workflow_file.Unreadable("not fetched")
        live = workflow_file.live_text(workflow_file.read(text))
    except workflow_file.Unreadable:
        return {"kinds": kinds_of(path, "", table), "unread": True}
    return {"kinds": kinds_of(path, live, table) if live else []}


def uncommented(text: str) -> str:
    """Another tool's file (.gitlab-ci.yml has its own structure): its text without the lines that are comments."""
    return "\n".join(x for x in text.split("\n") if not x.lstrip().startswith("#"))


def workflow_state(runs: list[dict], phantom_seconds: int, stepless) -> dict:
    """The state of one workflow from its runs, newest first. Each run: {status, conclusion, started, updated, id,
    event, branch}. `stepless(run)` answers whether a run executed no step at all (a network read: asked for failures
    only, three times per workflow at most). States: ok, red, phantom, running, never.
    `last_real` is the date of the newest run that executed steps, whatever the newest run is."""
    out = {"state": "never", "last": "", "last_real": "", "event": "", "branch": "", "note": ""}
    newest, asks, first_phantom = None, 3, None
    for r in runs:
        if r["status"] != "completed":
            if newest is None and out["state"] == "never":
                out.update(state="running", last=r["started"], event=r["event"], branch=r["branch"])
            continue
        if r["conclusion"] in ("skipped", "cancelled", "neutral", "stale"):
            continue
        short = (parse(r["updated"]) - parse(r["started"])).total_seconds() < phantom_seconds
        phantom = False
        if r["conclusion"] != "success":
            # a refused job can also sit in a queue first, so a long failure is looked at too; past three reads
            # per workflow, a short failure is taken as the refusal already seen and a long one as a real run
            if asks and (short or first_phantom is not False):
                asks -= 1
                phantom, note = stepless(r)
                if first_phantom is None:
                    first_phantom = phantom
                if phantom and note and not out["note"]:
                    out["note"] = note
            else:
                phantom = short and bool(first_phantom)
        if newest is None:
            newest = r
        if newest is r and out["state"] != "running":     # a run in progress stays the state shown
            out.update(state="phantom" if phantom else "ok" if r["conclusion"] == "success" else "red",
                       last=r["updated"], event=r["event"], branch=r["branch"])
        if not phantom:
            out["last_real"] = r["updated"]
            break
    return out


def verdict_of(workflows: list[dict], statuses: list[dict], fresh_days: int) -> tuple[str, str]:
    """(verdict, the reason shown) for a repository."""
    real = [w for w in workflows if w["last_real"]]
    fresh = [w for w in real if age_days(w["last_real"]) <= fresh_days and w["state"] in ("ok", "red", "running")]
    fresh_status = [s for s in statuses if s["state"] != "pending" and s["age"] <= fresh_days]
    phantoms = [w for w in workflows if w["state"] == "phantom"]
    if fresh or fresh_status:
        red = [w["name"] for w in fresh if w["state"] == "red"]
        why = f"{len(fresh) + len(fresh_status)} vérification(s) exécutée(s) dans les {fresh_days} derniers jours"
        if red:
            why += " ; en échec : " + ", ".join(red[:4])
        if phantoms:
            why += f" ; {len(phantoms)} autre(s) refusée(s) avant la première étape"
        return "verified", why
    if phantoms:
        note = next((w["note"] for w in phantoms if w["note"]), "")
        seen = max((w["last_real"] for w in phantoms if w["last_real"]), default="")
        why = f"{len(phantoms)} workflow(s) refusé(s) avant la première étape"
        if note:
            why += " : " + note
        if seen:
            why += f" ; dernière vraie exécution il y a {fr(age_days(seen))} j"
        return "phantom", why
    if real or statuses:
        last = max([w["last_real"] for w in real] or [""])
        return "stale", (f"dernière vraie exécution il y a {fr(age_days(last))} j" if last
                         else "seulement des statuts anciens ou en attente")
    if workflows:
        unread = [w for w in workflows if w["state"] == "unread"]
        if len(unread) == len(workflows):
            return "declared", "workflows déclarés, exécutions non lues (hébergeur non joint)"
        return "declared", f"{len(workflows)} workflow(s) déclaré(s), aucune exécution dans l'échantillon"
    return "none", "aucun workflow, aucun statut posté sur la branche par défaut"


def kind_cells(workflows: list[dict], deps: dict, fresh_days: int) -> dict:
    """kind -> runs (a workflow of that kind really ran recently), phantom, declared, none, or unknown (none seen, and
    a workflow's text was not read: it may do that)."""
    rank = {"none": 0, "declared": 1, "phantom": 2, "runs": 3}
    cells = {k: "none" for k, _ in KINDS} | {"secrets": "none"}
    for w in workflows:
        if w["last_real"] and age_days(w["last_real"]) <= fresh_days and w["state"] != "phantom":
            s = "runs"
        elif w["state"] == "phantom":
            s = "phantom"
        else:
            s = "declared"
        for k in w["kinds"]:
            if k in cells and rank[s] > rank[cells[k]]:
                cells[k] = s
    if any(w.get("unread") for w in workflows):
        cells = {k: "unknown" if v == "none" and k != "deps" else v for k, v in cells.items()}
    if deps.get("file"):
        cells["deps"] = "runs" if deps.get("ran") else "declared"
    return cells


# ---------------------------------------------------------------- github

def gh_json(path: str, host: str = "", raw: bool = False):
    cmd = ["gh", "api", path]
    if host:
        cmd[2:2] = ["--hostname", host]
    if raw:
        cmd += ["-H", "Accept: application/vnd.github.raw"]
    code, out = run(cmd)
    if code or not out.strip():
        return None
    return out if raw else json.loads(out)


def shape(r: dict) -> dict:
    return {"id": r["id"], "name": r.get("name") or "", "status": r["status"], "conclusion": r.get("conclusion") or "",
            "started": r.get("run_started_at") or r["created_at"], "updated": r["updated_at"],
            "event": r.get("event") or "", "branch": r.get("head_branch") or ""}


def github_repo(repo: dict, cov: dict, host: str) -> dict:
    name, branch = repo["nameWithOwner"], (repo.get("defaultBranchRef") or {}).get("name") or "main"
    files: dict = {}        # workflow path -> {codehost, text}
    for d, codehost in WORKFLOW_DIRS:
        for f in gh_json(f"repos/{name}/contents/{d}?ref={branch}", host) or []:
            if isinstance(f, dict) and f.get("type") == "file" and f["name"].endswith((".yml", ".yaml")):
                files[f["path"]] = {"codehost": codehost, "text": gh_json(f"repos/{name}/contents/{f['path']}?ref={branch}",
                                                                    host, raw=True)}
    root = {f["name"] for f in gh_json(f"repos/{name}/contents/?ref={branch}", host) or [] if isinstance(f, dict)}
    dot = {".github/" + f["name"] for f in gh_json(f"repos/{name}/contents/.github?ref={branch}", host) or []
           if isinstance(f, dict)}
    present = root | dot
    deps = {"file": next((f for f in DEPS_FILES if f in present), ""), "ran": False}
    hooks = [f for f in HOOK_FILES if f in present]

    data = gh_json(f"repos/{name}/actions/runs?per_page={cov['runs_sampled']}", host) or {}
    by_path: dict = {}
    for r in data.get("workflow_runs", []):
        if r.get("event") == "dynamic":         # the code host's own dependency updates, not a check of the code
            deps["ran"] = deps["ran"] or r.get("conclusion") == "success"
            deps["file"] = deps["file"] or "dependabot (réglé côté hébergeur)"
            continue
        by_path.setdefault(r.get("path") or r.get("name") or "?", []).append(shape(r))

    def stepless(r: dict) -> tuple[bool, str]:
        read = gh_json(f"repos/{name}/actions/runs/{r['id']}/jobs?per_page=30", host)
        if not isinstance(read, dict):      # not read: a failure stays a failure, never a run that executed nothing
            return False, ""
        jobs = read.get("jobs", [])
        if any(j.get("steps") for j in jobs):
            return False, ""
        note = ""
        for j in jobs[:1]:
            for a in gh_json(f"repos/{name}/check-runs/{j['id']}/annotations", host) or []:
                note = " ".join((a.get("message") or "").split()).split(". ")[0][:160]   # its first sentence
                break
        return True, note

    workflows = []
    for path in sorted(set(files) | set(by_path)):
        f = files.get(path)
        runs = by_path.get(path, [])
        if f and f["codehost"] == "github" and not runs:   # crowded out of the sample by busier workflows: ask for its own
            own = gh_json(f"repos/{name}/actions/workflows/{Path(path).name}/runs?per_page=10", host) or {}
            runs = [shape(r) for r in own.get("workflow_runs", [])]
        if f and f["codehost"] != "github":     # a file another code host runs: this code host cannot say whether it ran
            st = {"state": "unread", "last": "", "last_real": "", "event": "", "branch": "", "note": ""}
        else:
            st = workflow_state(runs, cov["phantom_seconds"], stepless)
        workflows.append({"file": path, "name": (runs[0]["name"] if runs else "") or Path(path).stem,
                          "codehost": f["codehost"] if f else "github", "declared": bool(f),
                          **(workflow_kinds(path, f["text"], cov["kinds"]) if f
                             else {"kinds": kinds_of(path, "", cov["kinds"])}), **st})

    statuses = []
    for s in (gh_json(f"repos/{name}/commits/{branch}/status", host) or {}).get("statuses", []):
        statuses.append({"context": s["context"], "state": s["state"], "age": age_days(s["updated_at"])})
    return finish({"source": "", "repo": name, "url": repo.get("url") or f"https://github.com/{name}",
                   "private": repo.get("isPrivate", False), "pushed": age_days(repo["pushedAt"]), "default": branch},
                  workflows, statuses, deps, hooks, cov)


def github(src: dict, cov: dict) -> tuple[list[dict], str]:
    repos = []
    for owner in src["owners"]:
        code, out = run(["gh", "repo", "list", owner, "--limit", "1000", "--no-archived", "--json",
                         "nameWithOwner,isFork,isPrivate,pushedAt,defaultBranchRef,url"])
        if code or not out.strip():
            return [], "gh n'a pas répondu (gh auth status ?)"
        repos += json.loads(out)
    keep = [r for r in repos if wanted(r["nameWithOwner"], r.get("isFork", False), r["pushedAt"], cov)]
    with ThreadPoolExecutor(cov["workers"]) as pool:
        return list(pool.map(lambda r: github_repo(r, cov, src.get("host", "")), keep)), ""


# ---------------------------------------------------------------- forgejo, gitlab, git

def rest(url: str, token: str, header: str):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        req.add_unredirected_header(header, token)  # a redirect to another host never carries the token
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def forgejo(src: dict, cov: dict) -> tuple[list[dict], str]:
    """Works for Gitea too. Reads the workflow files and the Actions tasks; a task there has no step list in the
    API, so a short failure is reported as red, never as phantom."""
    token = os.environ.get(src.get("token_env", ""), "")
    auth = "token " + token if token else ""
    base, out = src["url"].rstrip("/"), []
    try:
        for repo in src["repos"]:
            info = rest(f"{base}/api/v1/repos/{repo}", auth, "Authorization")
            branch = info.get("default_branch", "main")
            files = {}
            for d, codehost in WORKFLOW_DIRS:
                try:
                    listing = rest(f"{base}/api/v1/repos/{repo}/contents/{d}?ref={branch}", auth, "Authorization")
                except urllib.error.HTTPError:
                    continue
                for f in listing:
                    if f.get("type") == "file" and f["name"].endswith((".yml", ".yaml")):
                        req = urllib.request.Request(f"{base}/api/v1/repos/{repo}/raw/{f['path']}?ref={branch}")
                        if auth:
                            req.add_unredirected_header("Authorization", auth)
                        with urllib.request.urlopen(req, timeout=15) as r:
                            files[f["path"]] = {"codehost": codehost, "text": r.read().decode("utf-8", "replace")}
            tasks = rest(f"{base}/api/v1/repos/{repo}/actions/tasks?limit={cov['runs_sampled']}", auth,
                         "Authorization").get("workflow_runs", [])
            by_path: dict = {}
            for t in tasks:
                status = "completed" if t.get("status") in ("success", "failure", "cancelled", "skipped") else "running"
                by_path.setdefault(t.get("workflow_id") or t.get("name") or "?", []).append({
                    "id": t.get("id"), "name": t.get("name") or "", "status": status,
                    "conclusion": t.get("status") if status == "completed" else "",
                    "started": t.get("run_started_at") or t.get("created_at"), "updated": t.get("updated_at"),
                    "event": t.get("event") or "", "branch": t.get("head_branch") or ""})
            workflows = []
            for path, f in sorted(files.items()):
                runs = by_path.get(Path(path).name, []) if f["codehost"] == "forgejo" else []
                st = (workflow_state(runs, cov["phantom_seconds"], lambda r: (False, "")) if f["codehost"] == "forgejo"
                      else {"state": "unread", "last": "", "last_real": "", "event": "", "branch": "", "note": ""})
                workflows.append({"file": path, "name": Path(path).stem, "codehost": f["codehost"], "declared": True,
                                  **workflow_kinds(path, f["text"], cov["kinds"]), **st})
            out.append(finish({"source": "", "repo": repo, "url": info.get("html_url", ""),
                               "private": info.get("private", False),
                               "pushed": age_days(info["updated_at"]) if info.get("updated_at") else None,
                               "default": branch}, workflows, [], {"file": "", "ran": False}, [], cov))
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        hint = (" : dépôt introuvable, ou privé sans jeton dans la variable " + src.get("token_env", "token_env")
                if "404" in str(e) else "")
        return out, f"non joint ({type(e).__name__}: {e}){hint}"
    return out, ""


def gitlab(src: dict, cov: dict) -> tuple[list[dict], str]:
    """One workflow per project, .gitlab-ci.yml, judged by its last pipelines. A pipeline has no step list here
    either: red, never phantom."""
    token = os.environ.get(src.get("token_env", ""), "")
    base, out = src.get("url", "https://gitlab.com").rstrip("/"), []
    if not token:
        return out, f"pas de jeton dans la variable {src.get('token_env', '(token_env absent)')}"
    try:
        for p in rest(f"{base}/api/v4/projects?membership=true&archived=false&per_page=100", token, "PRIVATE-TOKEN"):
            name, last = p["path_with_namespace"], p.get("last_activity_at") or NOW.isoformat()
            if not wanted(name, bool(p.get("forked_from_project")), last, cov):
                continue
            branch = p.get("default_branch") or "main"
            try:
                req = urllib.request.Request(
                    f"{base}/api/v4/projects/{p['id']}/repository/files/.gitlab-ci.yml/raw?ref="
                    + urllib.parse.quote(branch))
                req.add_unredirected_header("PRIVATE-TOKEN", token)
                with urllib.request.urlopen(req, timeout=15) as r:
                    text = r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError:
                text = None
            runs = []
            for x in rest(f"{base}/api/v4/projects/{p['id']}/pipelines?per_page={cov['runs_sampled']}", token,
                          "PRIVATE-TOKEN"):
                done = x["status"] in ("success", "failed", "canceled", "skipped")
                runs.append({"id": x["id"], "name": "pipeline", "status": "completed" if done else "running",
                             "conclusion": {"failed": "failure", "canceled": "cancelled"}.get(x["status"], x["status"])
                             if done else "", "started": x["created_at"], "updated": x["updated_at"],
                             "event": x.get("source") or "", "branch": x.get("ref") or ""})
            workflows = []
            if text is not None or runs:
                workflows.append({"file": ".gitlab-ci.yml", "name": "pipeline", "codehost": "gitlab",
                                  "declared": text is not None,
                                  "kinds": kinds_of(".gitlab-ci.yml", uncommented(text or ""), cov["kinds"]),
                                  **workflow_state(runs, cov["phantom_seconds"], lambda r: (False, ""))})
            out.append(finish({"source": "", "repo": name, "url": p.get("web_url", ""),
                               "private": p.get("visibility") != "public", "pushed": age_days(last), "default": branch},
                              workflows, [], {"file": "", "ran": False}, [], cov))
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        return out, f"non joint ({type(e).__name__}: {e})"
    return out, ""


def git_local(src: dict, cov: dict, known: set[str]) -> tuple[list[dict], str]:
    """Checkouts no code host above already covered: the files of the default branch as last fetched. git alone cannot
    say whether a check ran."""
    out, missing = [], []
    for entry in src["checkouts"]:
        path, name = entry["path"], entry.get("name") or Path(entry["path"]).name
        if (entry.get("github") or "").lower() in known or name.lower() in {k.split("/")[-1] for k in known}:
            continue
        remote = entry.get("remote", "origin")
        code, head = run(["git", "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD"], cwd=path)
        if code:
            missing.append(name)
            continue
        ref = head.strip()
        _, listing = run(["git", "ls-tree", "-r", "--name-only", ref, "--", ".github", ".forgejo", ".gitea",
                          ".gitlab-ci.yml", *HOOK_FILES, "renovate.json"], cwd=path)
        paths = listing.splitlines()
        workflows = []
        for p in paths:
            codehost = next((f for d, f in WORKFLOW_DIRS if p.startswith(d + "/")), "gitlab" if p == ".gitlab-ci.yml" else "")
            if codehost and p.endswith((".yml", ".yaml")):
                code, text = run(["git", "show", f"{ref}:{p}"], cwd=path)
                does = ({"kinds": kinds_of(p, uncommented(text), cov["kinds"])} if codehost == "gitlab"
                        else workflow_kinds(p, None if code else text, cov["kinds"]))
                workflows.append({"file": p, "name": Path(p).stem, "codehost": codehost, "declared": True,
                                  **does, "state": "unread", "last": "",
                                  "last_real": "", "event": "", "branch": "", "note": ""})
        _, date = run(["git", "log", "-1", "--format=%cI", ref], cwd=path)
        out.append(finish({"source": "", "repo": name, "url": "", "private": None,
                           "pushed": age_days(date.strip()) if date.strip() else None,
                           "default": ref.split("/", 1)[-1]}, workflows, [],
                          {"file": next((f for f in DEPS_FILES if f in paths), ""), "ran": False},
                          [h for h in HOOK_FILES if any(p == h or p.startswith(h + "/") for p in paths)], cov))
    return out, ("introuvable : " + ", ".join(missing)) if missing else ""


# ---------------------------------------------------------------- common

def wanted(name: str, fork: bool, pushed: str, cov: dict) -> bool:
    return not ((fork and not cov["include_forks"]) or age_days(pushed) > cov["active_days"]
                or any(fnmatch.fnmatch(name, g) for g in cov["ignore"]))


def finish(row: dict, workflows: list[dict], statuses: list[dict], deps: dict, hooks: list[str], cov: dict) -> dict:
    verdict, why = verdict_of(workflows, statuses, cov["fresh_days"])
    for w in workflows:
        w["age"] = age_days(w["last"]) if w["last"] else None
        w["real_age"] = age_days(w["last_real"]) if w["last_real"] else None
    return {**row, "verdict": verdict, "why": why, "kinds": kind_cells(workflows, deps, cov["fresh_days"]),
            "workflows": workflows, "statuses": statuses, "deps": deps["file"], "hooks": hooks}


def settings(cfg: dict) -> dict:
    user = cfg.get("coverage", {})
    return {**DEFAULTS, **user, "kinds": {**DEFAULTS["kinds"], **user.get("kinds", {})}}


def page(doc: dict) -> str:
    tpl = (Path(__file__).parent / "coverage_page.html").read_text(encoding="utf-8")
    data = json.dumps(doc, ensure_ascii=False).replace("<", "\\u003c")
    return tpl.replace("__TITLE__", html.escape(doc["title"])).replace("__DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cov = settings(cfg)

    repos, sources = [], []
    for src in cfg["sources"]:
        if src["type"] == "git":
            continue
        got, err = {"github": github, "forgejo": forgejo, "gitlab": gitlab}[src["type"]](src, cov)
        for r in got:
            r["source"] = src["name"]
        repos += got
        sources.append({"name": src["name"], "type": src["type"], "count": len(got), "error": err})
    known = {r["repo"].lower() for r in repos}
    for src in cfg["sources"]:
        if src["type"] == "git":
            got, err = git_local(src, cov, known)
            for r in got:
                r["source"] = src["name"]
            repos += got
            sources.append({"name": src["name"], "type": "git", "count": len(got), "error": err})

    order = {k: i for i, (k, _) in enumerate(VERDICTS)}
    repos.sort(key=lambda r: (order[r["verdict"]], r["pushed"] if r["pushed"] is not None else 1e9, r["repo"].lower()))
    doc = {"at": NOW.isoformat(timespec="minutes"), "title": cov.get("title", "Carte de couverture des vérifications"),
           "settings": {k: cov[k] for k in ("active_days", "fresh_days", "phantom_seconds", "runs_sampled")},
           "kinds": KINDS, "verdicts": VERDICTS, "sources": sources, "repos": repos}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "coverage.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "coverage.html").write_text(page(doc), encoding="utf-8")
    for key, label in VERDICTS:
        n = sum(r["verdict"] == key for r in repos)
        if n:
            print(f"{n:4}  {label}")
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
