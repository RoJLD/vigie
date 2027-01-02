"""Open doors: what can really be reached from outside, against what was declared to be.

Usage:  python doors.py [--config config.json] [--out out]

Two kinds of door, each read where it really is:

- the names a tunnel publishes on the internet, from the tunnel's own running configuration (a cluster's ConfigMap,
  with `kubectl get` only), not from the repository that describes it: a name can live on the cluster and in no file;
- the ports this machine opens wider than declared, from the reading another tool leaves (`hub.ports/v1`), if any.

What is expected is the owner's private list (`doors.expected`) and the inventory (inventory_state.py reads the same).
Each door gets one state: gap (open and it should not be), late (to look at), unknown (not read), ok (expected).
A source that did not answer is said unread: no door found there never reads as « nothing is open ».

The service behind a name is never kept: it is an address. No connection is made to any door. No model, no write
anywhere but --out (doors.json). Everything is under the optional `doors` key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import inventory_state as inventory

NOW = dt.datetime.now(dt.timezone.utc)
SCHEMA = "vigie.doors/v1"

DEFAULTS = {
    # the tunnel's running configuration: {"kubectl": "kubectl", "context": null, "namespace": "...",
    # "configmap": "...", "key": "config.yaml"}
    "tunnel": None,
    # the names that may be on the internet, each with the unit of the inventory it opens:
    # [{"host": "docs.example.org", "unit": "service:docs@cluster"}]; `keeps` may be given when no list says it
    "expected": [],
    # a file that says what each app keeps, {"apps": {"name": {"keeps": 1}}}: 1 ordinary, 2 personal, 3 the most private
    "levels": None,
    "private_level": 3,           # from this level on, never on the internet
    # the ports this machine opens, a hub's reading (hub.ports/v1)
    "ports": None,
    "ports_max_hours": 48,
    # what nothing here reads, in your words: [{"what": "the router", "why": "no reader"}]
    "unread": [],
    "timeout": 60,
}

STATES = [("gap", "À fermer ou à déclarer"), ("late", "À regarder"), ("unknown", "Non lu"), ("ok", "Attendue")]
WIDTH = {"local": 0, "vpn": 1, "lan": 2, "all": 3, "internet": 4}
SAID = {"local": "cette machine seulement", "vpn": "le VPN", "lan": "le réseau local", "internet": "internet"}


class Unreadable(ValueError):
    """The configuration is there, and this reader does not understand all of it: nothing of it is believed."""


def scalar(text: str) -> str:
    """A plain or quoted YAML scalar, its comment dropped. Anything richer is refused rather than guessed."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        m = re.fullmatch(r"""(['"])([^'"\\]*)\1\s*(?:#.*)?""", text)
        if not m:
            raise Unreadable("valeur entre guillemets non comprise")
        return m.group(2)
    if text[:1] in tuple("&*|>!{[%@`"):
        raise Unreadable("valeur non comprise")
    return re.sub(r"(?:^|\s)#.*$", "", text).strip()


def ingress_of(text: str) -> list[dict]:
    """The rules of a tunnel's configuration, [{"hostname": str | None, "closed": bool}], in their order.

    Python's standard library reads no YAML, so this takes the one shape such a file has (a block list under a
    top-level `ingress:`) and raises Unreadable on any other: a rule skipped in silence would hide an open door."""
    lines = [l for l in text.replace("\r\n", "\n").split("\n") if l.strip() and not l.lstrip().startswith("#")]
    if any("\t" in l[:len(l) - len(l.lstrip())] for l in lines):
        raise Unreadable("indentation non comprise")
    starts = [i for i, l in enumerate(lines) if re.match(r"""["']?ingress["']?\s*:""", l)]
    if len(starts) != 1 or not re.fullmatch(r"ingress\s*:\s*(#.*)?", lines[starts[0]]):
        raise Unreadable("pas de liste « ingress » lisible")
    raw: list[dict] = []
    dash = key_at = None
    for line in lines[starts[0] + 1:]:
        indent, body = len(line) - len(line.lstrip()), line.strip()
        if indent == 0 and not body.startswith("-"):
            break                                    # the next top-level key
        if dash is None:
            dash = indent
        if indent == dash and re.match(r"-\s+\S", body):
            rest = body[1:].lstrip()
            raw.append({})
            key_at = indent + len(body) - len(rest)
            indent, body = key_at, rest
        if not raw or indent < key_at:
            raise Unreadable("règle non comprise")
        if indent > key_at:
            continue                                 # inside a key of the rule (originRequest): no door there
        m = re.fullmatch(r"([A-Za-z]+)\s*:(?:\s+(.*))?", body)
        if not m:
            raise Unreadable("règle non comprise")
        if m.group(1) in raw[-1]:
            raise Unreadable("clé répétée dans une règle")
        raw[-1][m.group(1)] = scalar(m.group(2) or "") if m.group(1) in ("hostname", "service", "path") else ""
    if not raw or any(not r.get("service") for r in raw):
        raise Unreadable("règle sans service")
    return [{"hostname": (r.get("hostname") or "").lower().rstrip(".") or None,
             "closed": r["service"].startswith("http_status:")} for r in raw]


def read_tunnel(t: dict, timeout: int) -> tuple[list[dict] | None, str | None]:
    """(rules, None), or (None, why it was not read). `get` is the only verb this ever passes."""
    if not t.get("namespace") or not t.get("configmap"):
        return None, "réglage incomplet : il faut « namespace » et « configmap »"
    cmd = [t.get("kubectl") or "kubectl"] + (["--context", t["context"]] if t.get("context") else [])
    code, out = inventory.run(cmd + ["get", "configmap", t["configmap"], "-n", t["namespace"], "-o", "json",
                                     f"--request-timeout={timeout}s"], timeout=timeout + 10)
    if code:
        return None, "le cluster n'a pas donné la configuration du tunnel"
    try:
        text = (json.loads(out).get("data") or {}).get(t.get("key") or "config.yaml")
        if not isinstance(text, str):
            return None, "la configuration du tunnel n'a pas la clé attendue"
        return ingress_of(text), None
    except Unreadable as e:
        return None, f"configuration du tunnel non comprise : {e}"
    except (ValueError, AttributeError):
        return None, "réponse du cluster illisible"


def door(kind: str, name: str, state: str, why: str, unit: str | None = None, keeps: int | None = None) -> dict:
    return {"kind": kind, "name": name, "unit": unit, "keeps": keeps, "state": state, "why": why}


def level_of(unit: str | None, entry: dict, levels: dict) -> int | None:
    """What the app behind a door keeps: the higher of the owner's two words, None when neither says it."""
    app = levels.get(inventory.local(unit)) if unit and unit.startswith("app:") else None
    said = [v for v in (entry.get("keeps"), (app or {}).get("keeps")) if isinstance(v, int)]
    return max(said) if said else None


def tunnel_doors(rules: list[dict], s: dict, units: dict[str, dict] | None, levels: dict) -> list[dict]:
    """One door per published name, and one line per expected name that is no longer published."""
    expected = {str(e.get("host") or "").lower().rstrip("."): e for e in s["expected"] if e.get("host")}
    out, seen = [], set()
    for host in dict.fromkeys(r["hostname"] for r in rules if not r["closed"]):
        name = host or "*"
        seen.add(name)
        e = expected.get(name)
        unit = (e or {}).get("unit")
        keeps = level_of(unit, e or {}, levels)
        u = units.get(unit) if units is not None and unit else None
        if "*" in name:
            state, why = "gap", "ouvre tous les noms à la fois : chaque nom doit être nommé"
        elif e is None:
            state, why = "gap", "publiée sur internet, et absente de ta liste"
        elif keeps is not None and keeps >= s["private_level"]:
            state, why = "gap", f"garde des données de niveau {keeps}, qui ne vont jamais sur internet"
        elif not unit:
            state, why = "late", "attendue, mais ta liste ne dit pas quelle unité elle ouvre"
        elif units is None:
            state, why = "unknown", "attendue, mais l'inventaire n'a pas été lu"
        elif u is None:
            state, why = "gap", "l'unité qu'elle ouvre n'est pas dans l'inventaire"
        elif u.get("exposure") != "internet":
            state, why = "gap", f"l'inventaire dit son unité ouverte à : {SAID.get(u.get('exposure'), 'inconnu')}"
        else:
            state, why = "ok", "attendue, et déclarée ouverte à internet"
        out.append(door("internet", name, state, why, unit, keeps))
    for host, e in expected.items():
        if host not in seen:
            out.append(door("internet", host, "late", "attendue, mais le tunnel ne la publie pas", e.get("unit"),
                            level_of(e.get("unit"), e, levels)))
    return out


def port_doors(reading: dict, units: dict[str, dict], machine: str) -> list[dict]:
    """The declared apps of this machine that listen wider than their exposure says. `bound` is where a program
    listens, not who gets through (a firewall may close it): such a door is to look at, never said open."""
    out = []
    for r in reading.get("ports") or []:
        bound = r.get("bound")
        if bound in WIDTH and WIDTH[bound] <= WIDTH["vpn"]:
            continue
        for app in r.get("apps") or []:
            u = units.get(f"app:{app}@{machine}")
            said = (u or {}).get("exposure")
            if bound not in WIDTH:
                out.append(door("port", f"{app}, port {r.get('port')}", "unknown", "écoute d'une façon non comprise",
                                f"app:{app}@{machine}"))
            elif said not in WIDTH:
                out.append(door("port", f"{app}, port {r.get('port')}", "late",
                                "écoute au-delà de cette machine, et son exposition n'est pas déclarée",
                                f"app:{app}@{machine}"))
            elif WIDTH[said] < WIDTH["lan"]:
                out.append(door("port", f"{app}, port {r.get('port')}", "late",
                                f"écoute au-delà de ce qui est déclaré ({SAID[said]}) ; un pare-feu peut encore la fermer",
                                f"app:{app}@{machine}"))
    return out


def load(path: str | None) -> dict | None:
    try:
        value = json.loads(Path(path).expanduser().read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def hours_since(at: object, now: dt.datetime) -> float | None:
    try:
        t = dt.datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        return (now - (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc))).total_seconds() / 3600
    except ValueError:
        return None


def build(s: dict, inv: dict | None, machine: str, tunnel=read_tunnel, now: dt.datetime = NOW) -> dict:
    units = {u["id"]: u for u in inv.get("units") or [] if u.get("id")} if inv is not None else None
    doors, unread, read = [], [], []
    if inv is None:
        unread.append({"what": "L'inventaire", "why": "non lu : rien ne dit ce qui a le droit d'être ouvert"})
    levels = {}
    if s["levels"]:
        doc = load(s["levels"])
        if doc is None or not isinstance(doc.get("apps"), dict):
            unread.append({"what": "Le niveau des apps", "why": "fichier non lu : une app très privée ne serait pas reconnue"})
        else:
            levels = {k: v for k, v in doc["apps"].items() if isinstance(v, dict)}
    if s["tunnel"]:
        rules, why = tunnel(s["tunnel"], s["timeout"])
        if rules is None:
            unread.append({"what": "Le tunnel", "why": why})
        else:
            read.append("tunnel")
            doors += tunnel_doors(rules, s, units, levels)
    else:
        unread.append({"what": "Le tunnel", "why": "pas réglé (clé doors.tunnel)"})
    if s["ports"]:
        doc = load(s["ports"])
        age = hours_since(doc.get("at"), now) if doc else None
        if doc is None or doc.get("schema") != "hub.ports/v1" or not isinstance(doc.get("ports"), list):
            unread.append({"what": "Les ports de cette machine", "why": "relevé absent ou non compris"})
        elif age is None or age > s["ports_max_hours"]:
            unread.append({"what": "Les ports de cette machine", "why": "relevé trop vieux ou sans date"})
        elif units is not None:
            read.append("ports")
            doors += port_doors(doc, units, machine)
    unread += [{"what": str(u.get("what")), "why": str(u.get("why") or "")} for u in s["unread"] if u.get("what")]
    rank = {k: i for i, (k, _) in enumerate(STATES)}
    doors.sort(key=lambda d: (rank[d["state"]], d["kind"], d["name"]))
    return {"schema": SCHEMA, "at": now.isoformat(timespec="seconds"),
            "states": [{"id": i, "label": l} for i, l in STATES],
            "counts": {k: sum(d["state"] == k for d in doors) for k, _ in STATES},
            "read": read, "doors": doors, "unread": unread}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8")) if Path(args.config).exists() else {}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if cfg.get("doors"):
        s = {**DEFAULTS, **cfg["doors"]}
        si = {**inventory.DEFAULTS, **(cfg.get("inventory") or {})}
        machine = si["machine"] or os.environ.get("COMPUTERNAME") or os.uname().nodename
        doc = build(s, inventory.read_inventory(si), machine)
    else:
        doc = {"schema": SCHEMA, "at": NOW.isoformat(timespec="seconds"), "states": [], "counts": {}, "read": [],
               "doors": [], "unread": [], "missing": "rien de réglé : clé « doors » des réglages de la collecte"}
    (out / "doors.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("doors: " + (doc.get("missing") or ", ".join(f"{k} {v}" for k, v in doc["counts"].items())
                       + (f"; {len(doc['unread'])} source(s) unread" if doc["unread"] else "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
