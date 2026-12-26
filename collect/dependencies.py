"""Dependencies between projects: who really waits on a provider's next release, and who can go on without it.

Usage:  python dependencies.py [--config config.json] [--out out]

A provider (a tool many projects call) changes between its last tag and its main branch. A consumer waits on that
release only where a command it calls changes its output: the others can move without it. This writes that picture
as a reading (dependencies.json): one node per project, one link per consumer, its weight the commands it calls, its
state what the coming release does to it. No fetch, no write outside --out, no model.

Source: release_impact.py (git only, the provider's locked contracts and the consumers' tracked files), under the
settings' `release_impact` key, plus the optional `dependencies.links`: links a person declares because no file says
them (`[{"from": "kit", "to": "an-app", "why": "installs it"}]`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import release_impact

NOW = dt.datetime.now(dt.timezone.utc)

STATES = [("removed", "Appelle une commande retirée"), ("changed", "Appelle une commande qui change"),
          ("safe", "Appelle le fournisseur, rien ne change pour lui"), ("none", "N'appelle pas le fournisseur"),
          ("missing", "Dépôt absent de cette machine")]


# ---------------------------------------------------------------- rules (no git: test_dependencies.py)

def state_of(row: dict) -> str:
    if row.get("missing"):
        return "missing"
    if row.get("removed"):
        return "removed"
    if row.get("changed"):
        return "changed"
    return "safe" if row.get("reads") else "none"


def reading(provider: str, res: dict | None, links: list[dict], now: dt.datetime = NOW, error: str = "") -> dict:
    """The reading from release_impact's result for the pending release; None when it could not be computed."""
    doc: dict = {"at": now.isoformat(timespec="minutes"), "states": STATES, "provider": provider, "error": error,
                 "links": [{"from": str(x.get("from", "")), "to": str(x.get("to", "")), "why": str(x.get("why", ""))}
                           for x in links if isinstance(x, dict) and x.get("from") and x.get("to")]}
    if res is None:
        return {**doc, "range": "", "files": 0, "contracts": {}, "consumers": [], "counts": {}}
    order = {k: i for i, (k, _) in enumerate(STATES)}
    rows = [{"name": r["name"], "state": state_of(r), "reads": r.get("reads", 0), "declared": bool(r.get("declared")),
             "changed": r.get("changed", []), "removed": r.get("removed", [])} for r in res["consumers"]]
    rows.sort(key=lambda r: (order[r["state"]], -r["reads"], r["name"].lower()))
    ch = res["contracts"]
    count = lambda d, s: sum(v == s for v in d.values())  # noqa: E731
    return {**doc, "range": res["range"], "files": res["files"],
            "contracts": {"cli_changed": count(ch["cli"], "M"), "cli_new": count(ch["cli"], "A"),
                          "cli_removed": count(ch["cli"], "D") + count(ch["cli"], "R"),
                          "other_changed": count(ch["other"], "M"), "other_new": count(ch["other"], "A")},
            "consumers": rows, "counts": {k: sum(r["state"] == k for r in rows) for k, _ in STATES}}


# ---------------------------------------------------------------- git

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    links = (cfg.get("dependencies") or {}).get("links", [])
    ri = cfg.get("release_impact")
    if not ri:
        doc = reading("", None, links, error="aucun fournisseur réglé : clé release_impact")
    else:
        prov = ri["provider"]
        name = prov.get("name") or Path(prov["path"]).name
        ref = prov.get("ref", "origin/HEAD")
        tags = [t for t in release_impact.git(prov["path"], "tag", "--sort=creatordate").split()
                if not t.startswith("-")]
        if not tags:
            doc = reading(name, None, links, error="le fournisseur n'a aucun tag, ou son dépôt n'est pas lisible")
        else:
            doc = reading(name, release_impact.impact(ri, tags[-1], ref), links)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "dependencies.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"dependencies: {doc['provider'] or '?'} {doc['range']}, {doc['counts']}" + (f"\n  {doc['error']}" if doc["error"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
