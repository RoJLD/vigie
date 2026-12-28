"""Publications: for each repository, its versions and whether each one is really out.

Usage:  python publications.py [--config config.json] [--out out]

Per repository of each code host: what it is (visibility, archived, a fork and of what, default branch), its last
version tags (the commit each points at, its date, its signature, the tag before it), the release the code host
publishes for a tag (draft, pre-release, date, files), the checks on the tag's commit, the packages the repository
publishes and the deployments the code host knows. No model, no write anywhere but --out (publications.json).
Reads only: nothing is created, changed or deleted on a code host.

One shape for every code host (schema `vigie.publications/v1`, docs/collect/PUBLICATIONS.md). A value that was not
read is absent, and `<field>_unread` beside it says why: an empty list means the code host answered « none », never
« not read ».

Sources are the tower's own (`sources` of config.json). github is read through the gh CLI. forgejo and gitlab are
named in the reading with why they are not read yet. Everything else is under the optional `publications` key;
DEFAULTS below is what an absent key means.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from release_train import NOW, age_days, signature_of

SCHEMA = "vigie.publications/v1"

DEFAULTS = {
    "tag_pattern": r"^v?\d+\.\d+",      # what counts as a version tag
    "tags": 5,                          # the last version tags read per repository
    "checks": 3,                        # of those, how many have the checks of their commit read
    "active_days": 30,                  # deployments are asked only of a repository pushed within this
    "deployments": 10,                  # the last deployments read per repository
    "package_types": ["container", "npm", "maven", "rubygems", "nuget", "docker"],
    "ignore": [],                       # globs on owner/name
    "workers": 8,
}

NOT_YET = "pas encore lu par ce collecteur : seul GitHub l'est"


# ---------------------------------------------------------------- rules (no network: test_publications.py)

def visibility_of(value: str | None, private: bool | None = None) -> str | None:
    """public, private or internal, in one spelling for every code host; None when the code host did not say."""
    v = (value or "").lower()
    if v in ("public", "private", "internal"):
        return v
    return None if private is None else ("private" if private else "public")


def version_tags(tags: list[dict], pattern: str, most: int) -> list[dict]:
    """The last `most` version tags, newest first, each with the one before it. `tags` come newest first, each
    {name, date, commit, annotated, ...}; the tag before the oldest one kept is read from the rest of the list."""
    named = [t for t in tags if re.search(pattern, t["name"])]
    out = []
    for i, t in enumerate(named[:most]):
        before = named[i + 1] if i + 1 < len(named) else None
        out.append({**t, "previous": {"tag": before["name"], "commit": before["commit"]} if before else None})
    return out


def release_of(tag: str, releases: list[dict] | None) -> tuple[dict | None, str]:
    """(the release of this tag or None, why it was not read). `releases` is the code host's list, None when it
    did not answer."""
    if releases is None:
        return None, "l'hébergeur n'a pas donné ses releases"
    r = next((x for x in releases if x.get("tag_name") == tag), None)
    if r is None:
        return None, ""
    return {"draft": bool(r.get("draft")), "prerelease": bool(r.get("prerelease")),
            "published_at": r.get("published_at") or None, "url": r.get("html_url") or "",
            "assets": [{"name": a.get("name", ""), "size": a.get("size"),
                        **({"digest": a["digest"]} if a.get("digest") else {})} for a in r.get("assets") or []]}, ""


def checks_of(runs: dict | None, statuses: dict | None) -> tuple[list[dict] | None, str]:
    """The checks of one commit: check runs and commit statuses in one list, the last of each name. A check still
    running has no conclusion yet (None)."""
    if runs is None or statuses is None:
        return None, "l'hébergeur n'a pas donné les vérifications de ce commit"
    last: dict[str, dict] = {}
    for c in runs.get("check_runs") or []:
        row = {"name": c.get("name", ""), "kind": "check", "conclusion": c.get("conclusion"),
               "completed_at": c.get("completed_at")}
        if row["name"] not in last or (row["completed_at"] or "9") >= (last[row["name"]]["completed_at"] or "9"):
            last[row["name"]] = row
    for s in statuses.get("statuses") or []:      # the combined status gives the last of each context already
        state = s.get("state")
        last.setdefault(s.get("context", ""), {
            "name": s.get("context", ""), "kind": "status", "conclusion": None if state == "pending" else state,
            "completed_at": None if state == "pending" else s.get("updated_at")})
    return sorted(last.values(), key=lambda r: r["name"].lower()), ""


def pull_of(pulls: list[dict] | None, commit: str) -> tuple[dict | None, str]:
    """The pull request whose merge IS the tagged commit, or None when the code host knows none: the trace that a
    version's pull request was merged before its tag. A pull request that merely holds the commit does not count."""
    if pulls is None:
        return None, "l'hébergeur n'a pas donné les PR de ce commit"
    p = next((x for x in pulls if x.get("merged_at") and x.get("merge_commit_sha") == commit), None)
    return ({"number": p.get("number"), "merged_at": p["merged_at"], "base": (p.get("base") or {}).get("ref", "")}
            if p else None), ""


def deployments_of(rows: list[dict] | None, state_of) -> tuple[list[dict] | None, str]:
    """`state_of(deployment)` -> its last state, or None when the code host did not say."""
    if rows is None:
        return None, "l'hébergeur n'a pas donné ses déploiements"
    out = []
    for d in rows:
        row = {"environment": d.get("environment", ""), "ref": d.get("ref", ""), "commit": d.get("sha", ""),
               "at": d.get("created_at")}
        state = state_of(d)
        out.append({**row, "state": state} if state else {**row, "state_unread": "état non donné par l'hébergeur"})
    return out, ""


def packages_by_repo(packages: list[dict]) -> dict[str, list[dict]]:
    """{owner/name in lower case: its packages}. A package tied to no repository is under ''."""
    out: dict[str, list[dict]] = {}
    for p in packages:
        repo = ((p.get("repository") or {}).get("full_name") or "").lower()
        row = {"name": p.get("name", ""), "type": p.get("package_type", ""),
               "visibility": visibility_of(p.get("visibility")), "updated_at": p.get("updated_at")}
        if p.get("versions") is not None:
            row["versions"] = [{"version": v.get("name", ""), "published_at": v.get("created_at")}
                               for v in p["versions"]]
        else:
            row["versions_unread"] = "versions non lues"
        out.setdefault(repo, []).append(row)
    return out


def with_unread(row: dict, field: str, value, why: str) -> dict:
    """Sets `field`, or `<field>_unread` when the value was not read. Never both, never a made-up empty value."""
    if why:
        row[field + "_unread"] = why
    else:
        row[field] = value
    return row


# ---------------------------------------------------------------- github

GH_QUERY = """
query($owner: String!, $after: String) {
  repositoryOwner(login: $owner) { repositories(first: 50, after: $after, ownerAffiliations: OWNER) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner url visibility isArchived isFork parent { nameWithOwner } pushedAt
      defaultBranchRef { name }
      refs(refPrefix: "refs/tags/", first: 40, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) { nodes {
        name target { __typename oid ... on Tag { tagger { date } target { oid ... on Commit { committedDate } } }
                      ... on Commit { committedDate } } } } }
  } }
}"""


def gh(args: list[str], host: str = "") -> tuple[object | None, str]:
    """(the answer of `gh api`, '') or (None, what gh said). Read calls only: no method is ever given."""
    p = subprocess.run(["gh", "api", *(["--hostname", host] if host else []), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode or not p.stdout.strip():
        return None, (p.stderr or p.stdout or "gh n'a pas répondu").strip().splitlines()[-1][:200]
    try:
        return json.loads(p.stdout), ""
    except ValueError:
        return None, "réponse illisible"


def tags_of(node: dict) -> list[dict]:
    out = []
    for t in node["refs"]["nodes"]:
        tg = t["target"]
        annotated = tg["__typename"] == "Tag"
        inner = tg.get("target") or {}
        date = ((tg.get("tagger") or {}).get("date") or inner.get("committedDate")) if annotated \
            else tg.get("committedDate")
        commit = inner.get("oid") if annotated else tg["oid"]
        if date and commit:
            out.append({"name": t["name"], "date": date, "commit": commit, "annotated": annotated, "oid": tg["oid"]})
    return out


def github_repo(n: dict, pub: dict, host: str, packages: dict | None, packages_why: str) -> dict:
    name = n["nameWithOwner"]
    row = {"codehost": "github", "source": "", "repo": name, "url": n["url"],
           "visibility": visibility_of(n.get("visibility")), "archived": n["isArchived"], "fork": n["isFork"],
           "parent": (n.get("parent") or {}).get("nameWithOwner"),
           "default": (n.get("defaultBranchRef") or {}).get("name")}
    kept = version_tags(tags_of(n), pub["tag_pattern"], pub["tags"])
    releases = gh([f"repos/{name}/releases?per_page=100"], host)[0] if kept else []
    versions = []
    for i, t in enumerate(kept):
        v = {"tag": t["name"], "commit": t["commit"], "date": t["date"], "annotated": t["annotated"],
             "previous": t["previous"]}
        verification = (gh([f"repos/{name}/git/tags/{t['oid']}"], host)[0] or {}).get("verification") \
            if t["annotated"] else None
        v["signature"] = signature_of(verification, t["annotated"])
        with_unread(v, "release", *release_of(t["name"], releases))
        at = f"repos/{name}/commits/{t['commit']}"
        with_unread(v, "pull", *pull_of(gh([at + "/pulls?per_page=20"], host)[0], t["commit"]))
        if i < pub["checks"]:
            with_unread(v, "checks", *checks_of(gh([at + "/check-runs?per_page=100"], host)[0],
                                                gh([at + "/status?per_page=100"], host)[0]))
        else:
            v["checks_unread"] = f"seuls les {pub['checks']} derniers tags ont leurs vérifications lues"
        versions.append(v)
    row["versions"] = versions
    with_unread(row, "packages", (packages or {}).get(name.lower(), []), packages_why)
    if n["isArchived"] or age_days(n["pushedAt"]) > pub["active_days"]:
        row["deployments_unread"] = f"dépôt archivé ou sans poussée depuis {pub['active_days']} jours : non demandé"
    else:
        def state_of(d: dict):
            got = gh([f"repos/{name}/deployments/{d['id']}/statuses?per_page=1"], host)[0]
            return got[0].get("state") if got else None
        with_unread(row, "deployments",
                    *deployments_of(gh([f"repos/{name}/deployments?per_page={pub['deployments']}"], host)[0], state_of))
    return row


def github_packages(owner: str, pub: dict, host: str) -> tuple[dict | None, str]:
    """The packages of one owner by repository, or why they were not read. The gh sign-in needs `read:packages`."""
    found = []
    for kind in pub["package_types"]:
        got, err = gh([f"users/{owner}/packages?package_type={kind}&per_page=100"], host)
        if got is None:
            if "read:packages" in err:
                return None, "la connexion gh n'a pas le droit read:packages (gh auth refresh -s read:packages)"
            return None, f"paquets non donnés par l'hébergeur ({err})"
        for p in got:
            path = f"users/{owner}/packages/{kind}/{urllib.parse.quote(p['name'], safe='')}/versions?per_page=5"
            p["versions"] = gh([path], host)[0]
        found += got
    return packages_by_repo(found), ""


def github(src: dict, pub: dict) -> tuple[list[dict], str]:
    host, rows = src.get("host", ""), []
    for owner in src["owners"]:
        nodes, after = [], None
        while True:
            got, err = gh(["graphql", "-f", "query=" + GH_QUERY, "-f", "owner=" + owner]
                          + (["-f", "after=" + after] if after else []), host)
            if got is None:
                return [], "gh n'a pas répondu (gh auth status ?) : " + err
            page = got["data"]["repositoryOwner"]["repositories"]
            nodes += [n for n in page["nodes"] if n]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        keep = [n for n in nodes if not any(fnmatch.fnmatch(n["nameWithOwner"], g) for g in pub["ignore"])]
        packages, why = github_packages(owner, pub, host)
        with ThreadPoolExecutor(pub["workers"]) as pool:
            rows += list(pool.map(lambda n: github_repo(n, pub, host, packages, why), keep))
    return rows, ""


# ---------------------------------------------------------------- output

def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **(cfg.get("publications") or {})}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    pub, out = settings(cfg), Path(args.out)

    repos, sources = [], []
    for src in cfg["sources"]:
        if src["type"] == "git":
            continue                     # a checkout has no release, package or deployment of its own
        got, err = github(src, pub) if src["type"] == "github" else ([], NOT_YET)
        for r in got:
            r["source"] = src["name"]
        repos += got
        sources.append({"name": src["name"], "type": src["type"], "count": len(got), "error": err})
    repos.sort(key=lambda r: (r["codehost"], r["repo"].lower()))
    doc = {"schema": SCHEMA, "at": NOW.isoformat(timespec="minutes"),
           "settings": {k: pub[k] for k in ("tag_pattern", "tags", "checks", "active_days", "deployments")},
           "sources": sources, "repos": repos}
    out.mkdir(parents=True, exist_ok=True)
    (out / "publications.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    versions = [v for r in repos for v in r["versions"]]
    print(f"{len(repos):4}  dépôts, {sum(bool(r['versions']) for r in repos)} avec un tag de version")
    print(f"{len(versions):4}  versions lues, {sum(bool(v.get('release')) for v in versions)} avec une release")
    for field in ("packages", "deployments"):
        n = sum(field + "_unread" in r for r in repos)
        if n:
            print(f"{n:4}  dépôts dont « {field} » n'est pas lu")
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
