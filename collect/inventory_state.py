"""Inventory state: for each unit an inventory declares, what should run against what runs.

Usage:  python inventory_state.py [--config config.json] [--out out]

The inventory is somebody else's file, kept private: a list of units (`id`, `on`, `kind`, `deployer`, `wanted`,
`exposure`, `via`, optionally `root`), given as a JSON file or as a command that prints it. This script holds no
unit, machine or service name: it joins that list with what can be read from this machine, and says the rest is
not read.

- a unit on this machine with a checkout (`root`): its head against its wanted branch, never fetching;
- a unit a cluster's ArgoCD deploys: its application's sync and health, with `kubectl get` only;
- a unit on another machine: that machine's own reading, when one was dropped in `readings_dir`; else « non lu »;
- what the cluster runs and the inventory does not name (undeclared), and the reverse (declared, absent).

Each unit gets one state: gap (broken or absent), late (behind what is wanted), unknown (not read), ok.
The exposure is carried as the inventory says it; this script never looks for an address and prints none.
No model, no write anywhere but --out (inventory.json). Everything tunable is under the optional `inventory` key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)
SCHEMA = "vigie.inventory/v1"

DEFAULTS = {
    # where the inventory comes from: a file, or a command that prints it ({"cmd": [...], "cwd": "..."})
    "file": None,
    "source": None,
    # this machine's name in the inventory's `on`; absent, the computer's name
    "machine": None,
    # a cluster's name in `on` and how to read it: {"on": "name", "kubectl": "kubectl", "context": null}
    "cluster": None,
    # a folder where other machines' readings are dropped, one <machine>.json each (this script's own output there)
    "readings_dir": None,
    "reading_max_hours": 48,      # another machine's reading older than this cannot say what runs
    "fetch_stale_hours": 24,      # a checkout not fetched for longer cannot say how late it is
    "timeout": 60,
}

STATES = [("gap", "Manque"), ("late", "En retard"), ("unknown", "Non lu"), ("ok", "En ordre")]
EXPOSURES = ["internet", "vpn", "lan", "local", "unknown"]


def run(cmd: list[str], cwd: str | None = None, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def local(unit_id: str) -> str:
    """`service:wiki@cluster` -> `wiki`."""
    return unit_id.split(":", 1)[-1].split("@", 1)[0]


def running(state: str, why: str, **more) -> dict:
    return {"state": state, "why": why, **more}


def checkout_running(wanted: dict, branch: str | None, behind: int | None, fetched_hours: float | None,
                     stale_hours: int) -> dict:
    """A unit that is a checkout on this machine, against the branch the inventory wants."""
    ref = (wanted or {}).get("ref") or "main"
    if branch is None:
        return running("gap", "rien à l'endroit déclaré sur cette machine")
    if branch == "":
        return running("unknown", "installée sans dépôt git à cet endroit : sa version n'est pas lisible")
    if behind is None:
        return running("unknown", f"sa branche de référence ({ref}) n'est pas connue ici", branch=branch)
    if fetched_hours is None or fetched_hours > stale_hours:
        since = "jamais" if fetched_hours is None else f"il y a {fetched_hours:.0f} h"
        return running("unknown", f"dernier fetch {since} : le retard n'est pas sûr", branch=branch,
                       behind=behind)
    if behind > 0:
        return running("late", f"{behind} commit(s) fusionné(s) sur {ref} et pas encore tirés ici", branch=branch,
                       behind=behind)
    return running("ok", f"à jour avec {ref}", branch=branch, behind=0)


def argo_running(app: dict | None) -> dict:
    """A unit ArgoCD deploys, from its application's status."""
    if app is None:
        return running("gap", "déclaré, mais absent du cluster")
    st = app.get("status") or {}
    sync = (st.get("sync") or {}).get("status") or "Unknown"
    health = (st.get("health") or {}).get("status") or "Unknown"
    rev = ((st.get("sync") or {}).get("revision") or "")[:10] or None
    if health in ("Degraded", "Missing"):
        return running("gap", f"santé {health}, synchronisation {sync}", revision=rev, sync=sync, health=health)
    if sync == "OutOfSync":
        return running("late", f"pas synchronisé avec son dépôt (santé {health})", revision=rev, sync=sync,
                       health=health)
    if sync == "Synced" and health == "Healthy":
        return running("ok", "synchronisé et en bonne santé", revision=rev, sync=sync, health=health)
    return running("unknown", f"synchronisation {sync}, santé {health}", revision=rev, sync=sync, health=health)


def foreign_running(reading: dict | None, unit_id: str, max_hours: int, now: dt.datetime = NOW) -> dict:
    """A unit on another machine, from that machine's own reading."""
    if reading is None:
        return running("unknown", "aucun relevé de cette machine")
    try:
        age = (now - dt.datetime.fromisoformat(str(reading.get("at")).replace("Z", "+00:00"))).total_seconds() / 3600
    except ValueError:
        return running("unknown", "relevé de cette machine sans date lisible")
    for u in reading.get("units") or []:
        if u.get("id") == unit_id and isinstance(u.get("running"), dict):
            if age > max_hours:
                return running("unknown", f"relevé de cette machine vieux de {age:.0f} h", last=u["running"].get("state"))
            return {**u["running"], "read_hours_ago": round(age, 1)}
    return running("unknown", "le relevé de cette machine ne nomme pas cette unité")


def undeclared(apps: dict[str, dict], units: list[dict], cluster_on: str) -> list[dict]:
    """What the cluster runs that the inventory does not name."""
    named = {local(u["id"]) for u in units if u.get("on") == cluster_on}
    return [{"name": n, "on": cluster_on, **argo_running(a)} for n, a in sorted(apps.items()) if n not in named]


def summarise(units: list[dict]) -> dict:
    by_state = {s: 0 for s, _ in STATES}
    by_exposure = {e: 0 for e in EXPOSURES}
    for u in units:
        by_state[u["running"]["state"]] = by_state.get(u["running"]["state"], 0) + 1
        by_exposure[u.get("exposure") or "unknown"] = by_exposure.get(u.get("exposure") or "unknown", 0) + 1
    exposed = [u for u in units if u.get("exposure") == "internet"]
    return {"units": len(units), "by_state": by_state, "by_exposure": by_exposure,
            "exposed_not_ok": sum(1 for u in exposed if u["running"]["state"] != "ok"),
            "by_machine": {m: sum(1 for u in units if u.get("on") == m) for m in sorted({u.get("on") for u in units})}}


def order(units: list[dict]) -> list[dict]:
    """The exposed first, then the worst state first."""
    rank = {s: i for i, (s, _) in enumerate(STATES)}
    exp = {e: i for i, e in enumerate(EXPOSURES)}
    return sorted(units, key=lambda u: (exp.get(u.get("exposure"), 9), rank.get(u["running"]["state"], 9), u["id"]))


def read_checkout(root: str, ref: str, timeout: int) -> tuple[str | None, int | None, float | None]:
    """(branch, commits behind, hours since the last fetch). branch None: no folder; "": a folder that is no checkout."""
    root = os.path.expanduser(root) if root else root
    if not root or not Path(root).is_dir():
        return None, None, None
    code, branch = run(["git", "-C", root, "rev-parse", "--abbrev-ref", "HEAD"], timeout=timeout)
    if code:
        return "", None, None
    code, count = run(["git", "-C", root, "rev-list", "--count", f"HEAD..origin/{ref}"], timeout=timeout)
    behind = int(count.strip()) if code == 0 and count.strip().isdigit() else None
    code, gitdir = run(["git", "-C", root, "rev-parse", "--git-common-dir"], timeout=timeout)
    fetch = Path(root, gitdir.strip(), "FETCH_HEAD") if code == 0 else None
    hours = (NOW.timestamp() - fetch.stat().st_mtime) / 3600 if fetch and fetch.exists() else None
    return branch.strip(), behind, hours


def read_argo(c: dict, timeout: int) -> dict[str, dict] | None:
    """The cluster's applications by name. `get` is the only verb this ever passes."""
    cmd = [c.get("kubectl") or "kubectl"] + (["--context", c["context"]] if c.get("context") else [])
    code, out = run(cmd + ["get", "applications.argoproj.io", "-A", "-o", "json", f"--request-timeout={timeout}s"],
                    timeout=timeout + 10)
    if code:
        return None
    try:
        return {a["metadata"]["name"]: a for a in json.loads(out).get("items") or []}
    except (ValueError, KeyError):
        return None


def read_inventory(s: dict) -> dict | None:
    try:
        if s.get("file"):
            return json.loads(Path(s["file"]).read_text(encoding="utf-8"))
        if s.get("source"):
            code, out = run(list(s["source"]["cmd"]), cwd=s["source"].get("cwd"), timeout=s["timeout"])
            return json.loads(out) if code == 0 else None
    except (OSError, ValueError, KeyError):
        return None
    return None


def build(inv: dict, s: dict, machine: str, argo: dict | None, foreign: dict[str, dict], checkout=read_checkout) -> dict:
    cluster_on = (s.get("cluster") or {}).get("on")
    units = []
    for u in inv.get("units") or []:
        unit = {k: u.get(k) for k in ("id", "name", "on", "kind", "deployer", "wanted", "exposure", "via", "stage")}
        if u.get("on") == machine and u.get("root"):
            ref = (u.get("wanted") or {}).get("ref") or "main"
            unit["running"] = checkout_running(u.get("wanted"), *checkout(u["root"], ref, s["timeout"]),
                                               s["fetch_stale_hours"])
        elif cluster_on and u.get("on") == cluster_on and u.get("deployer") == "argocd":
            unit["running"] = (running("unknown", "le cluster n'a pas répondu") if argo is None
                               else argo_running(argo.get(local(u["id"]))))
        elif u.get("on") == machine:
            unit["running"] = running("unknown", "rien de lisible ici pour cette unité (ni dépôt, ni outil de déploiement lu)")
        else:
            unit["running"] = foreign_running(foreign.get(u.get("on")), u["id"], s["reading_max_hours"])
        units.append(unit)
    units = order(units)
    return {"schema": SCHEMA, "at": NOW.isoformat(timespec="seconds"), "machine": machine,
            "inventory": {"schema": inv.get("schema"), "at": inv.get("at"), "problems": inv.get("problems") or []},
            "states": [{"id": i, "label": l} for i, l in STATES], "counts": summarise(units), "units": units,
            "undeclared": undeclared(argo, units, cluster_on) if (argo is not None and cluster_on) else [],
            "unread": inv.get("unread") or []}


def read_foreign(folder: str | None, machine: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in sorted(Path(folder).glob("*.json")) if folder and Path(folder).is_dir() else []:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if doc.get("schema") == SCHEMA and doc.get("machine") and doc["machine"] != machine:
            # a machine speaks for its own units only
            doc["units"] = [u for u in doc.get("units") or [] if u.get("on") == doc["machine"]]
            out[doc["machine"]] = doc
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8")) if Path(args.config).exists() else {}
    s = {**DEFAULTS, **(cfg.get("inventory") or {})}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    machine = s["machine"] or os.environ.get("COMPUTERNAME") or os.uname().nodename
    inv = read_inventory(s)
    if inv is None:
        doc = {"schema": SCHEMA, "at": NOW.isoformat(timespec="seconds"), "machine": machine, "units": [],
               "counts": summarise([]), "undeclared": [], "unread": [],
               "missing": "aucun inventaire : réglez inventory.file ou inventory.source"}
    else:
        argo = read_argo(s["cluster"], s["timeout"]) if s.get("cluster") else None
        doc = build(inv, s, machine, argo, read_foreign(s.get("readings_dir"), machine))
    (out / "inventory.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    c = doc["counts"]
    print(f"inventory: {c['units']} unit(s); " + ", ".join(f"{k} {v}" for k, v in c["by_state"].items())
          + (f"; {len(doc['undeclared'])} undeclared" if doc.get("undeclared") else "")
          + (f"; {doc['missing']}" if doc.get("missing") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
