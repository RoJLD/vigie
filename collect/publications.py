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
import os
import re
import subprocess
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from release_train import NOW, age_days, signature_of

SCHEMA = "vigie.publications/v1"

DEFAULTS = {
    # what counts as a version tag: v1.2.0, 1.2.0, and a product's own, as kit-v1.2.0
    "tag_pattern": r"^(?:[a-z][a-z0-9_.]*-)?v?\d+\.\d+",
    "tags": 5,                          # the last version tags read per repository
    "checks": 3,                        # of those, how many have the checks of their commit read
    "active_days": 30,                  # deployments are asked only of a repository pushed within this
    "deployments": 10,                  # the last deployments read per repository
    "package_types": ["container", "npm", "maven", "rubygems", "nuget", "docker"],
    "ignore": [],                       # globs on owner/name
    "workers": 8,
}

NOT_YET = "pas encore lu par ce collecteur : seul GitHub l'est"
OFF = "source éteinte : aucun jeton dans la variable que la configuration nomme"


# ---------------------------------------------------------------- rules (no network: test_publications.py)

def visibility_of(value: str | None, private: bool | None = None) -> str | None:
    """public, private or internal, in one spelling for every code host; None when the code host did not say."""
    v = (value or "").lower()
    if v in ("public", "private", "internal"):
        return v
    return None if private is None else ("private" if private else "public")


def because(what: str, err: str = "") -> str:
    return what + (f" ({err})" if err else "")


def family(tag: str) -> str:
    """What a tag name says before its number: '' for v1.2.0 and 1.2.0, 'kit-' for kit-v1.2.0."""
    m = re.match(r"^(.*?)v?\d", tag)
    return m.group(1) if m else tag


def enough_tags(tags: list[dict], pattern: str, most: int) -> bool:
    """Whether the tags read so far hold the last `most` version tags and the one before the oldest of them."""
    return sum(1 for t in tags if re.search(pattern, t["name"])) > most


def version_tags(tags: list[dict], pattern: str, most: int, whole: bool = True) -> list[dict]:
    """The last `most` version tags, newest first, each with the one before it. `tags` come newest first, each
    {name, date, commit, annotated, ...}; the tag before the oldest one kept is read from the rest of the list.
    `whole` is False when older tags exist that were not read: a tag with none before it in the list then says
    `previous_unread`, never « the first version »."""
    named = [t for t in tags if re.search(pattern, t["name"])]
    out = []
    for i, t in enumerate(named[:most]):
        # the one before it in its own family: « kit-v1.2.0 » follows a « kit-v… », not another product's tag
        before = next((b for b in named[i + 1:] if family(b["name"]) == family(t["name"])), None)
        if before or whole:
            out.append({**t, "previous": {"tag": before["name"], "commit": before["commit"]} if before else None})
        else:
            out.append({**t, "previous_unread": "des tags plus anciens n'ont pas été lus"})
    return out


def release_of(tag: str, releases: list[dict] | None, whole: bool = True, err: str = "") -> tuple[dict | None, str]:
    """(the release of this tag or None, why it was not read). `releases` is the code host's list, None when it
    did not answer; `whole` is False when the list was cut before its end."""
    if releases is None:
        return None, because("l'hébergeur n'a pas donné ses releases", err)
    r = next((x for x in releases if x.get("tag_name") == tag), None)
    if r is None:
        return None, "" if whole else "release non trouvée dans la partie lue de la liste des releases"
    return {"draft": bool(r.get("draft")), "prerelease": bool(r.get("prerelease")),
            "published_at": r.get("published_at") or None, "url": r.get("html_url") or "",
            "assets": [{"name": a.get("name", ""), "size": a.get("size"),
                        **({"digest": a["digest"]} if a.get("digest") else {})} for a in r.get("assets") or []]}, ""


def checks_of(runs: dict | None, statuses: dict | None, err: str = "") -> tuple[list[dict] | None, str]:
    """The checks of one commit: check runs and commit statuses in one list. Of two check runs of one name and one
    app, the last; a status and a check of one name are two rows, as are two apps' checks. A check still running
    has no conclusion yet (None). A list the code host cut is not given as if it were whole."""
    if runs is None or statuses is None:
        return None, because("l'hébergeur n'a pas donné les vérifications de ce commit", err)
    if (runs.get("total_count") or 0) > len(runs.get("check_runs") or []) \
            or (statuses.get("total_count") or 0) > len(statuses.get("statuses") or []):
        return None, "plus de vérifications que l'hébergeur n'en donne en une page : liste non lue en entier"
    last: dict[tuple, dict] = {}
    for c in runs.get("check_runs") or []:
        app = (c.get("app") or {}).get("slug") or ""
        row = {"name": c.get("name", ""), "kind": "check", **({"app": app} if app else {}),
               "conclusion": c.get("conclusion"), "completed_at": c.get("completed_at")}
        key = ("check", app, row["name"])
        if key not in last or (row["completed_at"] or "9") >= (last[key]["completed_at"] or "9"):
            last[key] = row
    for s in statuses.get("statuses") or []:      # the combined status gives the last of each context already
        state = s.get("state")
        last[("status", "", s.get("context", ""))] = {
            "name": s.get("context", ""), "kind": "status", "conclusion": None if state == "pending" else state,
            "completed_at": None if state == "pending" else s.get("updated_at")}
    return sorted(last.values(), key=lambda r: (r["name"].lower(), r["kind"], r.get("app", ""))), ""


def pull_of(pulls: list[dict] | None, commit: str, err: str = "") -> tuple[dict | None, str]:
    """The pull request whose merge IS the tagged commit, or None when the code host knows none: the trace that a
    version's pull request was merged before its tag. A pull request that merely holds the commit does not count,
    so a tag on a commit pushed after the merge has none."""
    if pulls is None:
        return None, because("l'hébergeur n'a pas donné les PR de ce commit", err)
    p = next((x for x in pulls if x.get("merged_at") and x.get("merge_commit_sha") == commit), None)
    return ({"number": p.get("number"), "merged_at": p["merged_at"], "base": (p.get("base") or {}).get("ref", "")}
            if p else None), ""


def deployments_of(rows: list[dict] | None, state_of, err: str = "") -> tuple[list[dict] | None, str]:
    """`state_of(deployment)` -> (its last state, or None when no state was ever posted; why it was not read)."""
    if rows is None:
        return None, because("l'hébergeur n'a pas donné ses déploiements", err)
    out = []
    for d in rows:
        row = {"environment": d.get("environment", ""), "ref": d.get("ref", ""), "commit": d.get("sha", ""),
               "at": d.get("created_at")}
        out.append(with_unread(row, "state", *state_of(d)))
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

TAGS = """refs(refPrefix: "refs/tags/", first: 100, after: $tags, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) {
        pageInfo { hasNextPage endCursor }
        nodes { name target { __typename oid ... on Commit { committedDate }
          ... on Tag { tagger { date } target { __typename oid ... on Commit { committedDate } } } } } }"""

GH_QUERY = """
query($owner: String!, $after: String, $tags: String) {
  repositoryOwner(login: $owner) { repositories(first: 50, after: $after, ownerAffiliations: OWNER) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner url visibility isArchived isFork parent { nameWithOwner } pushedAt
      defaultBranchRef { name }
      %s }
  } }
}""" % TAGS

GH_MORE_TAGS = """
query($owner: String!, $name: String!, $tags: String) {
  repository(owner: $owner, name: $name) { %s }
}""" % TAGS

TAG_PAGES = 10          # 100 tags each: beyond, the older tags of a repository are said unread
RELEASE_PAGES = 5       # 100 releases each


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


def tags_of(nodes: list[dict]) -> list[dict]:
    """The tags that point at a commit, straight or through one tag object. A tag on a tag, a tree or a file names
    no version of the code and is left out."""
    out = []
    for t in nodes:
        tg = t["target"]
        annotated = tg["__typename"] == "Tag"
        inner = (tg.get("target") or {}) if annotated else tg
        if inner.get("__typename") != "Commit":
            continue
        date = (tg.get("tagger") or {}).get("date") if annotated else None
        if date or inner.get("committedDate"):
            out.append({"name": t["name"], "date": date or inner["committedDate"], "commit": inner["oid"],
                        "annotated": annotated, "oid": tg["oid"]})
    return out


def all_tags(n: dict, pub: dict, host: str) -> tuple[list[dict], bool]:
    """(the tags read, newest first; whether nothing older was left unread). Older pages are asked only while the
    version tags wanted are not all there."""
    refs, tags = n["refs"], tags_of(n["refs"]["nodes"])
    owner, _, name = n["nameWithOwner"].partition("/")
    for _ in range(TAG_PAGES - 1):
        if not refs["pageInfo"]["hasNextPage"] or enough_tags(tags, pub["tag_pattern"], pub["tags"]):
            break
        got, _err = gh(["graphql", "-f", "query=" + GH_MORE_TAGS, "-f", "owner=" + owner, "-f", "name=" + name,
                        "-f", "tags=" + refs["pageInfo"]["endCursor"]], host)
        refs = (((got or {}).get("data") or {}).get("repository") or {}).get("refs")
        if not refs:
            return tags, False
        tags += tags_of(refs["nodes"])
    return tags, not refs["pageInfo"]["hasNextPage"]


def releases_for(name: str, wanted: set[str], host: str) -> tuple[list[dict] | None, bool, str]:
    """(the releases read, whether the list was read to its end, what gh said). Pages are asked until every
    wanted tag has its release or the list ends."""
    found: list[dict] = []
    for page in range(1, RELEASE_PAGES + 1):
        got, err = gh([f"repos/{name}/releases?per_page=100&page={page}"], host)
        if got is None:
            return (found, False, err) if found else (None, False, err)
        found += got
        if len(got) < 100:
            return found, True, ""
        if wanted <= {r.get("tag_name") for r in found}:
            break
    return found, False, ""


def github_version(name: str, t: dict, with_checks: bool, releases, whole: bool, err: str, pub: dict, host: str) -> dict:
    v = {k: t[k] for k in ("commit", "date", "annotated", "previous", "previous_unread") if k in t}
    v = {"tag": t["name"], **v}
    if t["annotated"]:
        got, why = gh([f"repos/{name}/git/tags/{t['oid']}"], host)
        with_unread(v, "signature", signature_of((got or {}).get("verification"), True),
                    because("l'hébergeur n'a pas donné l'objet du tag", why) if got is None else "")
    else:
        v["signature"] = signature_of(None, False)
    with_unread(v, "release", *release_of(t["name"], releases, whole, err))
    at = f"repos/{name}/commits/{t['commit']}"
    pulls, why = gh([at + "/pulls?per_page=100"], host)
    with_unread(v, "pull", *pull_of(pulls, t["commit"], why))
    if with_checks:
        runs, why1 = gh([at + "/check-runs?per_page=100"], host)
        statuses, why2 = gh([at + "/status?per_page=100"], host)
        with_unread(v, "checks", *checks_of(runs, statuses, why1 or why2))
    else:
        v["checks_unread"] = f"seuls les {pub['checks']} derniers tags ont leurs vérifications lues"
    return v


def github_repo(n: dict, pub: dict, host: str, packages: dict | None, packages_why: str) -> dict:
    name = n["nameWithOwner"]
    row = {"codehost": "github", "source": "", "repo": name, "url": n["url"],
           "visibility": visibility_of(n.get("visibility")), "archived": n["isArchived"], "fork": n["isFork"],
           "parent": (n.get("parent") or {}).get("nameWithOwner"),
           "default": (n.get("defaultBranchRef") or {}).get("name")}
    tags, whole_tags = all_tags(n, pub, host)
    kept = version_tags(tags, pub["tag_pattern"], pub["tags"], whole_tags)
    releases, whole, err = releases_for(name, {t["name"] for t in kept}, host) if kept else ([], True, "")
    row["versions"] = [github_version(name, t, i < pub["checks"], releases, whole, err, pub, host)
                       for i, t in enumerate(kept)]
    if not whole_tags and len(kept) < pub["tags"]:
        row["older_versions_unread"] = "des tags plus anciens n'ont pas été lus : d'autres versions peuvent exister"
    with_unread(row, "packages", (packages or {}).get(name.lower(), []), packages_why)
    if n["isArchived"] or age_days(n["pushedAt"]) > pub["active_days"]:
        row["deployments_unread"] = f"dépôt archivé ou sans poussée depuis {pub['active_days']} jours : non demandé"
    else:
        def state_of(d: dict):
            got, why = gh([f"repos/{name}/deployments/{d['id']}/statuses?per_page=1"], host)
            if got is None:
                return None, because("l'hébergeur n'a pas donné l'état", why)
            return (got[0].get("state") if got else None), ""      # no status posted yet: no state, and that is read
        rows, why = gh([f"repos/{name}/deployments?per_page={pub['deployments']}"], host)
        with_unread(row, "deployments", *deployments_of(rows, state_of, why))
    return row


def github_packages(owner: str, pub: dict, host: str) -> tuple[dict | None, str]:
    """The packages of one owner by repository, or why they were not read. The gh sign-in needs `read:packages`.
    Asked of the user's route: an organisation's packages are said unread by the code host's own refusal."""
    found = []
    for kind in pub["package_types"]:
        got, err = gh([f"users/{owner}/packages?package_type={kind}&per_page=100"], host)
        if got is None:
            if "read:packages" in err:
                return None, "la connexion gh n'a pas le droit read:packages (gh auth refresh -s read:packages)"
            return None, because("paquets non donnés par l'hébergeur", err)
        if len(got) == 100:
            return None, f"plus de 100 paquets « {kind} » : liste non lue en entier"
        for p in got:
            path = f"users/{owner}/packages/{kind}/{urllib.parse.quote(p['name'], safe='')}/versions?per_page=5"
            p["versions"] = gh([path], host)[0]
        found += got
    return packages_by_repo(found), ""


def github(src: dict, pub: dict) -> tuple[list[dict], str]:
    """(the repositories read, why the source was not read whole). What was read before a failure is kept."""
    host, rows = src.get("host", ""), []
    for owner in src["owners"]:
        nodes, after = [], None
        while True:
            got, err = gh(["graphql", "-f", "query=" + GH_QUERY, "-f", "owner=" + owner]
                          + (["-f", "after=" + after] if after else []), host)
            if got is None:
                return rows, "gh n'a pas répondu (gh auth status ?) : " + err
            found = (got.get("data") or {}).get("repositoryOwner")
            if not found:
                return rows, f"propriétaire inconnu de l'hébergeur : {owner}"
            page = found["repositories"]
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
        row = {"name": src["name"], "type": src["type"], "count": 0, "error": ""}
        if src["type"] == "github":
            got, row["error"] = github(src, pub)
        elif not os.environ.get(src.get("token_env") or ""):
            got, row["off"] = [], OFF          # optional and not set up: said, and no error to show
        else:
            got, row["error"] = [], NOT_YET
        for r in got:
            r["source"] = src["name"]
        repos += got
        sources.append({**row, "count": len(got)})
    repos.sort(key=lambda r: (r["codehost"], r["repo"].lower()))
    doc = {"schema": SCHEMA, "at": NOW.isoformat(timespec="minutes"),
           "settings": {k: pub[k] for k in ("tag_pattern", "tags", "checks", "active_days", "deployments")},
           "sources": sources, "repos": repos}
    out.mkdir(parents=True, exist_ok=True)
    cut = [s for s in sources if s["type"] == "github" and s["error"]]
    if cut and (out / "publications.json").exists():
        # a source that answered half must not replace a whole reading by a poorer one
        for s in cut:
            print(f"source {s['name']} ({s['type']}): {s['error']} -- la lecture précédente reste")
        return 1
    (out / "publications.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    versions = [v for r in repos for v in r["versions"]]
    print(f"{len(repos):4}  dépôts, {sum(bool(r['versions']) for r in repos)} avec un tag de version")
    print(f"{len(versions):4}  versions lues, {sum(bool(v.get('release')) for v in versions)} avec une release")
    for field in ("packages", "deployments"):
        n = sum(field + "_unread" in r for r in repos)
        if n:
            print(f"{n:4}  dépôts dont « {field} » n'est pas lu")
    for s in sources:
        note = s["error"] or s.get("off", "")
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {note}" if note else ""))
    return 1 if cut else 0


if __name__ == "__main__":
    sys.exit(main())
