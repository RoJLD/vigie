"""Dependencies between projects: every link that can be read, its kind, and whether it holds anybody back.

Usage:  python dependencies.py [--config config.json] [--out out]

One reading (dependencies.json): a node per project, a link per dependency, from the provider to who depends on it.
Each link says its kind, its state, where it was read and when. No fetch, no write outside --out, no model.

Sources, each optional, under the settings' `dependencies` key unless said:
- `release_impact` (its own key): the commands of a provider each consumer calls, and whether the release to come
  changes them (release_impact.py, git only). The only link here that can make a project WAIT.
- `pins`: a version a repository copies from a provider, read in one file of each repository of the `github` sources
  through the gh CLI (`[{provider, name, file, path, latest_file | latest_tag}]`). A late copy drifts, it blocks nobody.
- `map`: a command that prints a map of parts and their live links as JSON (`{cmd, cwd, types, state}`): its
  `nodes[] {id, label}` and `links[] {source, target, type, state, label}` are taken as they are, never recomputed.
- `registry`: a command that prints `{projects: [{name, repos: [...]}]}` (`{cmd, cwd, pair_suffix}`): two repositories
  of one project whose names differ by the suffix are a pair that must move together.
- `aliases`: `{"another name": "the project's name"}`, when a map and a code host name one project differently.
- `links`: what a person declares because no file says it (`[{from, to, why, kind}]`), with its own date in `why`.
What was not read is listed in `unread`: a link nobody read is not a link that does not exist.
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

import release_impact

NOW = dt.datetime.now(dt.timezone.utc)

KINDS = [("calls", "Appelle ses commandes"), ("live", "Dépend en direct"), ("pair", "Copie publique d'un dépôt privé"),
         ("contract", "Lié par contrat"), ("pin", "Copie une version"), ("declared", "Déclaré à la main")]
# waits: held by the provider's next release. together: must change with it. drift: an old copy, nobody is held.
STATES = [("waits", "Attend la release"), ("together", "Bouge ensemble"), ("drift", "Copie en retard"),
          ("free", "Rien ne retient"), ("unknown", "Non lu")]


def run(cmd: list[str], cwd: str | None = None, timeout: int = 300) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd,
                           timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, type(e).__name__
    return p.returncode, p.stdout


# ---------------------------------------------------------------- rules (no network: test_dependencies.py)

ALIASES: dict[str, str] = {}     # {another name of a project: its name}, from the settings' `dependencies.aliases`


def key(name: str) -> str:
    """One node per project whatever names it: `Owner/App`, `app:hub/app` and `App` are the same node, and so is
    a name the settings declare as another name of it."""
    k = re.split(r"[/:]", str(name).strip())[-1].lower()
    return ALIASES.get(k, k)


def version(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(text))[:4])


def dig(doc, path: str):
    """`a.b` in a parsed JSON document; None when it is not there."""
    for part in path.split("."):
        if not isinstance(doc, dict) or part not in doc:
            return None
        doc = doc[part]
    return doc


def link(src: str, dst: str, kind: str, state: str, detail: str, source: str, at: str, weight: int = 1) -> dict:
    return {"from": key(src), "to": key(dst), "kind": kind, "state": state, "detail": detail, "source": source,
            "at": at, "weight": weight, "names": [str(src), str(dst)]}


def from_impact(provider: str, res: dict, at: str) -> list[dict]:
    """A consumer waits only where a command it calls changes or goes; one that calls nothing has no link."""
    out = []
    for r in res["consumers"]:
        if r.get("missing") or not r.get("reads"):
            continue
        hit = (["retirées : " + ", ".join(r["removed"])] if r.get("removed") else []) + \
              (["changent : " + ", ".join(r["changed"])] if r.get("changed") else [])
        out.append(link(provider, r["name"], "calls", "waits" if hit else "free",
                        f"{r['reads']} commandes appelées" + (" ; " + " ; ".join(hit) if hit else
                                                             f", aucune ne change sur {res['range']}"),
                        "release_impact", at, r["reads"]))
    return out


def from_pins(pin: dict, found: dict, latest: str, at: str) -> list[dict]:
    """`found`: {repository: the version it copies}. Late against `latest` is drift; no `latest` read is unknown."""
    out = []
    for repo, copied in sorted(found.items()):
        if key(repo) == key(pin["provider"]):
            continue
        state = "unknown" if not latest else "drift" if version(copied) < version(latest) else "free"
        out.append(link(pin["provider"], repo, "pin", state,
                        f"{pin.get('name', 'version')} {copied}" + (f", la dernière est {latest}" if latest else
                                                                    ", dernière version non lue"),
                        pin["file"], at))
    return out


def from_map(doc: dict, types: list[str], state: str, at: str) -> list[dict]:
    """The links of a map somebody else computes: kept for the types asked, in the state asked. A map draws the one
    who depends first (`source` uses `target`); here a link goes from the provider to who depends on it."""
    label = {n.get("id"): n.get("label") or n.get("id") for n in doc.get("nodes") or [] if isinstance(n, dict)}
    out = []
    for x in doc.get("links") or []:
        if not isinstance(x, dict) or x.get("type") not in types or x.get("state") != state:
            continue
        kind = "contract" if x["type"] == "bus" else "live"
        a, b = (x["source"], x["target"]) if x["type"] == "bus" else (x["target"], x["source"])
        row = link(a, b, kind, "together" if kind == "live" else "free", x.get("label") or x["type"],
                   "carte : " + x["type"], str(doc.get("generated") or at))
        row["names"] = [str(label.get(a, a)), str(label.get(b, b))]
        out.append(row)
    return out


def from_registry(doc: dict, suffix: str, at: str) -> list[dict]:
    out = []
    for p in doc.get("projects") or []:
        repos = [str(r) for r in (p.get("repos") or []) if isinstance(r, str)]
        for r in repos:
            if suffix and r.endswith(suffix) and r[: -len(suffix)] in repos:
                out.append(link(r[: -len(suffix)], r, "pair", "together", "la copie publique suit le dépôt privé",
                                "registre", at))
    return out


def from_declared(rows: list, at: str) -> list[dict]:
    out = []
    for x in rows:
        if isinstance(x, dict) and x.get("from") and x.get("to"):
            together = x.get("kind") == "together" or "ensemble" in str(x.get("why", "")).lower()
            out.append(link(x["from"], x["to"], "declared", "together" if together else "unknown",
                            str(x.get("why", "")), "réglages", at))
    return out


def assemble(links: list[dict], extra_nodes: list[str], now: dt.datetime = NOW, **more) -> dict:
    """Nodes, links and counts. A measured link wins over a declared one between the same two projects; the worst
    state of a node's incoming links is what holds it."""
    measured = {(x["from"], x["to"]) for x in links if x["kind"] != "declared"}
    kept, seen = [], set()
    for x in links:
        if x["from"] == x["to"] or (x["kind"] == "declared" and (x["from"], x["to"]) in measured):
            continue
        ident = (x["from"], x["to"], x["kind"], x["source"])
        if ident not in seen:
            seen.add(ident)
            kept.append(x)
    order = {k: i for i, (k, _) in enumerate(STATES)}
    names: dict[str, str] = {key(n): n.split("/")[-1] for n in extra_nodes}
    for x in kept:
        for side, name in zip(("from", "to"), x.pop("names")):
            names.setdefault(x[side], name.split("/")[-1])
    nodes = []
    for k, label in names.items():
        needs = [x for x in kept if x["to"] == k]
        feeds = [x for x in kept if x["from"] == k]
        held = min((x["state"] for x in needs), key=lambda s: order[s], default="free")
        nodes.append({"id": k, "label": label, "needs": len(needs), "feeds": len(feeds),
                      "held": held if held in ("waits", "together", "drift") else "free" if needs else "none"})
    nodes.sort(key=lambda n: (-n["feeds"], -n["needs"], n["id"]))
    kept.sort(key=lambda x: (order[x["state"]], x["from"], x["to"]))
    return {"at": now.isoformat(timespec="minutes"), "kinds": KINDS, "states": STATES, "nodes": nodes, "links": kept,
            "counts": {"nodes": len(nodes), "links": len(kept), "alone": sum(not n["needs"] and not n["feeds"] for n in nodes),
                       **{k: sum(x["state"] == k for x in kept) for k, _ in STATES}}, **more}


# ---------------------------------------------------------------- reads

def read_json(cmd: list[str], cwd: str | None):
    code, out = run(cmd, cwd)
    if code:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def gh_api(path: str, host: str, *more: str) -> str | None:
    """One read through the gh CLI, on the host named: a repository's name is never asked of another host."""
    cmd = ["gh", "api", path, *more]
    if host:
        cmd[2:2] = ["--hostname", host]
    code, out = run(cmd, timeout=60)
    return None if code else out


def gh_file(repo: str, path: str, host: str = "") -> str | None:
    return gh_api(f"repos/{repo}/contents/{path}", host, "-H", "Accept: application/vnd.github.raw")


def repositories(out_dir: Path) -> list[tuple[str, str]]:
    """(repository, the name of its source) as the coverage map last listed them: no second listing."""
    try:
        rows = json.loads((out_dir / "coverage.json").read_text(encoding="utf-8"))["repos"]
        return [(r["repo"], r.get("source", "")) for r in rows]
    except (OSError, ValueError, KeyError):
        return []


def readable(repos: list[tuple[str, str]], sources: list[dict], host: str) -> list[str]:
    """The repositories a pin may be read in: those of a `github` source on the pin's own host. A repository another
    code host listed keeps its name to that host."""
    mine = {s.get("name") for s in sources if s.get("type") == "github" and (s.get("host") or "") == host}
    return [repo for repo, source in repos if source in mine]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    dep, out = cfg.get("dependencies") or {}, Path(args.out)
    ALIASES.update({str(a).lower(): str(b).lower() for a, b in (dep.get("aliases") or {}).items()})
    at = NOW.isoformat(timespec="minutes")
    links, unread, release = [], [], None
    repos = repositories(out)

    ri = cfg.get("release_impact")
    if ri:
        prov = ri["provider"]
        name = prov.get("name") or Path(prov["path"]).name
        tags = [t for t in release_impact.git(prov["path"], "tag", "--sort=creatordate").split()
                if not t.startswith("-")]
        if tags:
            res = release_impact.impact(ri, tags[-1], prov.get("ref", "origin/HEAD"))
            links += from_impact(name, res, at)
            release = {"provider": name, "range": res["range"], "files": res["files"],
                       "consumers": len(res["consumers"]),
                       "missing": [r["name"] for r in res["consumers"] if r.get("missing")]}
            unread += [f"{m} : dépôt absent de cette machine, ses appels à {name} ne sont pas lus" for m in release["missing"]]
        else:
            unread.append(f"{name} : aucun tag lisible, l'effet de sa prochaine release n'est pas calculé")
    else:
        unread.append("les appels de commandes entre projets : aucun fournisseur réglé (clé release_impact)")

    for pin in dep.get("pins") or []:
        host = pin.get("host", "")
        mine = readable(repos, cfg.get("sources") or [], host)
        if not mine:
            unread.append(f"{pin.get('name', pin['file'])} : aucun dépôt à lire sur cet hébergeur (lancer coverage.py "
                          "d'abord)")
            continue
        with ThreadPoolExecutor(8) as ex:
            texts = list(ex.map(lambda r: gh_file(r, pin["file"], host), mine))
        found = {}
        for repo, text in zip(mine, texts):
            try:
                value = dig(json.loads(text), pin["path"]) if text else None
            except ValueError:
                value = None
            if value:
                found[repo] = str(value)
        latest = ""
        if pin.get("latest_file"):
            latest = (gh_file(pin["provider"], pin["latest_file"], host) or "").strip()
        elif pin.get("latest_tag"):
            text = gh_api(f"repos/{pin['provider']}/tags?per_page=30", host, "--jq", ".[].name") or ""
            tags = [t for t in text.split() if re.fullmatch(pin["latest_tag"], t)]
            latest = max(tags, key=version, default="")
        links += from_pins(pin, found, latest, at)

    if dep.get("map"):
        doc = read_json(dep["map"]["cmd"], dep["map"].get("cwd"))
        if doc is None:
            unread.append("la carte des apps : sa commande n'a pas répondu")
        else:
            links += from_map(doc, dep["map"].get("types", ["uses", "bus"]), dep["map"].get("state", "today"), at)
    else:
        unread.append("les liens en direct entre apps et les contrats du bus : aucune carte réglée (clé dependencies.map)")
    if dep.get("registry"):
        doc = read_json(dep["registry"]["cmd"], dep["registry"].get("cwd"))
        if doc is None:
            unread.append("le registre des projets : sa commande n'a pas répondu")
        else:
            links += from_registry(doc, dep["registry"].get("pair_suffix", ""), at)
    links += from_declared(dep.get("links") or [], at)
    unread += ["les dépendances de code (paquets, images, modèles de CI partagés) ne sont pas lues",
               "seuls les dépôts des sources GitHub sont lus pour les versions copiées"]

    doc = assemble(links, [repo for repo, _ in repos], release=release, unread=unread)
    out.mkdir(parents=True, exist_ok=True)
    (out / "dependencies.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"dependencies: {doc['counts']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
