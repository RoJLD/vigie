"""Security posture: per repository, which protections are in place and what is open.

Usage:  python security_posture.py [--config config.json] [--out out]

Seven checks per repository, each read from the code host and the default branch's file list: secrets (scanning on, open
alerts, tracked files with a sensitive name), known vulnerabilities, locked dependencies, actions pinned by commit,
workflow permissions, branch protection, a security policy. No model, no write anywhere but --out
(security.json, security.html).

It never reads a file's content except the workflow files, and never reads, prints or stores a secret's value: for
an alert it asks the code host for a count, and for a tracked file it keeps the repository and the path.

Sources: the `github` sources of config.json (the gh CLI). The other forges do not expose these settings through one
API; a repository only they hold is not listed. It reads out/coverage.json when it exists, to know whether a secret
scan really runs in CI. Everything tunable is under the optional `security` key; DEFAULTS is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import html
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import workflow_file

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "active_days": 30,
    "include_forks": False,
    "ignore": [],             # globs on owner/name
    "workers": 8,
    # tracked files whose NAME suggests a secret (globs on the file name, lower case); the content is never read
    "sensitive_names": [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*.jks", "id_rsa", "id_dsa",
                        "id_ecdsa", "id_ed25519", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml",
                        ".npmrc", ".pypirc", ".netrc", "*.tfstate"],
    # names that match the above and are known to hold no secret (globs on the file name or the whole path)
    "sensitive_allow": ["*.example", "*.sample", "*.template", "*.dist", ".env.test", "*.pub", "*cert.pem",
                        "*.crt", "*.age", "*.gpg", "*.enc", "*.sealed", "*/node_modules/*", "*/fixtures/*",
                        "*/testdata/*", "*/workflows/*", "*/templates/*", "*/contracts.lock/*"],
    # [{match (glob on owner/name), check (a key of CHECKS), reason}]: a gap the owner accepted, shown as such
    "accept": [],
    # The security standard this view measures against: a matrix file of the format hub.security-matrix/v1, read
    # from git ({checkout, file, ref}) so that a stale working tree does not matter. Absent: no comparison.
    "matrix": None,
    # which controls of that matrix each check gives evidence for, by their ids in your matrix: {"locks": ["X-1"]}.
    # A name the matrix does not hold shows as a control it lacks.
    "controls": {"secrets": [], "vulns": [], "locks": [], "actions": [], "perms": [], "branch": [], "policy": []},
    # controls the other views give evidence for: {control: view}; view is coverage (a test job really ran) or
    # release (the last version tag is signed)
    "controls_from_views": {},
}

# a cell's state in the matrix's words (present, partial, absent, unknown); na says nothing about a control
MATRIX_WORD = {"ok": "present", "accepted": "partial", "look": "partial", "gap": "absent", "alert": "absent",
               "unknown": "unknown"}

CHECKS = [("secrets", "Secrets"), ("vulns", "Vulnérabilités"), ("locks", "Dépendances verrouillées"),
          ("actions", "Actions épinglées"), ("perms", "Permissions des workflows"), ("branch", "Branche protégée"),
          ("policy", "Politique de sécurité")]

# The order is the sorting rule of the page.
VERDICTS = [("alert", "Quelque chose est ouvert"), ("gaps", "Des protections manquent"),
            ("unknown", "Rien d'ouvert parmi ce qui a été lu, le reste est inconnu"),
            ("sound", "Rien d'ouvert, rien ne manque")]

# what each cell can be: alert (the code host holds something open), look (a file's name asks for a look: nothing says it
# holds a secret), gap (a protection missing), accepted (a gap the owner accepted), ok, unknown (the code host would not
# say), na (does not apply)
LOCKS = {
    "node": (["package.json"], ["package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "bun.lock"]),
    "python": (["pyproject.toml", "requirements.txt", "requirements.in", "Pipfile"],
               ["uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock", "requirements.lock", "requirements-lock.txt",
                "constraints.txt"]),
    "rust": (["Cargo.toml"], ["Cargo.lock"]),
    "go": (["go.mod"], ["go.sum"]),
}


def run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def age_days(iso: str) -> float:
    return round((NOW - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 86400, 1)


# ---------------------------------------------------------------- rules (no network: test_security_posture.py)

def sensitive_files(paths: list[str], names: list[str], allow: list[str]) -> list[str]:
    """Tracked paths whose file name suggests a secret. Names only: nothing is opened."""
    out = []
    for p in paths:
        name = PurePosixPath(p).name.lower()
        if any(fnmatch.fnmatch(name, g) for g in names) and not any(
                fnmatch.fnmatch(name, a) or fnmatch.fnmatch("/" + p.lower(), a) for a in allow):
            out.append(p)
    return out


def unlocked(paths: list[str]) -> tuple[list[str], list[str]]:
    """(ecosystems with a manifest and no lock file anywhere, ecosystems found). node_modules and vendored trees
    do not count."""
    kept = [PurePosixPath(p) for p in paths
            if not any(part in ("node_modules", "vendor", "third_party") for part in PurePosixPath(p).parts)]
    names = {p.name for p in kept}
    found = [eco for eco, (manifests, _) in LOCKS.items() if names & set(manifests)]
    locked = {eco for eco in found if names & set(LOCKS[eco][1])}
    # python has no one lock file name: a folder of locks, or a text file named as a lock, counts
    if any("locks" in p.parts[:-1] or (p.suffix == ".txt" and "lock" in p.name.lower()) for p in kept):
        locked.add("python")
    return [eco for eco in found if eco not in locked], found


def unpinned_actions(workflow: dict) -> list[str]:
    """The `uses:` of a workflow that do not name a commit. A local action and a docker digest are pinned by nature."""
    out = []
    for ref in workflow_file.uses(workflow):
        if ref.startswith(("./", "../")) or (ref.startswith("docker://") and "@sha256:" in ref):
            continue
        if not re.search(r"@[0-9a-f]{40}$", ref):
            out.append(ref)
    return out


def workflow_faults(workflow: dict) -> list[str]:
    """What a workflow leaves open: a job no `permissions` bounds, the workflow's own or the job's (its token gets the
    repository's default, often write), or the pull_request_target trigger (the workflow runs with secrets on a
    fork's pull request)."""
    faults, jobs = [], list(workflow_file.jobs(workflow).values())
    bounded = [x.get("permissions", "") != "" for x in (workflow, *jobs)]     # `{}` bounds it: no right at all
    if not bounded[0] and not (jobs and all(bounded[1:])):
        faults.append("un job sans bloc permissions" if any(bounded) else "sans bloc permissions")
    if "write-all" in [x.get("permissions") for x in (workflow, *jobs)]:
        faults.append("permissions write-all")
    if "pull_request_target" in workflow_file.triggers(workflow):
        faults.append("pull_request_target")
    return faults


def workflow_row(path: str, text: str | None) -> dict:
    """One workflow as the cells read it. A file not fetched, or not understood, is neither clean nor at fault."""
    try:
        if text is None:
            raise workflow_file.Unreadable("not fetched")
        workflow = workflow_file.read(text)
    except workflow_file.Unreadable:
        return {"file": path, "unpinned": [], "faults": [], "unread": True}
    return {"file": path, "unpinned": unpinned_actions(workflow), "faults": workflow_faults(workflow)}


def cells_of(f: dict) -> dict:
    """check -> {state, why} from the facts read for a repository (see `facts` in github_repo)."""
    c: dict = {}

    def put(key: str, state: str, why: str) -> None:
        c[key] = {"state": state, "why": why}

    # secrets
    scan = f["secret_scanning"] == "enabled" or f["ci_secret_scan"] == "runs"
    if f["secret_alerts"] or f["sensitive"]:
        bits = ([f"{f['secret_alerts']} alerte(s) de secret ouverte(s) sur l’hébergeur"] if f["secret_alerts"] else []) + \
               ([f"{len(f['sensitive'])} fichier(s) suivi(s) dont le nom demande un coup d'œil"]
                if f["sensitive"] else [])
        put("secrets", "alert" if f["secret_alerts"] else "look", " ; ".join(bits))
    elif f["secret_scanning"] == "enabled" and f["secret_alerts"] is None:
        put("secrets", "unknown", "l’hébergeur scanne, mais le nombre d'alertes ouvertes n'a pas été lu")
    elif scan:
        how = ([("l’hébergeur scanne" + (" et bloque à la poussée" if f["push_protection"] == "enabled" else ""))]
               if f["secret_scanning"] == "enabled" else []) + \
              (["un scan tourne en CI"] if f["ci_secret_scan"] == "runs" else [])
        put("secrets", "ok", " ; ".join(how))
    elif f["ci_secret_scan"] == "unknown":
        put("secrets", "unknown", "un workflow n'a pas pu être lu : il scanne peut-être les secrets")
    elif f["secret_scanning"] is None and f["ci_secret_scan"] is None:
        put("secrets", "unknown", "réglage de l’hébergeur non lu, CI non relevée")
    else:
        ci = {"phantom": "le scan déclaré en CI ne s'exécute pas", "declared": "le scan déclaré en CI n'a jamais tourné"}
        put("secrets", "gap", "aucun scan de secrets actif" + (" : " + ci[f["ci_secret_scan"]]
                                                               if f["ci_secret_scan"] in ci else ""))
    # known vulnerabilities
    if f["vulns"] is None:
        put("vulns", "unknown", "l’hébergeur n'a pas répondu sur les alertes de dépendances")
    elif f["vulns"] == "disabled":
        put("vulns", "gap" if f["ecosystems"] else "na",
            "alertes de dépendances désactivées sur l’hébergeur" if f["ecosystems"] else "aucune dépendance déclarée")
    elif sum(f["vulns"].values()):
        order = ["critical", "high", "medium", "low"]
        put("vulns", "alert", "alertes ouvertes : " + ", ".join(f"{f['vulns'][s]} {s}" for s in order if f["vulns"].get(s)))
    else:
        put("vulns", "ok", "alertes actives, aucune ouverte")
    # locked dependencies
    if not f["ecosystems"]:
        put("locks", "na", "aucun manifeste de dépendances")
    elif f["unlocked"]:
        put("locks", "gap", "sans fichier de verrou : " + ", ".join(f["unlocked"]))
    else:
        put("locks", "ok", "verrou présent : " + ", ".join(f["ecosystems"]))
    # actions and workflow permissions
    if not f["workflows"]:
        put("actions", "na", "aucun workflow")
        put("perms", "na", "aucun workflow")
    else:
        n = sum(len(w["unpinned"]) for w in f["workflows"])
        unread = sum(1 for w in f["workflows"] if w.get("unread"))
        not_read = f"{unread} workflow(s) non lu(s) : rien n'est affirmé"
        put("actions", "gap" if n else "unknown" if unread else "ok",
            f"{n} action(s) désignée(s) par une étiquette et non par un commit" if n
            else not_read if unread else "toutes les actions nomment un commit")
        bad = [w for w in f["workflows"] if w["faults"]]
        put("perms", "gap" if bad else "unknown" if unread else "ok",
            f"{len(bad)} workflow(s) : " + ", ".join(sorted({x for w in bad for x in w['faults']})) if bad
            else not_read if unread else "chaque workflow borne son jeton")
    # the list of files not read, or cut short by the code host: what it shows open stays, what it shows clean proves nothing
    partial = ("la liste des fichiers du dépôt n'a pas été lue" if f.get("tree_unread")
               else "l’hébergeur a tronqué la liste des fichiers du dépôt" if f.get("tree_truncated") else "")
    if partial:
        for key in ("secrets", "locks", "actions", "perms"):
            if c[key]["state"] in ("ok", "na"):
                put(key, "unknown", partial)
        if c["vulns"]["state"] == "na":  # "no dependency declared" came from that same list; its ok comes from the code host
            put("vulns", "unknown", partial)
    # branch protection
    if f["protected"] is None:
        put("branch", "unknown", "l’hébergeur ne le dit pas (réglage réservé à une autre offre, ou droit manquant)")
    else:
        put("branch", "ok" if f["protected"] else "gap", f"{f['default']} est protégée"
            + (", sauf contre ses administrateurs" if f.get("admins_exempt") else "") if f["protected"]
            else f"{f['default']} a des règles, qui laissent passer " + " et ".join(f["rules_open_to"])
            if f.get("rules_open_to") else f"{f['default']} accepte une poussée directe ou forcée")
    # security policy: what tells a stranger where to report; a private repository has no stranger
    if f["policy"]:
        put("policy", "ok", f["policy"])
    else:
        put("policy", "na" if f["private"] else "gap", "dépôt privé, sans objet" if f["private"]
            else "dépôt public sans SECURITY.md")
    return c


def accept(cells: dict, repo: str, rules: list[dict]) -> None:
    """A gap the owner accepted stays visible, as accepted. An alert is never accepted this way."""
    for r in rules:
        cell = cells.get(r.get("check", ""))
        if cell and cell["state"] == "gap" and fnmatch.fnmatch(repo, r["match"]):
            cell["state"], cell["why"] = "accepted", f"accepté : {r.get('reason', 'sans raison donnée')} ({cell['why']})"


def verdict_of(cells: dict) -> tuple[str, int, int]:
    alerts = sum(c["state"] == "alert" for c in cells.values())
    gaps = sum(c["state"] in ("gap", "look") for c in cells.values())
    unknown = any(c["state"] == "unknown" for c in cells.values())  # sound is for a repository read in full
    return ("alert" if alerts else "gaps" if gaps else "unknown" if unknown else "sound"), alerts, gaps


def against_matrix(repos: list[dict], controls: dict, declared: dict, views: dict) -> list[dict]:
    """One row per control of the standard this view has evidence for: what the matrix declares (a reading of one
    place, often the kit's template) beside what is measured on every repository.
    `declared` is {control id: {state, text, priority, level}} from the matrix file, empty when it was not read.
    `views` is {control id: {repo: present|absent|unknown}} from the other views' outputs."""
    per_control: dict = {}
    for check, ids in controls.items():
        for cid in ids:
            for r in repos:
                word = MATRIX_WORD.get(r["cells"][check]["state"])
                if word:
                    per_control.setdefault(cid, {})[r["repo"]] = word
    for cid, by_repo in views.items():
        per_control.setdefault(cid, {}).update(by_repo)
    rows = []
    for cid, by_repo in sorted(per_control.items()):
        count = {w: sum(v == w for v in by_repo.values()) for w in ("present", "partial", "absent", "unknown")}
        d = declared.get(cid, {})
        if not d:
            reading = "undeclared"       # the matrix file was not read, or holds no such control
        elif not (count["present"] or count["partial"] or count["absent"]):
            reading = "unread"           # nothing was measured: the declaration is neither confirmed nor denied
        elif d["state"] in ("present", "partial") and count["absent"]:
            reading = "optimistic"       # declared from one place; absent elsewhere
        elif d["state"] in ("unknown", "absent") and count["present"] and not count["absent"]:
            reading = "pessimistic"      # the matrix did not look, the measure finds it in place
        elif d["state"] == "unknown":
            reading = "now_measured"
        else:
            reading = "agrees"
        rows.append({"control": cid, "text": d.get("text", ""), "priority": d.get("priority"),
                     "level": d.get("level"), "declared": d.get("state", ""), "measured": count, "reading": reading,
                     "absent_in": sorted(r for r, w in by_repo.items() if w == "absent")[:60]})
    order = {"optimistic": 0, "now_measured": 1, "pessimistic": 2, "unread": 3, "undeclared": 4, "agrees": 5}
    return sorted(rows, key=lambda x: (order[x["reading"]], x["priority"] or 9, x["control"]))


def wanted(name: str, fork: bool, pushed: str, cfg: dict) -> bool:
    return not ((fork and not cfg["include_forks"]) or age_days(pushed) > cfg["active_days"]
                or any(fnmatch.fnmatch(name, g) for g in cfg["ignore"]))


# ---------------------------------------------------------------- github

def gh(path: str, host: str, *extra: str) -> tuple[int, str]:
    return run(["gh", "api", *(["--hostname", host] if host else []), path, *extra])


def rules_missing(rules: list) -> list[str]:
    """What a branch's rules leave open. A rule that exists protects nothing by existing: a direct push is closed by
    `pull_request` or `update`, a forced one by `non_fast_forward`."""
    types = {r.get("type") for r in rules if isinstance(r, dict)}
    return ([] if types & {"pull_request", "update"} else ["une poussée directe"]) + \
           ([] if "non_fast_forward" in types else ["une poussée forcée"])


def enabled(protection: dict, key: str) -> bool:
    """A switch of the classic protection, which the code host writes {"enabled": true}."""
    return bool((protection.get(key) or {}).get("enabled"))


def classic_protection(code: int, out: str) -> dict | None:
    """The classic setting as the code host gives it, {} when it says there is none, None when it would not say."""
    try:
        read = json.loads(out)
    except ValueError:
        return None
    if not isinstance(read, dict):
        return None
    return read if not code else {} if read.get("message") == "Branch not protected" else None


def classic_missing(protection: dict) -> list[str]:
    """What the classic setting leaves open. Without it, or with required checks alone, a direct push passes; it
    refuses a forced push unless told otherwise. A locked branch takes no push at all."""
    if enabled(protection, "lock_branch"):
        return []
    return ([] if protection.get("required_pull_request_reviews") else ["une poussée directe"]) + \
           ([] if protection and not enabled(protection, "allow_force_pushes") else ["une poussée forcée"])


def branch_reading(classic: dict | None, rules: list | None) -> tuple[bool | None, list[str]]:
    """(protected, what passes) from the two settings: a push passes only when both let it. One that was not read
    (None) may close what the other leaves open, so the answer is then unknown."""
    read = ([classic_missing(classic)] if classic is not None else []) + \
           ([rules_missing(rules)] if isinstance(rules, list) else [])
    passes = [x for x in (read[0] if read else []) if all(x in r for r in read)]
    if read and not passes:
        return True, []
    if len(read) < 2:
        return None, []
    return False, passes if classic or rules else []


def gh_json(path: str, host: str):
    code, out = gh(path, host)
    return None if code or not out.strip() else json.loads(out)


def github_repo(n: dict, sec: dict, ci_scan: dict, host: str) -> dict:
    name, branch = n["nameWithOwner"], (n.get("defaultBranchRef") or {}).get("name") or "main"
    info = gh_json(f"repos/{name}", host) or {}
    analysis = info.get("security_and_analysis") or {}

    tree = gh_json(f"repos/{name}/git/trees/{branch}?recursive=1", host)
    tree_unread, tree = tree is None, tree or {}
    paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]

    workflows = []
    for p in paths:
        if re.match(r"\.(github|forgejo|gitea)/workflows/[^/]+\.ya?ml$", p):
            code, text = gh(f"repos/{name}/contents/{p}?ref={branch}", host, "-H", "Accept: application/vnd.github.raw")
            workflows.append(workflow_row(p, None if code else text))

    # the code host is asked for a COUNT only (--jq length): an alert's secret never reaches this process
    code, out = gh(f"repos/{name}/secret-scanning/alerts?state=open&per_page=100", host, "--jq", "length")
    secret_alerts = int(out.strip()) if not code and out.strip().isdigit() else None  # None: not read
    code, out = gh(f"repos/{name}/dependabot/alerts?state=open&per_page=100", host, "--jq",
                   "[.[].security_advisory.severity]")
    vulns = "disabled" if "disabled" in out else None      # refused: switched off, or the code host would not say
    if not code and out.strip().startswith("["):
        vulns = {}
        for s in json.loads(out):
            vulns[s] = vulns.get(s, 0) + 1

    code, out = gh(f"repos/{name}/branches/{branch}", host, "--jq", ".protected")
    protected = {"true": True, "false": False}.get(out.strip()) if not code else None
    open_to: list[str] = []
    exempt = False
    if protected is not None:   # « protected » says that a setting exists, not what it forbids
        classic = classic_protection(*gh(f"repos/{name}/branches/{branch}/protection", host)) if protected else {}
        protected, open_to = branch_reading(classic, gh_json(f"repos/{name}/rules/branches/{branch}", host))
        exempt = bool(protected and classic and not enabled(classic, "enforce_admins"))

    lower = {p.lower(): p for p in paths}
    policy = next((lower[c] for c in ("security.md", ".github/security.md", "docs/security.md") if c in lower), "")
    missing, ecosystems = unlocked(paths)
    facts = {"private": n["isPrivate"], "default": branch,
             "secret_scanning": (analysis.get("secret_scanning") or {}).get("status"),
             "push_protection": (analysis.get("secret_scanning_push_protection") or {}).get("status"),
             "ci_secret_scan": ci_scan.get(name.lower()), "secret_alerts": secret_alerts, "tree_unread": tree_unread,
             "rules_open_to": open_to, "admins_exempt": exempt,
             "tree_truncated": bool(tree.get("truncated")),
             "sensitive": sensitive_files(paths, sec["sensitive_names"], sec["sensitive_allow"]),
             "vulns": vulns, "ecosystems": ecosystems, "unlocked": missing, "workflows": workflows,
             "protected": protected, "policy": policy}
    cells = cells_of(facts)
    accept(cells, name, sec["accept"])
    verdict, alerts, gaps = verdict_of(cells)
    return {"source": "", "repo": name, "url": n["url"], "private": n["isPrivate"], "default": branch,
            "pushed": age_days(n["pushedAt"]), "verdict": verdict, "alerts": alerts, "gaps": gaps, "cells": cells,
            "sensitive": facts["sensitive"][:40], "sensitive_count": len(facts["sensitive"]),
            "unpinned": [{"file": w["file"], "uses": sorted(set(w["unpinned"]))} for w in workflows if w["unpinned"]],
            "tree_truncated": bool(tree.get("truncated"))}


def github(src: dict, sec: dict, ci_scan: dict) -> tuple[list[dict], str]:
    repos = []
    for owner in src["owners"]:
        code, out = run(["gh", "repo", "list", owner, "--limit", "1000", "--no-archived", "--json",
                         "nameWithOwner,isFork,isPrivate,pushedAt,defaultBranchRef,url"])
        if code or not out.strip():
            return [], "gh n'a pas répondu (gh auth status ?)"
        repos += json.loads(out)
    keep = [r for r in repos if wanted(r["nameWithOwner"], r.get("isFork", False), r["pushedAt"], sec)]
    with ThreadPoolExecutor(sec["workers"]) as pool:
        return list(pool.map(lambda r: github_repo(r, sec, ci_scan, src.get("host", "")), keep)), ""


# ---------------------------------------------------------------- page

def ci_secret_scans(out_dir: Path) -> dict:
    """{repo (lower case): runs | phantom | declared | none} from the coverage map's last run."""
    try:
        repos = json.loads((out_dir / "coverage.json").read_text(encoding="utf-8"))["repos"]
    except (OSError, ValueError, KeyError):
        return {}
    # the `secrets` kind only: a security job (an audit of dependencies, a code scan) need not look for secrets.
    # A coverage map written before that kind existed says nothing here.
    return {r["repo"].lower(): r["kinds"]["secrets"] for r in repos if "secrets" in r["kinds"]}


def declared_controls(src: dict | None) -> tuple[dict, str]:
    """({control id: {state, text, priority, level}}, error) from the matrix file, read from git."""
    if not src:
        return {}, "aucune matrice déclarée (clé security.matrix)"
    p = subprocess.run(["git", "-C", src["checkout"], "show", f"{src.get('ref', 'origin/HEAD')}:{src['file']}"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        m = json.loads(p.stdout)
        return {c["id"]: {"state": c["state"], "text": c.get("control_fr", ""), "priority": c.get("priority"),
                          "level": c.get("level")} for c in m["controls"]}, ""
    except (ValueError, KeyError, TypeError):
        return {}, f"matrice non lue ({src['checkout']} {src.get('ref', 'origin/HEAD')}:{src['file']})"


def evidence_from_views(out_dir: Path, wanted_views: dict) -> dict:
    """{control: {repo: present|absent|unknown}} from the coverage map and the release train, when they ran."""
    out: dict = {}
    for cid, view in wanted_views.items():
        try:
            if view == "coverage":      # a test job really ran before the merge, private repository included
                word = {"runs": "present", "phantom": "absent", "declared": "absent", "none": "absent"}
                rows = json.loads((out_dir / "coverage.json").read_text(encoding="utf-8"))["repos"]
                out[cid] = {r["repo"]: word.get(r["kinds"].get("test"), "unknown") for r in rows}
            elif view == "release":     # the last version tag carries a signature
                # `signed` is a signature nobody checked against a key: it proves nothing, so it stays unknown
                word = {"verified": "present", "unsigned": "absent", "light": "absent"}
                rows = json.loads((out_dir / "release_train.json").read_text(encoding="utf-8"))["wagons"]
                out[cid] = {w["repo"]: word.get(w["signature"], "unknown") for w in rows if w["tag"]}
        except (OSError, ValueError, KeyError):
            continue
    return out


def settings(cfg: dict) -> dict:
    user = cfg.get("security", {})
    return {**DEFAULTS, **user, "controls": {**DEFAULTS["controls"], **user.get("controls", {})}}


def page(doc: dict) -> str:
    tpl = (Path(__file__).parent / "security_page.html").read_text(encoding="utf-8")
    data = json.dumps(doc, ensure_ascii=False).replace("<", "\\u003c")
    return tpl.replace("__TITLE__", html.escape(doc["title"])).replace("__DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    sec, out = settings(cfg), Path(args.out)
    ci_scan = ci_secret_scans(out)

    repos, sources = [], []
    for src in cfg["sources"]:
        if src["type"] != "github":
            sources.append({"name": src["name"], "type": src["type"], "count": 0,
                            "error": "non relevé : ces réglages ne se lisent que sur GitHub"})
            continue
        got, err = github(src, sec, ci_scan)
        for r in got:
            r["source"] = src["name"]
        repos += got
        sources.append({"name": src["name"], "type": "github", "count": len(got), "error": err})

    order = {k: i for i, (k, _) in enumerate(VERDICTS)}
    repos.sort(key=lambda r: (order[r["verdict"]], r["private"], -r["alerts"], -r["gaps"], r["repo"].lower()))
    for r in repos:
        for key, cell in r["cells"].items():
            cell["controls"] = sec["controls"].get(key, [])
    declared, matrix_error = declared_controls(sec["matrix"])
    doc = {"at": NOW.isoformat(timespec="minutes"), "title": sec.get("title", "Sécurité par dépôt"),
           "settings": {"active_days": sec["active_days"], "coverage_read": bool(ci_scan)},
           "checks": CHECKS, "verdicts": VERDICTS, "sources": sources, "repos": repos,
           "matrix_error": matrix_error, "matrix_controls": len(declared),
           "matrix": against_matrix(repos, sec["controls"], declared,
                                    evidence_from_views(out, sec["controls_from_views"]))}
    out.mkdir(parents=True, exist_ok=True)
    (out / "security.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "security.html").write_text(page(doc), encoding="utf-8")
    for key, label in VERDICTS:
        n = sum(r["verdict"] == key for r in repos)
        if n:
            print(f"{n:4}  {label}")
    for key, label in CHECKS:
        a = sum(r["cells"][key]["state"] == "alert" for r in repos)
        g = sum(r["cells"][key]["state"] in ("gap", "look") for r in repos)
        print(f"  {label:28} {a:3} ouvert(s) {g:3} manque(s)")
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
