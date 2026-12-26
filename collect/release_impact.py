"""Which projects does a release really touch?

Usage:  python release_impact.py [--config config.json] [--range A..B | --all-tags] [--json]

A provider (a tool many projects call) keeps one locked contract file per command output or format. A release
touches a consumer only where a contract the consumer reads has changed. This crosses the two, reading git only:
no fetch, no write, no model. Everything is in the config's `release_impact` key:

  provider:  {path, contracts (folder of the locked contracts), command (the word consumers type), cli_dir (sub-folder
             holding one file per subcommand, default "cli"), ref (default origin/HEAD)}
  consumers: [{name, path, ref (default origin/HEAD), reads (optional explicit list of subcommands; else found by
             searching the consumer's tracked files for "<command> <subcommand>")}]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def git(path: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.stdout


def changed_contracts(prov: dict, a: str, b: str) -> dict:
    """{'cli': {subcommand: status}, 'other': {name: status}}; status M changed, A new, D removed, R renamed."""
    folder, cli = prov["contracts"].rstrip("/"), prov.get("cli_dir", "cli")
    out = {"cli": {}, "other": {}}
    for line in git(prov["path"], "diff", "--name-status", "--end-of-options", a, b, "--", folder).splitlines():
        status, *paths = line.split("\t")
        rel = paths[-1][len(folder) + 1:]
        name = rel.rsplit(".", 1)[0]
        if name.startswith(cli + "/"):
            out["cli"][name[len(cli) + 1:]] = status[0]
        else:
            out["other"][name] = status[0]
    return out


def known_subcommands(prov: dict, ref: str) -> set[str]:
    folder = prov["contracts"].rstrip("/") + "/" + prov.get("cli_dir", "cli")
    return {Path(p).stem for p in git(prov["path"], "ls-tree", "-r", "--name-only", ref, folder).splitlines()}


def reads(cons: dict, command: str, known: set[str]) -> dict:
    """{subcommand: number of places it is called}. An explicit `reads` list wins over the search."""
    if cons.get("reads"):
        return {c: 0 for c in cons["reads"]}
    ref = cons.get("ref", "origin/HEAD")
    hits = git(cons["path"], "grep", "-hoE", rf"\b{re.escape(command)} [a-z][a-z-]+", ref, "--", ".")
    found: dict = {}
    for h in hits.splitlines():
        sub = h.split()[1]
        if sub in known:   # a word after the command that is not a subcommand is prose
            found[sub] = found.get(sub, 0) + 1
    return found


def impact(cfg: dict, a: str, b: str) -> dict:
    prov = cfg["provider"]
    ch = changed_contracts(prov, a, b)
    known = known_subcommands(prov, b) | set(ch["cli"])
    rows = []
    for cons in cfg["consumers"]:
        if not Path(cons["path"]).exists():
            rows.append({"name": cons["name"], "missing": True})
            continue
        r = reads(cons, prov["command"], known)
        rows.append({"name": cons["name"], "reads": len(r), "declared": bool(cons.get("reads")),
                     "changed": sorted(c for c in r if ch["cli"].get(c) == "M"),
                     "removed": sorted(c for c in r if ch["cli"].get(c) in ("D", "R"))})
    total = len(git(prov["path"], "diff", "--name-only", "--end-of-options", a, b).splitlines())
    return {"range": f"{a}..{b}", "files": total, "contracts": ch, "consumers": rows}


def show(res: dict) -> None:
    ch = res["contracts"]
    by = lambda d, s: sorted(k for k, v in d.items() if v == s)
    print(f"\n{res['range']}  ({res['files']} fichiers changés)")
    print(f"  sorties de commande : {len(by(ch['cli'], 'M'))} changées {by(ch['cli'], 'M')}, "
          f"{len(by(ch['cli'], 'A'))} nouvelles, {len(by(ch['cli'], 'D'))} retirées {by(ch['cli'], 'D')}")
    print(f"  formats et états    : {len(by(ch['other'], 'M'))} changés {by(ch['other'], 'M')}, "
          f"{len(by(ch['other'], 'A'))} nouveaux")
    for r in res["consumers"]:
        if r.get("missing"):
            print(f"  ? {r['name']:22} dépôt introuvable sur cette machine")
        elif r["removed"] or r["changed"]:
            what = (["retirées : " + ", ".join(r["removed"])] if r["removed"] else []) + \
                   (["changées : " + ", ".join(r["changed"])] if r["changed"] else [])
            print(f"  ! {r['name']:22} lit {r['reads']:3} commandes, touché par {' ; '.join(what)}")
        elif r["reads"]:
            print(f"  = {r['name']:22} lit {r['reads']:3} commandes, aucune ne change")
        else:
            print(f"  . {r['name']:22} n'appelle pas la commande")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default=str(Path(__file__).parent.parent / "data" / "collect.json"))
    ap.add_argument("--range", help="A..B (default: the last tag to the provider's ref)")
    ap.add_argument("--all-tags", action="store_true", help="every pair of consecutive tags, then the last tag to ref")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))["release_impact"]
    prov = cfg["provider"]
    ref = prov.get("ref", "origin/HEAD")
    tags = [t for t in git(prov["path"], "tag", "--sort=creatordate").split() if not t.startswith("-")]   # never an option
    if args.range:
        pairs = [tuple(args.range.split(".."))]
    elif args.all_tags:
        pairs = list(zip(tags, tags[1:])) + [(tags[-1], ref)]
    else:
        pairs = [(tags[-1], ref)]
    results = [impact(cfg, a, b) for a, b in pairs]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        for r in results:
            show(r)
        print("\n  ! touché   = lit une commande dont la sortie change   . n'appelle pas la commande")
        print("  Les formats et états changés sont à regarder à la main : aucun consommateur ne déclare encore les lire.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
