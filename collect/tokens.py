"""The tokens: where each one is deposited, since when, until when, and whether its last use was refused.

Usage:  python tokens.py [--config config.json] [--out out]

A code host gives a secret's name and the day it was set, never its value nor whether it still works. So a token copied
in part looks like a good one until something fails, and a job may even end green after a refusal it swallowed. This
puts three reads together:

- the secrets of each repository and of its environments, by name (GitHub, through the gh CLI);
- the last run of a job that uses each one, and whether its log holds a refusal (« 401 », « Bad credentials »...);
- the day each access ends, from a list kept by hand or by another tool (the Accès app's file), when one is named.

It never holds a value: none can be read. Of a log it keeps one answer, refused or not, never a line. Only reads, and
no write anywhere but --out (tokens.json). Everything tunable is under the optional `tokens` key; DEFAULTS is what an
absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "active_days": 90,      # a repository pushed longer ago is left out
    "ignore": [],           # owner/name, exact
    "soon_days": 14,        # an end this close is said
    "runs_read": 5,         # per workflow, the newest runs looked at for one that really used the secret
    "accesses": "",         # the accesses' list ({v: 1, accesses: [...]}); absent: no end is known
    "links": [],            # [{"repo": "owner/name", "environment": "prod", "secret": "NAME", "access": "an-id"}]
    "workers": 8,
}

# Worst first: the page's order.
STATES = [
    ("refused", "Refusé"),
    ("expired", "Terminé"),
    ("soon", "À renouveler"),
    ("failed", "En échec"),
    ("untried", "Pas encore essayé"),
    ("unknown", "Non lu"),
    ("ok", "Sans refus"),
]

REFUSAL = re.compile(
    r"invalid bearer token|bad credentials|invalid (x-)?api[ -]key|failed to authenticate|authentication[ _](failed|error)"
    r"|(token|credentials?) (has |have |is |are )?expired|\b401 unauthori[sz]ed|(http|error|status|code)[: ]{1,3}401\b"
    r"|permission denied \(publickey", re.I)
ECHOED = "\x1b[36;1m"       # the code host prints a step's own script in this colour: a text of it is not a refusal
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")


def parse(iso: str) -> dt.datetime:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))


# ---------------------------------------------------------------- rules (no network: test_tokens.py)

def uses(text: str, name: str) -> bool:
    return bool(re.search(r"secrets(\.|\[\s*['\"])" + re.escape(name) + r"(?![A-Za-z0-9_])", text, re.I))


def jobs_using(text: str, name: str) -> tuple[bool, list[str], list[str]]:
    """Read by pattern, not by parsing YAML (standard library only): whether every job may see the secret (it is named
    outside the jobs), the displayed names of the jobs that name it, and those of the jobs that do not."""
    head, found, body = text.partition("\njobs:")
    if not found:
        return uses(text, name), [], []
    lines = body.split("\n")[1:]
    indent = next((len(li) - len(li.lstrip()) for li in lines if li.strip() and not li.lstrip().startswith("#")), 2)
    blocks: list[tuple[str, list[str]]] = []
    for li in lines:
        m = re.match(r" {%d}([\w-]+):\s*(#.*)?$" % indent, li)
        if m:
            blocks.append((m[1], []))
        elif blocks:
            blocks[-1][1].append(li)
    with_it, without = [], []
    for key, block in blocks:
        shown = next((m[1].strip().strip("'\"") for li in block
                      if (m := re.match(r" {%d,%d}name:\s*(.+)$" % (indent + 1, indent + 4), li))), key)
        (with_it if uses("\n".join(block), name) else without).append(shown)
    return uses(head, name), with_it, without


def may_have_used(job: str, everywhere: bool, with_it: list[str], without: list[str]) -> bool:
    """A job that cannot be told (a name computed at run time) counts as one that used it."""
    base = job.split(" (")[0]
    if everywhere or job in with_it or base in with_it:
        return True
    return bool(with_it) and job not in without and base not in without


def refused(log: str) -> bool:
    return any(ECHOED not in li and REFUSAL.search(li) for li in log.split("\n"))


def judge(set_at: str, tried: dict | None, days: int | None, soon_days: int, used: bool, read: bool = True) -> tuple[str, str]:
    """The state of one deposited secret and its reason. A try older than the deposit says nothing of what is there now."""
    fresh = tried is not None and parse(tried["at"]) >= parse(set_at)
    if fresh and tried["refused"]:
        return "refused", "le journal du dernier essai dit qu'un accès a été refusé"
    if days is not None and days < 0:
        return "expired", "sa date de fin est passée"
    if days is not None and days <= soon_days:
        return "soon", "sa date de fin approche"
    if not read:
        return "unknown", "les workflows ou leurs exécutions n'ont pas pu être lus"
    if not used:
        return "untried", "aucun workflow de la branche principale ne le nomme"
    if not fresh:
        return "untried", "aucun essai vu depuis son dépôt"
    if tried["refused"] is None:
        return "unknown", "le journal du dernier essai n'a pas pu être lu"
    if tried["conclusion"] != "success":
        return "failed", "le dernier essai a échoué, sans refus d'accès dans son journal"
    return "ok", "le dernier essai a réussi, sans refus d'accès dans son journal"


def page_of(url) -> str:
    """A plain https page, or nothing: a token could travel in the rest of an address."""
    return url if isinstance(url, str) and re.fullmatch(r"https://[^\s?#@]+", url) else ""


def accesses_of(doc, today: dt.date, soon_days: int) -> tuple[list[dict], str]:
    """The accesses' list cut down to what a row shows. What each is for, its rights and its reach stay in the file:
    they are free texts. A name out of shape is refused without being repeated: it may be a value."""
    if not isinstance(doc, dict) or doc.get("v") != 1 or not isinstance(doc.get("accesses"), list):
        return [], "la liste des accès attend v: 1 et accesses"
    out = []
    for n, a in enumerate(doc["accesses"], 1):
        names = [a.get(k) for k in ("id", "service", "machine")] if isinstance(a, dict) else [None]
        if not all(isinstance(x, str) and NAME.match(x) for x in names):
            return [], f"accès n° {n} : id, service et machine en minuscules, chiffres et tirets"
        ends, days = a.get("ends"), None
        if ends not in (None, "never"):
            try:
                days = (dt.date.fromisoformat(ends) - today).days
            except (TypeError, ValueError):
                return [], f"accès n° {n} : ends attend un jour (AAAA-MM-JJ)"
        state = ("expired" if days is not None and days < 0 else "auto" if a.get("renews") is True else
                 "endless" if ends == "never" else "unknown" if days is None else "soon" if days <= soon_days else "ok")
        out.append({"id": names[0], "service": names[1], "machine": names[2], "ends": ends, "days": days,
                    "state": state, "renew": page_of(a.get("renew"))})
    order = ["expired", "soon", "unknown", "endless", "ok", "auto"]
    return sorted(out, key=lambda a: (order.index(a["state"]), 1e9 if a["days"] is None else a["days"], a["id"])), ""


def linked(secret: dict, links: list[dict]) -> str:
    for x in links:
        if (str(x.get("repo", "")).lower(), x.get("environment") or "", x.get("secret")) == (
                secret["repo"].lower(), secret["environment"], secret["name"]):
            return str(x.get("access", ""))
    return ""


def reading(found: list[dict], accesses: list[dict], unread: list[dict], errors: list[str], st: dict,
            now: dt.datetime = NOW) -> dict:
    by_id = {a["id"]: a for a in accesses}
    errors = list(errors)
    rows, holds = [], {}
    for s in found:
        wanted_id = linked(s, st["links"])
        access = by_id.get(wanted_id)
        if wanted_id and not access and accesses:
            errors.append(f"{s['name']} ({s['repo']}) : le lien nomme un accès absent de la liste")
        # an access that renews itself is not something to do before its day is past
        days = access["days"] if access and access["state"] != "auto" else None
        state, why = judge(s["set_at"], s["try"], days, st["soon_days"], s["used"], s.get("read", True))
        rows.append({**{k: s[k] for k in ("repo", "url", "environment", "name", "set_at", "try")}, "state": state, "why": why,
                     "access": access["id"] if access else "", "ends": access["ends"] if access else None,
                     "days": access["days"] if access else None, "renew": access["renew"] if access else ""})
        if access:
            holds[access["id"]] = holds.get(access["id"], 0) + 1
    rank = [k for k, _ in STATES]
    rows.sort(key=lambda r: (rank.index(r["state"]), r["repo"].lower(), r["environment"], r["name"]))
    return {"at": now.isoformat(timespec="minutes"), "states": STATES, "soon_days": st["soon_days"],
            "counts": {k: sum(r["state"] == k for r in rows) for k in rank},
            "accesses_set": bool(st["accesses"]), "secrets": rows,
            "accesses": [{**a, "deposits": holds.get(a["id"], 0)} for a in accesses], "unread": unread, "errors": errors}


# ---------------------------------------------------------------- reads

def gh(path: str, host: str = "", raw: bool = False) -> tuple[int, str]:
    cmd = ["gh", "api", *(["--hostname", host] if host else []), path]
    if raw:
        cmd += ["-H", "Accept: application/vnd.github.raw"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return p.returncode, p.stdout


def gh_json(path: str, host: str = ""):
    code, out = gh(path, host)
    try:
        return None if code else json.loads(out)
    except ValueError:
        return None


def listed(path: str, key: str, host: str) -> list[dict] | None:
    """Every page of a list, or None as soon as one is not read: a part would read as the whole."""
    out: list[dict] = []
    for page in range(1, 11):
        doc = gh_json(f"{path}?per_page=100&page={page}", host)
        if not isinstance(doc, dict) or not isinstance(doc.get(key), list):
            return None
        out += doc[key]
        if len(doc[key]) < 100:
            break
    return out


def last_try(repo: str, name: str, flows: dict[str, str], host: str, runs_read: int, memo: dict) -> tuple[dict | None, bool]:
    """The newest job that used the secret, all workflows together, and whether everything needed was read."""
    best, whole = None, True
    for path, text in flows.items():
        everywhere, with_it, without = jobs_using(text, name)
        if path not in memo:
            doc = gh_json(f"repos/{repo}/actions/workflows/{Path(path).name}/runs?status=completed&per_page={runs_read}", host)
            memo[path] = doc.get("workflow_runs") if isinstance(doc, dict) else None
        if memo[path] is None:
            whole = False
            continue
        for r in memo[path]:
            if r["id"] not in memo:
                memo[r["id"]] = listed(f"repos/{repo}/actions/runs/{r['id']}/jobs", "jobs", host)
            if memo[r["id"]] is None:
                whole = False
                break
            ran = [j for j in memo[r["id"]] if j.get("conclusion") not in (None, "skipped", "cancelled") and j.get("steps")
                   and may_have_used(j.get("name") or "", everywhere, with_it, without)]
            if not ran:
                continue
            at = max(j["started_at"] for j in ran)
            if best is None or parse(at) > parse(best["at"]):
                best = {"at": at, "workflow": r.get("name") or Path(path).stem, "url": r.get("html_url") or "", "jobs": ran}
            break
    if best is None:
        return None, whole
    jobs, answers = best.pop("jobs"), []
    for j in jobs:
        if ("log", j["id"]) not in memo:
            code, log = gh(f"repos/{repo}/actions/jobs/{j['id']}/logs", host)
            memo["log", j["id"]] = None if code else refused(log)
        answers.append(memo["log", j["id"]])
    best["refused"] = True if True in answers else None if None in answers else False
    best["conclusion"] = "success" if all(j["conclusion"] == "success" for j in jobs) else "failure"
    return best, whole


def github_repo(info: dict, st: dict, host: str) -> tuple[list[dict], list[dict]]:
    repo, branch = info["nameWithOwner"], (info.get("defaultBranchRef") or {}).get("name") or "main"
    unread, found = [], []

    def take(path: str, environment: str) -> None:
        got = listed(path, "secrets", host)
        if got is None:
            unread.append({"what": repo + (f", environnement {environment}" if environment else ""),
                           "why": "la liste des secrets n'a pas pu être lue"})
        for s in got or []:
            found.append({"repo": repo, "url": info.get("url") or "", "environment": environment, "name": s["name"],
                          "set_at": s.get("updated_at") or s["created_at"], "try": None, "used": False})

    take(f"repos/{repo}/actions/secrets", "")
    environments = listed(f"repos/{repo}/environments", "environments", host)
    if environments is None:
        unread.append({"what": repo, "why": "ses environnements n'ont pas pu être lus"})
    for e in environments or []:
        take(f"repos/{repo}/environments/{quote(e['name'], safe='')}/secrets", e["name"])
    if not found:
        return found, unread
    flows: dict[str, str] = {}
    code, out = gh(f"repos/{repo}/contents/.github/workflows?ref={quote(branch, safe='')}", host)
    try:
        files = json.loads(out) if not code else []
    except ValueError:
        files = []
    # no such folder: the repository has no workflow, which is an answer
    whole = isinstance(files, list) and (not code or '"Not Found"' in out)
    for f in files if isinstance(files, list) else []:
        if f.get("type") == "file" and f["name"].endswith((".yml", ".yaml")):
            code, text = gh(f"repos/{repo}/contents/{quote(f['path'])}?ref={quote(branch, safe='')}", host, raw=True)
            if code:
                whole = False
            else:
                flows[f["path"]] = text.replace("\r\n", "\n")
    memo: dict = {}
    for s in found:
        mine = {p: t for p, t in flows.items() if uses(t, s["name"])}
        s["used"] = bool(mine)
        s["try"], read = last_try(repo, s["name"], mine, host, st["runs_read"], memo)
        s["read"] = whole and read
    return found, unread


def github(src: dict, st: dict) -> tuple[list[dict], list[dict]]:
    repos, unread = [], []
    host = src.get("host", "")
    for owner in src["owners"]:
        try:
            p = subprocess.run(["gh", "repo", "list", f"{host}/{owner}" if host else owner, "--limit", "1000", "--no-archived", "--json",
                                "nameWithOwner,pushedAt,defaultBranchRef,url"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120)
            repos += json.loads(p.stdout) if not p.returncode else []
            bad = p.returncode
        except (OSError, ValueError, subprocess.TimeoutExpired):
            bad = 1
        if bad:
            unread.append({"what": owner, "why": "gh n'a pas répondu (gh auth status ?)"})
    keep = [r for r in repos if r["nameWithOwner"] not in st["ignore"]
            and (NOW - parse(r["pushedAt"])).days <= st["active_days"]]
    with ThreadPoolExecutor(st["workers"]) as pool:
        got = list(pool.map(lambda r: github_repo(r, st, host), keep))
    return [s for g in got for s in g[0]], unread + [u for g in got for u in g[1]]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    st = {**DEFAULTS, **cfg.get("tokens", {})}
    found, unread, errors, accesses = [], [], [], []
    for src in cfg.get("sources", []):
        if src["type"] == "github":
            got, missing = github(src, st)
            found += got
            unread += missing
        elif src["type"] in ("forgejo", "gitlab"):
            unread.append({"what": src.get("name") or src["type"], "why": "les secrets de cet hébergeur ne sont pas encore lus"})
    if st["accesses"]:
        try:
            doc = json.loads(Path(st["accesses"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            errors.append("la liste des accès n'a pas pu être lue")
        else:
            accesses, wrong = accesses_of(doc, dt.date.today(), st["soon_days"])
            errors += [wrong] if wrong else []
    doc = reading(found, accesses, unread, errors, st)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tokens.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tokens: {len(doc['secrets'])} deposited, {doc['counts']['refused']} refused, {doc['counts']['expired']} ended, "
          f"{doc['counts']['soon']} ending; {len(accesses)} accesses, {len(unread)} not read" + "".join("\n  " + e for e in errors))
    return 0


if __name__ == "__main__":
    sys.exit(main())
