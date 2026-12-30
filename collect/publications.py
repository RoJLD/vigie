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
optional: read over REST once the environment variable their `token_env` names holds a token, off and silent until
then. Everything else is under the optional `publications` key; DEFAULTS below is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from release_train import NOW, age_days, rest, signature_of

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

NOT_YET = "pas encore lu par ce collecteur"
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


# ---------------------------------------------------------------- gitlab

PAGE = 100
PROJECT_PAGES = 10      # 100 projects each
# a commit status, in the words of every code host: None while it has not ended
GITLAB_CONCLUSION = {"success": "success", "failed": "failure", "canceled": "cancelled", "skipped": "skipped",
                     "manual": "action_required"}
GITLAB_RUNNING = ("created", "pending", "running", "preparing", "scheduled", "waiting_for_resource", "canceling")
UNREADABLE = "jeton illisible : la variable que la configuration nomme tient un caractère qu'un en-tête ne porte pas"


def token_of(src: dict) -> str:
    """The token of a source, from the variable it names; '' when it holds none or something no header can carry."""
    token = os.environ.get(src.get("token_env") or "", "").strip()
    return token if token.isprintable() else ""


def token_state(src: dict) -> str:
    """off (nothing set: the source is not asked for), unreadable (something set that cannot be sent), or on."""
    if not os.environ.get(src.get("token_env") or "", "").strip():
        return "off"
    return "on" if token_of(src) else "unreadable"


def getter(base: str, token: str, header: str, before: str = ""):
    """get(path) -> (the answer, '') or (None, why), the why starting with « HTTP 404 » and the like. Reads only.
    The why goes into the reading, so it never holds the token: an error that could quote what was sent gives its
    kind alone, and the token is taken out of any other."""
    def get(path: str):
        try:
            return rest(base + path, before + token if token else "", header), ""
        except urllib.error.HTTPError as e:
            return None, f"HTTP {e.code}"
        except ValueError as e:                 # a refused header is quoted whole in its message
            return None, type(e).__name__
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            why = f"{type(e).__name__}: {e}"
            return None, (why.replace(token, "***") if token else why)[:200]
    return get


def paged(get, path: str, pages: int, enough=lambda rows: False, size: int = PAGE,
          word: str = "per_page", to_empty: bool = False) -> tuple[list | None, bool, str]:
    """(the rows read, whether the list was read to its end, why not). Pages are asked until the list ends,
    `enough(rows)` says so, or `pages` were read. `size` and `word`: how this code host is asked for a page.
    `to_empty`: the code host may give smaller pages than asked, so only an empty page is the end."""
    rows: list = []
    for page in range(1, pages + 1):
        got, err = get(f"{path}{'&' if '?' in path else '?'}{word}={size}&page={page}")
        if got is not None and not isinstance(got, list):
            got, err = None, "réponse inattendue : pas une liste"
        if got is None:
            return (rows, False, err) if rows else (None, False, err)
        rows += got
        if not got or (len(got) < size and not to_empty):
            return rows, True, ""
        if enough(rows):
            break
    return rows, False, ""


def dropped(rows: list, tags: list) -> str:
    """Why the tags read are not all the tags given: rows without what a tag needs are left out, and said."""
    n = len(rows) - len(tags)
    return f"{n} tag(s) donnés sans nom, sans commit ou sans date : laissés de côté" if n else ""


def by_date(tags: list[dict]) -> list[dict]:
    """Newest first, by the moment itself: two dates written in two time zones do not order as text."""
    def moment(t: dict) -> float:
        try:
            when = dt.datetime.fromisoformat(t["date"].replace("Z", "+00:00"))
            return (when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)).timestamp()
        except ValueError:
            return 0.0
    return sorted(tags, key=moment, reverse=True)


def gitlab_tags(rows: list[dict]) -> list[dict]:
    """Tags as the rules above read them. A tag is annotated when it points at a tag object, not at its commit;
    `oid` is what the tag name points at."""
    out = []
    for t in rows:
        commit = t.get("commit") or {}
        date = t.get("created_at") or commit.get("committed_date") or commit.get("created_at")
        if t.get("name") and commit.get("id") and date:
            annotated = t["target"] != commit["id"] if t.get("target") else t.get("created_at") is not None
            out.append({"name": t["name"], "date": date, "commit": commit["id"], "annotated": annotated,
                        "oid": t.get("target") or commit["id"]})
    return out


def gitlab_signature(annotated: bool, got: dict | None, err: str) -> tuple[str | None, str]:
    """GitLab answers 404 for a tag that carries no signature: that is an answer, any other failure is not."""
    if not annotated:
        return signature_of(None, False), ""
    if got is None:
        return ("unsigned", "") if err == "HTTP 404" else (None, because("l'hébergeur n'a pas donné la signature", err))
    return ("verified" if got.get("verification_status") == "verified" else "signed"), ""


def gitlab_release(tag: str, releases: list[dict] | None, whole: bool = True, err: str = "") -> tuple[dict | None, str]:
    """GitLab has no draft and no pre-release: a release there is out, or `upcoming` when dated in the future.
    The file names are given, not their sizes."""
    if releases is None:
        return None, because("l'hébergeur n'a pas donné ses releases", err)
    r = next((x for x in releases if x.get("tag_name") == tag), None)
    if r is None:
        return None, "" if whole else "release non trouvée dans la partie lue de la liste des releases"
    return {"draft": False, "upcoming": bool(r.get("upcoming_release")), "published_at": r.get("released_at") or None,
            "url": ((r.get("_links") or {}).get("self")) or "",
            "assets": [{"name": a.get("name", "")} for a in ((r.get("assets") or {}).get("links") or [])]}, ""


def gitlab_pull(requests: list[dict] | None, commit: str, err: str = "") -> tuple[dict | None, str]:
    """The merge request whose merge IS the tagged commit: its merge commit, its squashed commit, or its last
    commit when it was merged without a merge commit."""
    if requests is None:
        return None, because("l'hébergeur n'a pas donné les demandes de fusion de ce commit", err)
    def is_it(m: dict) -> bool:
        made = [m.get("merge_commit_sha"), m.get("squash_commit_sha")]
        return m.get("state") == "merged" and (commit in made or (not any(made) and m.get("sha") == commit))
    m = next((x for x in requests if is_it(x)), None)
    if m is None:
        return None, ""
    when = {"merged_at": m["merged_at"]} if m.get("merged_at") else {"merged_at_unread": "date non donnée par l'hébergeur"}
    return {"number": m.get("iid"), **when, "base": m.get("target_branch", "")}, ""


def gitlab_checks(statuses: list[dict] | None, err: str = "") -> tuple[list[dict] | None, str]:
    if statuses is None:
        return None, because("l'hébergeur n'a pas donné les vérifications de ce commit", err)
    if len(statuses) >= PAGE:
        return None, "plus de vérifications que l'hébergeur n'en donne en une page : liste non lue en entier"
    rows = []
    for s in statuses:
        state = s.get("status", "")
        row = {"name": s.get("name", ""), "kind": "status"}
        if state in GITLAB_RUNNING:
            rows.append({**row, "conclusion": None, "completed_at": None})
        elif state in GITLAB_CONCLUSION:
            rows.append({**row, "conclusion": GITLAB_CONCLUSION[state], "completed_at": s.get("finished_at")})
        else:
            rows.append({**row, "conclusion_unread": f"état inconnu de ce collecteur : {state or 'vide'}"})
    return sorted(rows, key=lambda r: r["name"].lower()), ""


def gitlab_packages(rows: list[dict] | None, whole: bool, visibility: str | None, err: str = "") -> tuple[list | None, str]:
    """One row per package name and kind, its versions newest first. A package there is as visible as its project."""
    if rows is None:
        return None, because("paquets non donnés par l'hébergeur", err)
    if not whole:
        return None, "liste des paquets non lue en entier"
    by: dict[tuple, list[dict]] = {}
    for p in rows:
        by.setdefault((p.get("name", ""), p.get("package_type", "")), []).append(p)
    out = []
    for (name, kind), versions in sorted(by.items()):
        versions.sort(key=lambda p: p.get("created_at") or "", reverse=True)
        out.append({"name": name, "type": kind, "visibility": visibility, "updated_at": versions[0].get("created_at"),
                    "versions": [{"version": p.get("version", ""), "published_at": p.get("created_at")}
                                 for p in versions[:5]]})
    return out, ""


def gitlab_deployments(rows: list[dict] | None, err: str = "") -> tuple[list[dict] | None, str]:
    def state_of(d: dict):
        return (d["status"], "") if d.get("status") else (None, "état non donné par l'hébergeur")
    shaped = None if rows is None else [{"environment": (d.get("environment") or {}).get("name", ""), "ref": d.get("ref", ""),
                                         "sha": d.get("sha", ""), "created_at": d.get("created_at"),
                                         "status": d.get("status")} for d in rows]
    return deployments_of(shaped, state_of, err)


def gitlab_project(p: dict, pub: dict, get) -> dict:
    api, parent = f"/projects/{p['id']}", p.get("forked_from_project") or {}
    row = {"codehost": "gitlab", "source": "", "repo": p["path_with_namespace"], "url": p.get("web_url", ""),
           "visibility": visibility_of(p.get("visibility")), "archived": bool(p.get("archived")),
           "fork": bool(parent), "parent": parent.get("path_with_namespace"), "default": p.get("default_branch")}
    found, whole_tags, err = paged(get, api + "/repository/tags?order_by=updated&sort=desc", TAG_PAGES,
                                   lambda rows: enough_tags(gitlab_tags(rows), pub["tag_pattern"], pub["tags"]))
    if found is None:
        row["versions_unread"] = because("l'hébergeur n'a pas donné ses tags", err)
        kept = []
    else:
        tags = gitlab_tags(found)
        if dropped(found, tags):
            row["tags_unread"], whole_tags = dropped(found, tags), False
        kept = version_tags(tags, pub["tag_pattern"], pub["tags"], whole_tags)
        wanted_tags = {t["name"] for t in kept}
        releases, whole, why = paged(get, api + "/releases", RELEASE_PAGES,
                                     lambda rows: wanted_tags <= {r.get("tag_name") for r in rows}) \
            if kept else ([], True, "")
        versions = []
        for i, t in enumerate(kept):
            v = {"tag": t["name"], **{k: t[k] for k in ("commit", "date", "annotated", "previous", "previous_unread")
                                      if k in t}}
            signed = get(f"{api}/repository/tags/{urllib.parse.quote(t['name'], safe='')}/signature") \
                if t["annotated"] else (None, "")
            with_unread(v, "signature", *gitlab_signature(t["annotated"], *signed))
            with_unread(v, "release", *gitlab_release(t["name"], releases, whole, why))
            at = f"{api}/repository/commits/{t['commit']}"
            requests, why_not = get(at + f"/merge_requests?per_page={PAGE}")
            with_unread(v, "pull", *gitlab_pull(requests, t["commit"], why_not))
            if i < pub["checks"]:
                with_unread(v, "checks", *gitlab_checks(*get(at + f"/statuses?per_page={PAGE}")))
            else:
                v["checks_unread"] = f"seuls les {pub['checks']} derniers tags ont leurs vérifications lues"
            versions.append(v)
        row["versions"] = versions
        if not whole_tags and len(kept) < pub["tags"]:
            row["older_versions_unread"] = "des tags plus anciens n'ont pas été lus : d'autres versions peuvent exister"
    packages, whole, err = paged(get, api + "/packages?order_by=created_at&sort=desc", 1)
    with_unread(row, "packages", *gitlab_packages(packages, whole, row["visibility"], err))
    if row["archived"] or age_days(p.get("last_activity_at") or NOW.isoformat()) > pub["active_days"]:
        row["deployments_unread"] = f"dépôt archivé ou sans activité depuis {pub['active_days']} jours : non demandé"
    else:
        with_unread(row, "deployments", *gitlab_deployments(
            *get(api + f"/deployments?order_by=created_at&sort=desc&per_page={pub['deployments']}")))
    return row


def gitlab(src: dict, pub: dict, get=None) -> tuple[list[dict], str]:
    """The projects the token's owner is a member of. `get` is given by a test; else it reads the code host."""
    get = get or getter(src.get("url", "https://gitlab.com").rstrip("/") + "/api/v4", token_of(src), "PRIVATE-TOKEN")
    projects, whole, err = paged(get, "/projects?membership=true&order_by=id&sort=asc", PROJECT_PAGES)
    if projects is None:
        return [], because("non joint", err)
    keep = [p for p in projects if not any(fnmatch.fnmatch(p["path_with_namespace"], g) for g in pub["ignore"])]
    with ThreadPoolExecutor(pub["workers"]) as pool:
        rows = list(pool.map(lambda p: gitlab_project(p, pub, get), keep))
    return rows, "" if whole else because("liste des projets non lue en entier", err)


# ---------------------------------------------------------------- forgejo (and gitea)

FJ_PAGE = 50            # the most a Forgejo gives in a page unless its own settings say otherwise
# the code host's own words, as GitHub's statuses give them: an « error » stays one
FJ_CONCLUSION = {"success": "success", "failure": "failure", "error": "error", "warning": "neutral",
                 "skipped": "skipped"}


def fj_paged(get, path: str, pages: int, enough=lambda rows: False):
    """An administrator may set this code host's pages smaller than asked: only an empty page ends a list."""
    return paged(get, path, pages, enough, FJ_PAGE, "limit", to_empty=True)


def forgejo_tags(rows: list[dict]) -> list[dict]:
    """A tag is annotated when its own id is not the commit's: `oid` is then the tag object. A tag given without
    its id keeps `oid` None: whether it is annotated, and so its signature, was not read."""
    out = []
    for t in rows:
        commit = t.get("commit") or {}
        if t.get("name") and commit.get("sha") and commit.get("created"):
            oid = t.get("id")
            out.append({"name": t["name"], "date": commit["created"], "commit": commit["sha"],
                        "annotated": bool(oid) and oid != commit["sha"], "oid": oid})
    return out


def forgejo_signature(t: dict, got: dict | None, err: str) -> tuple[str | None, str]:
    """This code host answers for a tag with the verification of its commit when the tag itself carries no
    signature (and one of its kin always does): only a verification made on the tag's own text is the tag's.
    That text begins with « object »; a commit's begins with « tree ». Anything else is `unknown`."""
    if t["oid"] is None:
        return None, "l'hébergeur n'a pas donné l'identifiant du tag : annoté ou non, signé ou non, non lu"
    if not t["annotated"]:
        return signature_of(None, False), ""
    if got is None:
        return None, because("l'hébergeur n'a pas donné l'objet du tag", err)
    v = got.get("verification") or {}
    if not (v.get("payload") or "").startswith("object "):
        return "unknown", ""
    return ("verified" if v.get("verified") else "signed"), ""


def forgejo_pull(got: dict | None, commit: str, err: str) -> tuple[dict | None, str]:
    """The code host gives the one pull request of a commit, or 404 when it knows none."""
    if got is None:
        return (None, "") if err == "HTTP 404" else (None, because("l'hébergeur n'a pas donné la PR de ce commit", err))
    return pull_of([got], commit)


def forgejo_checks(combined: dict | None, err: str = "") -> tuple[list[dict] | None, str]:
    if combined is None:
        return None, because("l'hébergeur n'a pas donné les vérifications de ce commit", err)
    statuses = combined.get("statuses") or []
    if (combined.get("total_count") or 0) > len(statuses):
        return None, "plus de vérifications que l'hébergeur n'en donne en une page : liste non lue en entier"
    rows = []
    for s in statuses:
        state, row = s.get("status") or s.get("state") or "", {"name": s.get("context", ""), "kind": "status"}
        if state == "pending":
            rows.append({**row, "conclusion": None, "completed_at": None})
        elif state in FJ_CONCLUSION:
            rows.append({**row, "conclusion": FJ_CONCLUSION[state], "completed_at": s.get("updated_at")})
        else:
            rows.append({**row, "conclusion_unread": f"état inconnu de ce collecteur : {state or 'vide'}"})
    return sorted(rows, key=lambda r: r["name"].lower()), ""


def forgejo_packages(rows: list[dict] | None, whole: bool, err: str = "") -> tuple[dict | None, str]:
    """{owner/name in lower case: its packages}, one row per package name and kind, or why they were not read."""
    if rows is None:
        if err in ("HTTP 401", "HTTP 403"):
            return None, "le jeton n'a pas le droit read:package"
        return None, because("paquets non donnés par l'hébergeur", err)
    if not whole:
        return None, "liste des paquets non lue en entier"
    by: dict[tuple, list[dict]] = {}
    for p in rows:
        repo = ((p.get("repository") or {}).get("full_name") or "").lower()
        by.setdefault((repo, p.get("name", ""), p.get("type", "")), []).append(p)
    out: dict[str, list[dict]] = {}
    for (repo, name, kind), versions in sorted(by.items()):
        versions.sort(key=lambda p: p.get("created_at") or "", reverse=True)
        out.setdefault(repo, []).append({
            "name": name, "type": kind, "updated_at": versions[0].get("created_at"),
            "versions": [{"version": p.get("version", ""), "published_at": p.get("created_at")} for p in versions[:5]]})
    return out, ""


def forgejo_repo(name: str, pub: dict, get, packages: dict | None, packages_why: str) -> dict:
    api = "/repos/" + "/".join(urllib.parse.quote(part, safe="") for part in name.split("/"))
    info, err = get(api)
    row = {"codehost": "forgejo", "source": "", "repo": name}
    if info is None:
        return {**row, "repo_unread": because("dépôt non donné par l'hébergeur : introuvable, ou privé sans jeton", err)}
    row.update({"repo": info.get("full_name") or name, "url": info.get("html_url", ""),
                "visibility": "internal" if info.get("internal") else visibility_of(None, info.get("private")),
                "archived": bool(info.get("archived")), "fork": bool(info.get("fork")),
                "parent": (info.get("parent") or {}).get("full_name"), "default": info.get("default_branch")})
    # every page is read, five hundred tags at most: the order the code host lists its tags in is not relied on
    found, whole_tags, err = fj_paged(get, api + "/tags", TAG_PAGES)
    if found is None:
        row["versions_unread"] = because("l'hébergeur n'a pas donné ses tags", err)
    elif not whole_tags:
        # the tags read are not known to be the newest: no version is given rather than maybe the wrong ones
        row["versions_unread"] = because(f"plus de {len(found)} tags : liste non lue en entier", err)
    else:
        tags = by_date(forgejo_tags(found))
        if dropped(found, tags):
            row["tags_unread"] = dropped(found, tags)
        kept = version_tags(tags, pub["tag_pattern"], pub["tags"], not dropped(found, tags))
        wanted_tags = {t["name"] for t in kept}
        releases, whole, why = fj_paged(get, api + "/releases", RELEASE_PAGES,
                                        lambda rows: wanted_tags <= {r.get("tag_name") for r in rows}) \
            if kept else ([], True, "")
        versions = []
        for i, t in enumerate(kept):
            v = {"tag": t["name"], **{k: t[k] for k in ("commit", "date", "annotated", "previous", "previous_unread")
                                      if k in t}}
            if t["oid"] is None:
                del v["annotated"]
            signed = get(f"{api}/git/tags/{t['oid']}") if t["annotated"] else (None, "")
            with_unread(v, "signature", *forgejo_signature(t, *signed))
            with_unread(v, "release", *release_of(t["name"], releases, whole, why))
            at = f"{api}/commits/{t['commit']}"
            request, why_not = get(at + "/pull")
            with_unread(v, "pull", *forgejo_pull(request, t["commit"], why_not))
            if i < pub["checks"]:
                with_unread(v, "checks", *forgejo_checks(*get(at + f"/status?limit={FJ_PAGE}")))
            else:
                v["checks_unread"] = f"seuls les {pub['checks']} derniers tags ont leurs vérifications lues"
            versions.append(v)
        row["versions"] = versions
    mine = [{**p, "visibility": row["visibility"]} for p in (packages or {}).get(row["repo"].lower(), [])]
    with_unread(row, "packages", mine, packages_why)
    row["deployments_unread"] = "cet hébergeur ne tient pas de liste de déploiements"
    return row


def forgejo(src: dict, pub: dict, get=None) -> tuple[list[dict], str]:
    """The repositories the source names (`repos`, owner/name). `get` is given by a test."""
    get = get or getter(src["url"].rstrip("/") + "/api/v1", token_of(src), "Authorization", "token ")
    names = [r for r in src.get("repos") or [] if not any(fnmatch.fnmatch(r, g) for g in pub["ignore"])]
    by_owner: dict[str, tuple] = {}
    for owner in sorted({n.split("/")[0] for n in names}):
        rows, whole, err = fj_paged(get, f"/packages/{urllib.parse.quote(owner, safe='')}", 4)
        by_owner[owner] = forgejo_packages(rows, whole, err)
    with ThreadPoolExecutor(pub["workers"]) as pool:
        rows = list(pool.map(lambda n: forgejo_repo(n, pub, get, *by_owner[n.split("/")[0]]), names))
    unread = [r for r in rows if "repo_unread" in r]
    if unread and len(unread) == len(rows):
        return [], unread[0]["repo_unread"]
    return rows, ""


# ---------------------------------------------------------------- output

# the optional sources: read only once their token is set; github is always read
READERS = {"gitlab": gitlab, "forgejo": forgejo}

def keep_previous(repos: list[dict], sources: list[dict], previous: dict | None) -> tuple[list[dict], list[dict]]:
    """(the repositories to write, the sources that answered in part). A source that failed or answered in part
    keeps its repositories of the previous reading, and says since when (`kept_from`); the sources that answered
    whole are written fresh. One source in trouble never holds back another's reading."""
    cut = [s for s in sources if s["error"] and s["error"] != NOT_YET]
    for s in cut:
        old = [r for r in (previous or {}).get("repos") or [] if r.get("source") == s["name"]]
        if old:
            repos = [r for r in repos if r.get("source") != s["name"]] + old
            before = next((p for p in previous.get("sources") or [] if p.get("name") == s["name"]), {})
            # kept twice in a row: still the day it was really read
            s["count"], s["kept_from"] = len(old), before.get("kept_from") or previous.get("at")
    return repos, cut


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
        elif token_state(src) == "off":
            got, row["off"] = [], OFF          # optional and not set up: said, and no error to show
        elif token_state(src) == "unreadable":
            got, row["error"] = [], UNREADABLE
        elif src["type"] in READERS:
            got, row["error"] = READERS[src["type"]](src, pub)
        else:
            got, row["error"] = [], NOT_YET
        for r in got:
            r["source"] = src["name"]
        repos += got
        sources.append({**row, "count": len(got)})
    out.mkdir(parents=True, exist_ok=True)
    try:
        previous = json.loads((out / "publications.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = None
    repos, cut = keep_previous(repos, sources, previous)
    repos.sort(key=lambda r: (r["codehost"], r["repo"].lower()))
    doc = {"schema": SCHEMA, "at": NOW.isoformat(timespec="minutes"),
           "settings": {k: pub[k] for k in ("tag_pattern", "tags", "checks", "active_days", "deployments")},
           "sources": sources, "repos": repos}
    (out / "publications.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    versions = [v for r in repos for v in r.get("versions") or []]
    print(f"{len(repos):4}  dépôts, {sum(bool(r.get('versions')) for r in repos)} avec un tag de version")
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
