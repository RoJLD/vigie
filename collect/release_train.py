"""Release train: what waits for a tag or a signature in each repository, and since when.

Usage:  python release_train.py [--config config.json] [--out out]

Per repository that tags its versions: the last tag, its age and whether it is signed, the commits merged since and
the date of the oldest one, the version the default branch already announces when no tag carries it yet, the pull
requests a missing tag holds, and the pins of other repositories that lag behind. No model, no write anywhere but
--out (release_train.json, release_train.html).

Sources are the tower's own (`sources` of config.json): github (the gh CLI), forgejo and gitlab (REST, token read from
the environment variable the config names), git (local checkouts no code host above covered, as of their last fetch).
It reads `holds` (those with `until_tag`) and, when it exists, out/tower.json for the pull requests they hold.
Everything else is under the optional `release_train` key; DEFAULTS below is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "active_days": 30,                  # a repository pushed longer ago than this is left out
    "lapsed_days": 30,                  # a last tag older than this, with no rhythm declared: it stopped tagging
    "tag_pattern": r"^v?\d+\.\d+",      # what counts as a version tag
    "include_forks": False,
    "ignore": [],                       # globs on owner/name
    "workers": 8,
    # [{match (glob on owner/name), file, pattern (regex, group 1 is the version)}]: where the default branch
    # announces its version, to see a version prepared and not tagged yet
    "versions": [],
    # [{match, days}]: the release rhythm a repository promised itself
    "cadence": [],
    # [{name, repo (the one that pins), file, pattern (regex, group 1 is the pinned tag), of (the one pinned)}]
    "pins": [],
}

# The order is the sorting rule of the page: what needs someone first.
STATES = [
    ("gesture", "Attend un tag ou une signature"),
    ("overdue", "En retard sur son rythme"),
    ("loaded", "Du travail attend la prochaine release"),
    ("lapsed", "Ne pose plus de tags"),
    ("current", "À jour : rien depuis le dernier tag"),
]


def run(cmd: list[str], cwd: str | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    return p.returncode, p.stdout


def age_days(iso: str) -> float:
    return round((NOW - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 86400, 1)


def fr(n: float) -> str:
    return str(n).replace(".", ",")


# ---------------------------------------------------------------- rules (no network: test_release_train.py)

def version_key(v: str) -> tuple:
    """'v0.12.1' -> (0, 12, 1): enough to order the tags of one repository."""
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def last_version_tag(tags: list[dict], pattern: str) -> dict | None:
    """The newest tag that names a version. `tags` come newest first, each {name, date, ...}."""
    return next((t for t in tags if re.search(pattern, t["name"])), None)


def signature_of(verification: dict | None, annotated: bool) -> str:
    """verified, signed (a signature the code host cannot check against a key it knows), unsigned, light (a lightweight
    tag carries no signature at all), unknown (the code host does not say)."""
    if not annotated:
        return "light"
    if verification is None:
        return "unknown"
    if verification.get("verified"):
        return "verified"
    return "unsigned" if verification.get("reason") == "unsigned" else "signed"


def behind(pinned: str, tags: list[str], pattern: str) -> int:
    """How many version tags of the pinned repository are newer than the pin."""
    return sum(1 for t in tags if re.search(pattern, t) and version_key(t) > version_key(pinned))


def classify(w: dict) -> tuple[str, str]:
    """(state, the reason shown) of a wagon. First rule that fits wins."""
    if w["awaiting"]:
        a = w["awaiting"]
        held = f", {w['held_prs']} PR retenue(s)" if w.get("held_prs") else ""
        ready = f" ; {w['default']} annonce déjà {w['prepared']}" if w["prepared"] else ""
        return "gesture", f"{a['who']} : {a['reason']}{held}{ready}"
    if w["prepared"]:
        return "gesture", (f"la branche {w['default']} annonce {w['prepared']}, "
                           + (f"le dernier tag est {w['tag']}" if w["tag"] else "aucun tag n'existe"))
    if not w["ahead"]:
        return "current", f"{w['tag']} est la tête de {w['default']}"
    load = f"{w['ahead']} commit(s) depuis {w['tag']}, le plus ancien attend depuis {fr(w['since'])} j"
    if w["cadence_days"] and w["tag_age"] > w["cadence_days"]:
        return "overdue", f"dernier tag il y a {fr(w['tag_age'])} j pour un rythme de {w['cadence_days']} j ; {load}"
    if not w["cadence_days"] and w["tag_age"] > w["lapsed_days"]:
        return "lapsed", f"dernier tag il y a {fr(w['tag_age'])} j, {w['ahead']} commit(s) depuis"
    return "loaded", load


def waiting_pulls(pulls: list | None, since: str, page: int, tagged: str = "") -> dict:
    """What the next version holds: the pull requests merged after the last tag's commit, newest first. `pulls` are
    the closed ones of the default branch, last updated first; None: not read. The one whose merge is the `tagged`
    commit is the last version's own: the code host dates a merge a second after its commit. `waiting_cut`: the page was full
    before reaching that date, so there are more."""
    if pulls is None:
        return {"waiting": None, "waiting_cut": False}
    merged = [p for p in pulls if (p.get("merged_at") or "") > since
              and not (tagged and p.get("merge_commit_sha") == tagged)]
    merged.sort(key=lambda p: p["merged_at"], reverse=True)
    named = [{"number": p["number"], "title": " ".join((p.get("title") or "").split())[:160]} for p in merged]
    return {"waiting": named,
            "waiting_cut": len(pulls) >= page and (pulls[-1].get("updated_at") or "") > since}


def wagon(row: dict, tags: list[dict], ahead: int, oldest: str, signature: str, cfg: dict, rt: dict, held: dict,
          declared: str) -> dict | None:
    """One repository's line, or None when it has no version tag and nothing waits for one."""
    tag = last_version_tag(tags, rt["tag_pattern"])
    awaiting = None
    for h in cfg.get("holds", []):
        if h.get("until_tag") and fnmatch.fnmatch(row["repo"], h["match"].split("#")[0]) \
                and h["until_tag"] not in {t["name"] for t in tags}:
            awaiting = {"tag": h["until_tag"], "who": h.get("who", ""), "reason": h.get("reason", "")}
            break
    prepared = declared if declared and (not tag or version_key(declared) > version_key(tag["name"])) else ""
    if not tag and not awaiting and not prepared:
        return None
    cadence = next((c["days"] for c in rt["cadence"] if fnmatch.fnmatch(row["repo"], c["match"])), None)
    w = {"waiting": None, "waiting_cut": False, **row, "tag": tag["name"] if tag else "", "tag_age": age_days(tag["date"]) if tag else None,
         "signature": signature if tag else "", "ahead": ahead if tag else None,
         "since": age_days(oldest) if tag and ahead and oldest else None, "prepared": prepared, "awaiting": awaiting,
         "held_prs": held.get(row["repo"].lower(), 0), "cadence_days": cadence, "lapsed_days": rt["lapsed_days"]}
    w["state"], w["why"] = classify(w)
    return w


def wanted(name: str, fork: bool, pushed: str, rt: dict) -> bool:
    return not ((fork and not rt["include_forks"]) or age_days(pushed) > rt["active_days"]
                or any(fnmatch.fnmatch(name, g) for g in rt["ignore"]))


# ---------------------------------------------------------------- github

PULLS = 100        # closed pull requests read per repository that waits for a version: one page

GH_QUERY = """
query($owner: String!, $after: String) {
  repositoryOwner(login: $owner) { repositories(first: 50, after: $after, ownerAffiliations: OWNER, isArchived: false) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner url isFork isPrivate pushedAt defaultBranchRef { name }
      refs(refPrefix: "refs/tags/", first: 30, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) { nodes {
        name target { __typename oid ... on Tag { tagger { date } target { oid ... on Commit { committedDate } } }
                      ... on Commit { committedDate } } } } }
  } }
}"""


def gh(args: list[str], host: str) -> tuple[int, str]:
    return run(["gh", "api", *(["--hostname", host] if host else []), *args])


def gh_json(path: str, host: str = "", raw: bool = False):
    code, out = gh([path] + (["-H", "Accept: application/vnd.github.raw"] if raw else []), host)
    if code or not out.strip():
        return None
    return out if raw else json.loads(out)


def declared_version(repo: str, branch: str, rt: dict, read) -> str:
    """The version the default branch announces, by the first `versions` rule that fits. `read(file)` -> text."""
    for v in rt["versions"]:
        if fnmatch.fnmatch(repo, v["match"]):
            m = re.search(v["pattern"], read(v["file"]) or "", re.M)
            return m.group(1) if m else ""
    return ""


def github_repo(n: dict, cfg: dict, rt: dict, held: dict, host: str) -> dict | None:
    name, branch = n["nameWithOwner"], (n["defaultBranchRef"] or {}).get("name") or "main"
    tags = []
    for t in n["refs"]["nodes"]:
        tg = t["target"]
        annotated = tg["__typename"] == "Tag"
        date = ((tg.get("tagger") or {}).get("date") or (tg.get("target") or {}).get("committedDate")) if annotated \
            else tg.get("committedDate")
        if date:
            tags.append({"name": t["name"], "date": date, "oid": tg["oid"], "annotated": annotated,
                         "commit_date": (tg.get("target") or tg).get("committedDate") or "",
                         "commit": (tg.get("target") or tg).get("oid") or ""})
    tag = last_version_tag(tags, rt["tag_pattern"])
    ahead, oldest, signature = 0, "", ""
    if tag:
        cmp = gh_json(f"repos/{name}/compare/{urllib.parse.quote(tag['name'])}...{urllib.parse.quote(branch)}"
                      "?per_page=1", host) or {}
        ahead = cmp.get("ahead_by", 0)
        # the comparison lists its commits oldest first: the first one has waited longest
        oldest = ((cmp.get("commits") or [{}])[0].get("commit", {}).get("committer", {}).get("date", "")
                  if ahead else "")
        verification = (gh_json(f"repos/{name}/git/tags/{tag['oid']}", host) or {}).get("verification") \
            if tag["annotated"] else None
        signature = signature_of(verification, tag["annotated"])
    held_by_next = {"waiting": [], "waiting_cut": False}
    if tag and ahead:
        pulls = gh_json(f"repos/{name}/pulls?state=closed&base={urllib.parse.quote(branch)}&sort=updated&direction=desc"
                        f"&per_page={PULLS}", host) if tag["commit_date"] else None
        held_by_next = waiting_pulls(pulls, tag["commit_date"], PULLS, tag["commit"])
    declared = declared_version(name, branch, rt, lambda f: gh_json(
        f"repos/{name}/contents/{f}?ref={urllib.parse.quote(branch)}", host, raw=True))
    row = {"source": "", "repo": name, "url": n["url"], "private": n["isPrivate"], "default": branch, **held_by_next}
    return wagon(row, tags, ahead, oldest, signature, cfg, rt, held, declared)


def github(src: dict, cfg: dict, rt: dict, held: dict) -> tuple[list[dict], int, str]:
    nodes, host = [], src.get("host", "")
    for owner in src["owners"]:
        after = None
        while True:
            code, out = gh(["graphql", "-f", "query=" + GH_QUERY, "-f", "owner=" + owner]
                           + (["-f", "after=" + after] if after else []), host)
            if code or not out.strip():
                return [], 0, "gh n'a pas répondu (gh auth status ?)"
            page = json.loads(out)["data"]["repositoryOwner"]["repositories"]
            nodes += [n for n in page["nodes"] if n]
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
    keep = [n for n in nodes if wanted(n["nameWithOwner"], n["isFork"], n["pushedAt"], rt)]
    with ThreadPoolExecutor(rt["workers"]) as pool:
        got = list(pool.map(lambda n: github_repo(n, cfg, rt, held, host), keep))
    return [w for w in got if w], sum(w is None for w in got), ""


# ---------------------------------------------------------------- forgejo, gitlab, git

def rest(url: str, token: str, header: str, raw: bool = False):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        req.add_unredirected_header(header, token)  # a redirect to another host never carries the token
    with urllib.request.urlopen(req, timeout=15) as r:
        body = r.read().decode("utf-8", "replace")
        return body if raw else json.loads(body)


def forgejo(src: dict, cfg: dict, rt: dict, held: dict) -> tuple[list[dict], int, str]:
    """Works for Gitea too. The API does not say whether a tag is signed: `unknown`."""
    token = os.environ.get(src.get("token_env", ""), "")
    auth, base, out, bare = ("token " + token if token else ""), src["url"].rstrip("/"), [], 0
    try:
        for repo in src["repos"]:
            api = f"{base}/api/v1/repos/{repo}"
            info = rest(api, auth, "Authorization")
            branch = info.get("default_branch", "main")
            tags = [{"name": t["name"], "date": (t.get("commit") or {}).get("created") or NOW.isoformat(),
                     "annotated": bool(t.get("message"))} for t in rest(f"{api}/tags?limit=30", auth, "Authorization")]
            tags.sort(key=lambda t: t["date"], reverse=True)
            tag = last_version_tag(tags, rt["tag_pattern"])
            ahead, oldest = 0, ""
            if tag:
                cmp = rest(f"{api}/compare/{urllib.parse.quote(tag['name'])}...{urllib.parse.quote(branch)}", auth,
                           "Authorization")
                commits = cmp.get("commits", [])
                ahead = cmp.get("total_commits", len(commits))
                dates = [c.get("created") or c.get("commit", {}).get("committer", {}).get("date", "") for c in commits]
                oldest = min([d for d in dates if d], default="")

            def read(f: str) -> str:
                try:
                    return rest(f"{api}/raw/{f}?ref={urllib.parse.quote(branch)}", auth, "Authorization", raw=True)
                except urllib.error.HTTPError:
                    return ""
            w = wagon({"source": "", "repo": repo, "url": info.get("html_url", ""), "private": info.get("private"),
                       "default": branch}, tags, ahead, oldest, "unknown", cfg, rt, held,
                      declared_version(repo, branch, rt, read))
            out, bare = out + ([w] if w else []), bare + (w is None)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        hint = (" : dépôt introuvable, ou privé sans jeton dans la variable " + src.get("token_env", "token_env")
                if "404" in str(e) else "")
        return out, bare, f"non joint ({type(e).__name__}: {e}){hint}"
    return out, bare, ""


def gitlab(src: dict, cfg: dict, rt: dict, held: dict) -> tuple[list[dict], int, str]:
    token = os.environ.get(src.get("token_env", ""), "")
    base, out, bare = src.get("url", "https://gitlab.com").rstrip("/"), [], 0
    if not token:
        return out, bare, f"pas de jeton dans la variable {src.get('token_env', '(token_env absent)')}"
    try:
        for p in rest(f"{base}/api/v4/projects?membership=true&archived=false&per_page=100", token, "PRIVATE-TOKEN"):
            name = p["path_with_namespace"]
            if not wanted(name, bool(p.get("forked_from_project")), p.get("last_activity_at") or NOW.isoformat(), rt):
                continue
            api, branch = f"{base}/api/v4/projects/{p['id']}", p.get("default_branch") or "main"
            tags = [{"name": t["name"], "date": t["commit"]["created_at"], "annotated": bool(t.get("message"))}
                    for t in rest(f"{api}/repository/tags?per_page=30", token, "PRIVATE-TOKEN")]
            tag = last_version_tag(tags, rt["tag_pattern"])
            ahead, oldest = 0, ""
            if tag:
                commits = rest(f"{api}/repository/compare?from={urllib.parse.quote(tag['name'])}"
                               f"&to={urllib.parse.quote(branch)}", token, "PRIVATE-TOKEN").get("commits", [])
                ahead, oldest = len(commits), min((c["created_at"] for c in commits), default="")

            def read(f: str) -> str:
                try:
                    return rest(f"{api}/repository/files/{urllib.parse.quote(f, safe='')}/raw?ref="
                                + urllib.parse.quote(branch), token, "PRIVATE-TOKEN", raw=True)
                except urllib.error.HTTPError:
                    return ""
            w = wagon({"source": "", "repo": name, "url": p.get("web_url", ""),
                       "private": p.get("visibility") != "public", "default": branch}, tags, ahead, oldest,
                      "unknown", cfg, rt, held, declared_version(name, branch, rt, read))
            out, bare = out + ([w] if w else []), bare + (w is None)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        return out, bare, f"non joint ({type(e).__name__}: {e})"
    return out, bare, ""


def git_local(src: dict, cfg: dict, rt: dict, held: dict, known: set[str]) -> tuple[list[dict], int, str]:
    """Checkouts no code host above covered, as of their last fetch. A signed tag is `signed`: checking it needs the
    owner's keys, which this never reads."""
    out, bare, missing = [], 0, []
    for entry in src["checkouts"]:
        path, name = entry["path"], entry.get("name") or Path(entry["path"]).name
        if (entry.get("github") or "").lower() in known or name.lower() in {k.split("/")[-1] for k in known}:
            continue
        code, head = run(["git", "symbolic-ref", "--short", f"refs/remotes/{entry.get('remote', 'origin')}/HEAD"],
                         cwd=path)
        if code:
            missing.append(name)
            continue
        ref = head.strip()
        _, listing = run(["git", "for-each-ref", "refs/tags", "--sort=-creatordate", "--count=30",
                          "--format=%(refname:short)\t%(creatordate:iso-strict)\t%(objecttype)"], cwd=path)
        tags = [{"name": a, "date": b, "annotated": c == "tag"}
                for a, b, c in (line.split("\t") for line in listing.splitlines() if line.count("\t") == 2)]
        tag = last_version_tag(tags, rt["tag_pattern"])
        ahead, oldest, signature = 0, "", ""
        if tag:
            _, n = run(["git", "rev-list", "--count", f"{tag['name']}..{ref}"], cwd=path)
            ahead = int(n.strip() or 0)
            _, dates = run(["git", "log", "--reverse", "--format=%cI", f"{tag['name']}..{ref}"], cwd=path)
            oldest = (dates.splitlines() or [""])[0]
            _, body = run(["git", "cat-file", "-p", f"refs/tags/{tag['name']}"], cwd=path)
            signature = "light" if not tag["annotated"] else "signed" if "-----BEGIN" in body else "unsigned"
        w = wagon({"source": "", "repo": name, "url": "", "private": None, "default": ref.split("/", 1)[-1]}, tags,
                  ahead, oldest, signature, cfg, rt, held,
                  declared_version(name, ref, rt, lambda f: run(["git", "show", f"{ref}:{f}"], cwd=path)[1]))
        out, bare = out + ([w] if w else []), bare + (w is None)
    return out, bare, ("introuvable : " + ", ".join(missing)) if missing else ""


# ---------------------------------------------------------------- pins, page

def pins(rt: dict, host: str = "") -> list[dict]:
    """Each declared pin against the pinned repository's tags (github, through gh)."""
    out = []
    for p in rt["pins"]:
        text = gh_json(f"repos/{p['repo']}/contents/{p['file']}", host, raw=True) or ""
        m = re.search(p["pattern"], text, re.M)
        tags = [t["name"] for t in gh_json(f"repos/{p['of']}/tags?per_page=100", host) or []]
        versions = sorted((t for t in tags if re.search(rt["tag_pattern"], t)), key=version_key, reverse=True)
        row = {"name": p.get("name") or f"{p['repo']} -> {p['of']}", "repo": p["repo"], "of": p["of"],
               "file": p["file"], "pinned": m.group(1) if m else "", "latest": versions[0] if versions else ""}
        row["behind"] = behind(row["pinned"], tags, rt["tag_pattern"]) if row["pinned"] else None
        row["state"] = "unread" if not row["pinned"] else "late" if row["behind"] else "current"
        out.append(row)
    return out


def held_prs(out_dir: Path) -> dict:
    """{repo (lower case): pull requests the tower sorted as waiting for a gesture}, from the tower's last run."""
    try:
        rows = json.loads((out_dir / "tower.json").read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        return {}
    held: dict = {}
    for r in rows:
        if r.get("cat") == "hold":
            held[r["repo"].lower()] = held.get(r["repo"].lower(), 0) + 1
    return held


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("release_train", {})}


def page(doc: dict) -> str:
    tpl = (Path(__file__).parent / "release_train_page.html").read_text(encoding="utf-8")
    data = json.dumps(doc, ensure_ascii=False).replace("<", "\\u003c")
    return tpl.replace("__TITLE__", html.escape(doc["title"])).replace("__DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    rt, out = settings(cfg), Path(args.out)
    held = held_prs(out)

    wagons, sources, untagged = [], [], 0
    for src in cfg["sources"]:
        if src["type"] == "git":
            continue
        got, bare, err = {"github": github, "forgejo": forgejo, "gitlab": gitlab}[src["type"]](src, cfg, rt, held)
        for w in got:
            w["source"] = src["name"]
        wagons, untagged = wagons + got, untagged + bare
        sources.append({"name": src["name"], "type": src["type"], "count": len(got), "untagged": bare, "error": err})
    known = {w["repo"].lower() for w in wagons}
    for src in cfg["sources"]:
        if src["type"] == "git":
            got, bare, err = git_local(src, cfg, rt, held, known)
            for w in got:
                w["source"] = src["name"]
            wagons, untagged = wagons + got, untagged + bare
            sources.append({"name": src["name"], "type": "git", "count": len(got), "untagged": bare, "error": err})

    order = {k: i for i, (k, _) in enumerate(STATES)}
    wagons.sort(key=lambda w: (order[w["state"]], -(w["since"] or 0), w["repo"].lower()))
    gh_host = next((s.get("host", "") for s in cfg["sources"] if s["type"] == "github"), "")
    doc = {"at": NOW.isoformat(timespec="minutes"), "title": rt.get("title", "Train de release"),
           "settings": {k: rt[k] for k in ("active_days", "lapsed_days", "tag_pattern")}, "states": STATES,
           "sources": sources, "untagged": untagged, "wagons": wagons, "pins": pins(rt, gh_host)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "release_train.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "release_train.html").write_text(page(doc), encoding="utf-8")
    for key, label in STATES:
        n = sum(w["state"] == key for w in wagons)
        if n:
            print(f"{n:4}  {label}")
    print(f"{untagged:4}  sans tag de version (hors du train)")
    for p in doc["pins"]:
        print(f"pin {p['name']}: {p['pinned'] or '?'} / {p['latest'] or '?'}"
              + (f" -- {p['behind']} tag(s) de retard" if p["behind"] else ""))
    for s in sources:
        print(f"source {s['name']} ({s['type']}): {s['count']}" + (f" -- {s['error']}" if s["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
