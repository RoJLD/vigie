"""Operations state: what is merged and not applied on this machine, and whether backups and alerts hold.

Usage:  python ops_state.py [--config config.json] [--out out]

Three areas, read from this machine only, each a list of lines with a state and a reason:
- deploy : the engine installed against its last tag and its pin, each checkout against its default branch, the
           scheduled tasks declared for this machine;
- backup : the sealed spool and where it goes, the vault's health, the apps' daily backups, the last drills;
- alerts : the alerts the engine holds open, per project, and whether the alerts pass reaches anybody.

It computes as little as it can: the engine (`brain`) already knows most of this, and this reads its own read-only
commands (update --check, schedule list, spool status, health vault, alerts --all --quick). Without the engine those
lines read « non lu ». It reads out/release_train.json for the pins. Nothing outside this machine is asked: a cluster,
another PC or a NAS is named under `unread` so that the page says what it leaves out.
No model, no write anywhere but --out (ops.json, ops.html). Everything tunable is under the optional `ops` key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    # the engine's command and the folder to run it from (its brain's checkout); None: the engine is not asked
    "brain": None,                # {"cmd": "brain", "cwd": "/path/to/its/checkout"}
    "timeout": 180,
    # checkouts to compare with their default branch; absent, those of the tower's `git` source
    "checkouts": None,            # [{"path", "name", "remote"}]
    "fetch_stale_hours": 24,      # a checkout not fetched for longer cannot say how late it is
    # where the hub writes the apps' daily backups: <dir>/<app>/<yyyy-mm-dd>/
    "backup_dirs": [],
    "backup_max_days": 2,         # an app's newest backup older than this is late
    # drills recorded as dated folders in a repository: {checkout, ref, path, kinds: {word in the name: label}}
    "drills": None,
    "drill_max_days": 90,
    "alerts_shown": 12,
    # a Kubernetes cluster read with `kubectl get` and `kubectl top` only, never anything that writes:
    # {"kubectl": "kubectl", "context": null, "name": "the cluster's name on the page",
    #  "repo_checkout": a checkout of the repository ArgoCD follows, to count the commits it lags, "repo_ref"}
    "cluster": None,
    "node_busy_pct": 70,          # a node above this share of CPU or memory is named as loaded
    # [{area, name, note}]: what this machine cannot read (a cluster, another PC, a NAS)
    "unread": [],
    # which control of the security matrix a line gives evidence for (shown beside it)
    "controls": {},  # {"checkout": "an id of your matrix", ...}
}

AREAS = [("deploy", "Fusionné, mais appliqué ici ?"), ("backup", "Sauvegardes et reprise"), ("alerts", "Alertes")]
# The order is the sorting rule inside an area.
STATES = [("gap", "Manque"), ("late", "En retard"), ("unknown", "Non lu"), ("ok", "En ordre")]


def run(cmd: list[str], cwd: str | None = None, timeout: int = 180) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd,
                           timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"{type(e).__name__}"
    return p.returncode, p.stdout


def age_days(iso: str) -> float:
    d = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return round((NOW - d).total_seconds() / 86400, 1)


def fr(n: float) -> str:
    return str(n).replace(".", ",")


def line(area: str, kind: str, name: str, state: str, why: str, **more) -> dict:
    return {"area": area, "kind": kind, "name": name, "state": state, "why": why, **more}


# ---------------------------------------------------------------- rules (no command run: test_ops_state.py)

def engine_lines(plan: dict | None, pins: list[dict]) -> list[dict]:
    """The engine installed here against its last tag, then against each pin of it the release train read."""
    if not plan:
        return [line("deploy", "engine", "Moteur installé", "unknown", "le moteur n'a pas répondu à update --check")]
    installed, latest = plan.get("installed") or "", (plan.get("latest") or "").lstrip("v")
    out = [line("deploy", "engine", "Moteur installé", "ok" if installed == latest else "late",
                f"{installed} installé, {latest} est le dernier tag" if installed != latest
                else f"{installed}, le dernier tag", installed=installed, latest=latest)]
    for p in pins:
        pinned = (p.get("pinned") or "").lstrip("v")
        if pinned:
            out.append(line("deploy", "engine", f"Épinglage : {p.get('name') or p['repo']}",
                            "ok" if pinned == installed else "late",
                            f"épinglé à {pinned}, installé {installed}" if pinned != installed
                            else f"épinglé et installé à {pinned}"))
    return out


def checkout_line(name: str, branch: str, default: str, behind: int, oldest: str, dirty: int, fetched_hours: float | None,
                  stale_hours: int) -> dict:
    """One checkout against its default branch as last fetched."""
    extra = {"branch": branch, "behind": behind, "dirty": dirty, "fetched_hours": fetched_hours}
    if fetched_hours is None or fetched_hours > stale_hours:
        return line("deploy", "checkout", name, "unknown",
                    "jamais récupéré" if fetched_hours is None else
                    f"dernière récupération il y a {fr(round(fetched_hours / 24, 1))} j : son retard réel n'est pas connu",
                    **extra)
    on = default.split("/", 1)[-1]
    if branch != on:
        return line("deploy", "checkout", name, "unknown",
                    f"sur la branche {branch or '(détachée)'}, pas sur {on} : ce qui tourne d'ici n'est pas {on}", **extra)
    if behind:
        wait = f", le plus ancien fusionné il y a {fr(age_days(oldest))} j" if oldest else ""
        return line("deploy", "checkout", name, "late", f"{behind} commit(s) fusionné(s) et pas encore tirés ici{wait}"
                    + (f" ; {dirty} fichier(s) modifié(s) sur place" if dirty else ""), **extra)
    return line("deploy", "checkout", name, "ok", f"à jour avec {on}"
                + (f" ; {dirty} fichier(s) modifié(s) sur place" if dirty else ""), **extra)


SCHEDULE = re.compile(r"^(\S+) \(([^)]*)\): (.*?), (.*?): (installed \S+|not for this machine|not installed.*)$")


def schedule_lines(text: str) -> tuple[list[dict], dict | None]:
    """(a line per schedule declared, the alerts pass's own line) from `brain schedule list`."""
    out, current, alerts_pass = [], None, None
    for raw in text.splitlines():
        m = SCHEDULE.match(raw)
        if m:
            name, project, command, when, where = m.groups()
            here = where.startswith("installed")
            current = line("deploy", "schedule", name,
                           "ok" if here else "unknown" if where.startswith("not for") else "gap",
                           f"{when} ; " + ("installée sur cette machine" if here else "pas pour cette machine"
                                           if where.startswith("not for") else "déclarée pour cette machine, pas installée"),
                           command=command, project=project)
            out.append(current)
        elif current and raw.startswith("  ") and "last run" in raw:
            m2 = re.search(r"last run (\S+?)(?:\.\d+)?Z", raw)
            if m2 and current["state"] == "ok":
                current["last_run_days"] = age_days(m2.group(1) + "Z")
            if "disabled" in raw.split("last run")[0] and current["state"] == "ok":
                current["state"], current["why"] = "gap", current["why"] + " ; désactivée"
        elif raw.startswith("alerts pass:"):
            silent = "nothing sent" in raw
            alerts_pass = line("alerts", "alerts_pass", "Passe d'alertes", "gap" if silent else "ok",
                               "elle tourne, mais n'envoie rien à personne : aucun canal de notification n'est réglé"
                               if silent else "elle tourne et un canal de notification est réglé")
    return out, alerts_pass


def spool_lines(text: str) -> list[dict]:
    """The sealed spool: is there a remote, and when did it last leave the machine."""
    if "remote:" not in text:
        return [line("backup", "spool", "Copie scellée hors de la machine", "unknown", "le moteur n'a pas répondu")]
    remote = re.search(r"^remote: (.*)$", text, re.M).group(1)
    last = re.search(r"^last push: (.*)$", text, re.M)
    stores = re.search(r"^stores: ([^;]*)", text, re.M)
    never = bool(last) and last.group(1).startswith("never")
    if remote.startswith("none"):
        return [line("backup", "spool", "Copie scellée hors de la machine", "gap",
                     "aucune destination réglée : rien ne quitte cette machine"
                     + (f" ({stores.group(1).strip()})" if stores else ""))]
    return [line("backup", "spool", "Copie scellée hors de la machine", "gap" if never else "ok",
                 "destination réglée, jamais poussée" if never else f"dernière poussée : {last.group(1) if last else '?'}")]


def vault_lines(text: str) -> list[dict]:
    """The vault's health: its verdict, and each warning as its own line."""
    out = []
    for raw in text.splitlines():
        m = re.match(r"^vault (FAIL|OK|ok|warning)[: ]\s*(.*)$", raw)
        if not m:
            continue
        word, rest = m.group(1), m.group(2)
        rest = re.sub(r"\s*\(brain [^)]*\)", "", rest)[:220]      # the fix is the owner's: the command is not repeated
        if word == "warning":
            out.append(line("backup", "vault", "Coffre : avertissement", "late", rest))
        else:
            out.append(line("backup", "vault", "Coffre des secrets", "gap" if word == "FAIL" else "ok", rest or "en ordre"))
    return out or [line("backup", "vault", "Coffre des secrets", "unknown", "le moteur n'a pas répondu")]


def backup_lines(apps: dict | None, max_days: int) -> list[dict]:
    """`apps` is {app: newest day folder 'yyyy-mm-dd'}, or None when no backup folder exists on this machine."""
    if apps is None:
        return [line("backup", "app_backup", "Sauvegardes quotidiennes des apps", "unknown",
                     "aucun dossier de sauvegarde sur cette machine : elles se font sur une autre, non lue d'ici")]
    out = []
    for app, day in sorted(apps.items()):
        days = age_days(day + "T00:00:00+00:00") if day else None
        out.append(line("backup", "app_backup", f"Sauvegarde de {app}",
                        "gap" if days is None else "late" if days > max_days else "ok",
                        "aucune sauvegarde" if days is None else f"la plus récente date du {day}", age=days))
    return out


def drill_lines(folders: list[str], kinds: dict, max_days: int) -> list[dict]:
    """The newest dated folder per kind of drill ('2026-12-11-restore-drill'), or a gap when none exists."""
    out = []
    for word, label in kinds.items():
        dated = sorted(f[:10] for f in folders if word in f and re.match(r"\d{4}-\d{2}-\d{2}", f))
        if not dated:
            out.append(line("backup", "drill", label, "gap", "jamais joué"))
            continue
        days = age_days(dated[-1] + "T00:00:00+00:00")
        out.append(line("backup", "drill", label, "late" if days > max_days else "ok",
                        f"joué le {dated[-1]}, il y a {fr(days)} j" + (f" ; à rejouer tous les {max_days} j" if days > max_days else ""),
                        age=days))
    return out


def alert_lines(doc: dict | None, shown: int) -> tuple[list[dict], list[dict]]:
    """(a line per project with open alerts, the gravest and oldest alerts) from `brain alerts --all --quick --json`."""
    if not doc:
        return [line("alerts", "alerts", "Alertes ouvertes", "unknown", "le moteur n'a pas répondu")], []
    rank = {"critical": 0, "error": 1, "warn": 2, "info": 3}
    lines, every = [], []
    for p in doc.get("projects", []):
        counts = p.get("counts") or {}
        grave = sum(counts.get(k, 0) for k in ("critical", "error"))
        total = sum(counts.values())
        if total:
            lines.append(line("alerts", "alerts", p.get("project", "?"), "gap" if grave else "late",
                              ", ".join(f"{counts[k]} {k}" for k in rank if counts.get(k)), open=total, grave=grave))
        for a in p.get("alerts", []):
            every.append({"project": p.get("project", "?"), "level": a.get("level", ""), "subject": a.get("subject", ""),
                          "message": " ".join((a.get("message") or "").split())[:200],
                          "since_days": age_days(a["since"]) if a.get("since") else None})
    lines.sort(key=lambda x: (-x["grave"], -x["open"]))
    # an alert of the machine is repeated under every project: shown once, with how many projects carry it
    merged: dict = {}
    for a in every:
        m = merged.setdefault((a["level"], a["subject"], a["message"]), {**a, "projects": 0})
        m["projects"] += 1
    every = list(merged.values())
    every.sort(key=lambda a: (rank.get(a["level"], 9), -(a["since_days"] or 0)))
    if not lines:
        lines = [line("alerts", "alerts", "Alertes ouvertes", "ok", "aucune alerte ouverte")]
    return lines, every[:shown]


def node_lines(nodes: dict | None, top: str, busy_pct: int, cluster: str) -> tuple[list[dict], list[dict]]:
    """(lines, one record per node) from `kubectl get nodes -o json` and the text of `kubectl top nodes`."""
    if not nodes:
        return [line("deploy", "cluster", f"Nœuds de {cluster}", "unknown", "le cluster n'a pas répondu")], []
    usage = {}
    for raw in top.splitlines()[1:]:
        parts = raw.split()
        if len(parts) >= 5 and parts[2].endswith("%") and parts[4].endswith("%"):
            usage[parts[0]] = (int(parts[2].rstrip("%")), int(parts[4].rstrip("%")))
    records = []
    for n in nodes.get("items", []):
        name = n["metadata"]["name"]
        ready = any(c["type"] == "Ready" and c["status"] == "True" for c in n.get("status", {}).get("conditions", []))
        cpu, mem = usage.get(name, (None, None))
        records.append({"name": name, "ready": ready, "schedulable": not n.get("spec", {}).get("unschedulable", False),
                        "cpu_pct": cpu, "mem_pct": mem})
    out = []
    for r in records:
        if not r["ready"]:
            out.append(line("deploy", "cluster", f"Nœud {r['name']}", "gap", "ne répond pas (NotReady)"
                            + ("" if r["schedulable"] else ", et retiré de la planification")))
        elif not r["schedulable"]:
            out.append(line("deploy", "cluster", f"Nœud {r['name']}", "late", "retiré de la planification"))
    up = [r for r in records if r["ready"]]
    measured = [r for r in up if r["cpu_pct"] is not None]
    loaded = [r["name"] for r in measured if max(r["cpu_pct"], r["mem_pct"]) >= busy_pct]
    idle = [r["name"] for r in measured if r["cpu_pct"] < 10]
    why = f"{len(up)} nœud(s) sur {len(records)} répondent"
    if measured:
        why += (f" ; {len(idle)} à moins de 10 % de processeur ({', '.join(idle)})" if idle else "") + \
               (f" ; chargé(s) : {', '.join(loaded)}" if loaded else "")
    out.append(line("deploy", "cluster", f"Nœuds de {cluster}", "ok" if len(up) == len(records) else "late", why))
    return out, records


def argo_lines(apps: dict | None, lag: dict, cluster: str) -> list[dict]:
    """ArgoCD's applications: how many are out of sync or unhealthy. `lag` is {revision: commits the followed
    branch has ahead of it}, counted in a local checkout, empty when none is declared."""
    if not apps:
        return [line("deploy", "cluster", f"Applications déployées sur {cluster}", "unknown",
                     "ArgoCD n'a pas répondu, ou n'est pas installé")]
    items = apps.get("items", [])
    out_of_sync, sick, behind = [], [], []
    for a in items:
        st = a.get("status", {})
        name = a["metadata"]["name"]
        if st.get("sync", {}).get("status") != "Synced":
            out_of_sync.append(name)
        health = st.get("health", {}).get("status") or "Unknown"
        if health not in ("Healthy", "Progressing"):
            sick.append(f"{name} ({health})")
        n = lag.get(st.get("sync", {}).get("revision") or "")
        if n:
            behind.append(n)
    out = []
    if sick:
        out.append(line("deploy", "cluster", f"Applications en mauvaise santé sur {cluster}", "gap",
                        f"{len(sick)} sur {len(items)} : " + ", ".join(sorted(sick)[:12]), count=len(sick)))
    out.append(line("deploy", "cluster", f"Applications déployées sur {cluster}", "late" if out_of_sync else "ok",
                    (f"{len(out_of_sync)} application(s) sur {len(items)} ne sont pas synchronisées avec leur dépôt"
                     + (f" ; le dépôt a jusqu'à {max(behind)} commit(s) d'avance sur ce qui tourne" if behind else ""))
                    if out_of_sync else f"les {len(items)} applications sont synchronisées",
                    count=len(out_of_sync), total=len(items), names=sorted(out_of_sync)[:60]))
    return out


def velero_lines(schedules: dict | None, backups: dict | None, cluster: str) -> list[dict]:
    """Each backup schedule of the cluster: is its newest backup recent, and did it complete."""
    if not schedules:
        return [line("backup", "cluster_backup", f"Sauvegardes de {cluster}", "unknown",
                     "Velero n'a pas répondu, ou n'est pas installé")]
    newest: dict = {}
    for b in (backups or {}).get("items", []):
        s = b["metadata"].get("labels", {}).get("velero.io/schedule-name")
        if s and b["metadata"]["creationTimestamp"] > newest.get(s, {}).get("at", ""):
            newest[s] = {"at": b["metadata"]["creationTimestamp"], "phase": b.get("status", {}).get("phase", "")}
    out = []
    for s in schedules.get("items", []):
        name, spec = s["metadata"]["name"], s.get("spec", {})
        weekly = spec.get("schedule", "").split()[-1:] not in (["*"], [])
        limit = 9 if weekly else 2
        last = newest.get(name)
        if spec.get("paused"):
            out.append(line("backup", "cluster_backup", f"{cluster} : {name}", "gap", "planification en pause"))
        elif not last:
            out.append(line("backup", "cluster_backup", f"{cluster} : {name}", "gap", "aucune sauvegarde trouvée"))
        else:
            days = age_days(last["at"])
            bad = last["phase"] not in ("Completed", "")
            out.append(line("backup", "cluster_backup", f"{cluster} : {name}",
                            "gap" if bad else "late" if days > limit else "ok",
                            f"dernière il y a {fr(days)} j" + (f", état {last['phase']}" if last["phase"] else "")
                            + (f" ; attendue tous les {'7' if weekly else '1'} j" if days > limit else ""), age=days))
    return out or [line("backup", "cluster_backup", f"Sauvegardes de {cluster}", "gap", "aucune planification")]


def policy_lines(reports: dict | None, cluster: str) -> list[dict]:
    """The cluster's own policy reports: how many resources fail a rule."""
    if reports is None:
        return []
    fail = sum(r.get("summary", {}).get("fail", 0) for r in reports.get("items", []))
    failing = sum(1 for r in reports.get("items", []) if r.get("summary", {}).get("fail", 0))
    return [line("alerts", "cluster_policy", f"Règles de {cluster}", "late" if fail else "ok",
                 f"{fail} manquement(s) aux règles du cluster, sur {failing} ressource(s)" if fail
                 else "aucun manquement aux règles du cluster", count=fail)]


# ---------------------------------------------------------------- reads

def kube_json(c: dict, args: list[str], timeout: int):
    """`kubectl get ... -o json`. Only `get` is ever passed here."""
    cmd = [c.get("kubectl", "kubectl"), *(["--context", c["context"]] if c.get("context") else []),
           "--request-timeout=30s", "get", *args, "-o", "json"]
    code, out = run(cmd, timeout=timeout)
    try:
        return json.loads(out) if not code else None
    except ValueError:
        return None


def read_cluster(c: dict, busy_pct: int, timeout: int) -> tuple[list[dict], list[dict]]:
    name = c.get("name", "cluster")
    _, top = run([c.get("kubectl", "kubectl"), *(["--context", c["context"]] if c.get("context") else []),
                  "--request-timeout=30s", "top", "nodes"], timeout=timeout)
    lines, nodes = node_lines(kube_json(c, ["nodes"], timeout), top, busy_pct, name)
    apps = kube_json(c, ["applications.argoproj.io", "-A"], timeout)
    lag: dict = {}
    if apps and c.get("repo_checkout"):
        ref = c.get("repo_ref", "origin/HEAD")
        for rev in {a.get("status", {}).get("sync", {}).get("revision") or "" for a in apps.get("items", [])}:
            if re.fullmatch(r"[0-9a-f]{40}", rev):
                code, n = run(["git", "rev-list", "--count", f"{rev}..{ref}"], cwd=c["repo_checkout"])
                if not code and n.strip().isdigit():
                    lag[rev] = int(n.strip())
    lines += argo_lines(apps, lag, name)
    lines += velero_lines(kube_json(c, ["schedules.velero.io", "-A"], timeout),
                          kube_json(c, ["backups.velero.io", "-A"], timeout), name)
    lines += policy_lines(kube_json(c, ["policyreports.wgpolicyk8s.io", "-A"], timeout), name)
    return lines, nodes


def read_checkouts(entries: list[dict], stale_hours: int) -> list[dict]:
    out = []
    for e in entries:
        path, name, remote = e["path"], e.get("name") or Path(e["path"]).name, e.get("remote", "origin")
        code, head = run(["git", "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD"], cwd=path)
        if code:
            out.append(line("deploy", "checkout", name, "unknown", "checkout introuvable, ou sans branche par défaut connue"))
            continue
        default = head.strip()
        _, branch = run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=path)
        _, n = run(["git", "rev-list", "--count", f"HEAD..{default}"], cwd=path)
        _, dates = run(["git", "log", "--reverse", "--format=%cI", f"HEAD..{default}"], cwd=path)
        _, status = run(["git", "status", "--porcelain"], cwd=path)
        _, gitdir = run(["git", "rev-parse", "--git-common-dir"], cwd=path)
        fetch = Path(path, gitdir.strip()) / "FETCH_HEAD" if not Path(gitdir.strip()).is_absolute() \
            else Path(gitdir.strip()) / "FETCH_HEAD"
        hours = round((NOW.timestamp() - fetch.stat().st_mtime) / 3600, 1) if fetch.exists() else None
        out.append(checkout_line(name, branch.strip(), default, int(n.strip() or 0), (dates.splitlines() or [""])[0],
                                 len(status.splitlines()), hours, stale_hours))
    return out


def read_backups(dirs: list[str]) -> dict | None:
    found, any_dir = {}, False
    for d in dirs:
        root = Path(os.path.expandvars(d))
        if not root.is_dir():
            continue
        any_dir = True
        for app in sorted(p for p in root.iterdir() if p.is_dir()):
            days = sorted(x.name for x in app.iterdir() if x.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}$", x.name))
            found[app.name] = max(found.get(app.name) or "", days[-1] if days else "")
    return found if any_dir else None


def brain_json(b: dict, args: list[str], timeout: int):
    code, out = run([b.get("cmd", "brain"), *args], cwd=b.get("cwd"), timeout=timeout)
    try:
        return json.loads(out)
    except ValueError:
        return None


def brain_text(b: dict, args: list[str], timeout: int) -> str:
    return run([b.get("cmd", "brain"), *args], cwd=b.get("cwd"), timeout=timeout)[1]


# ---------------------------------------------------------------- page

def settings(cfg: dict) -> dict:
    user = cfg.get("ops", {})
    return {**DEFAULTS, **user, "controls": {**DEFAULTS["controls"], **user.get("controls", {})}}


def page(doc: dict) -> str:
    tpl = (Path(__file__).parent / "ops_page.html").read_text(encoding="utf-8")
    data = json.dumps(doc, ensure_ascii=False).replace("<", "\\u003c")
    return tpl.replace("__TITLE__", html.escape(doc["title"])).replace("__DATA__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    ops, out = settings(cfg), Path(args.out)
    b, t = ops["brain"], ops["timeout"]
    try:
        pins = json.loads((out / "release_train.json").read_text(encoding="utf-8"))["pins"]
    except (OSError, ValueError, KeyError):
        pins = []

    lines: list[dict] = []
    lines += engine_lines(brain_json(b, ["update", "--check", "--json"], t) if b else None, pins)
    checkouts = ops["checkouts"] or [c for s in cfg.get("sources", []) if s["type"] == "git" for c in s["checkouts"]]
    lines += read_checkouts(checkouts, ops["fetch_stale_hours"])
    schedules, alerts_pass = schedule_lines(brain_text(b, ["schedule", "list"], t)) if b else ([], None)
    lines += schedules or [line("deploy", "schedule", "Tâches planifiées", "unknown", "le moteur n'a pas été interrogé")]
    lines += spool_lines(brain_text(b, ["spool", "status"], t) if b else "")
    lines += vault_lines(brain_text(b, ["health", "vault"], t) if b else "")
    lines += backup_lines(read_backups(ops["backup_dirs"]), ops["backup_max_days"])
    if ops["drills"]:
        d = ops["drills"]
        _, listing = run(["git", "ls-tree", "--name-only", d.get("ref", "origin/HEAD"), d["path"].rstrip("/") + "/"],
                         cwd=d["checkout"])
        lines += drill_lines([Path(x).name for x in listing.splitlines()], d["kinds"], ops["drill_max_days"])
    per_project, worst = alert_lines(brain_json(b, ["alerts", "--all", "--quick", "--json"], t) if b else None,
                                     ops["alerts_shown"])
    lines += ([alerts_pass] if alerts_pass else []) + per_project
    nodes: list[dict] = []
    if ops["cluster"]:
        cluster_lines, nodes = read_cluster(ops["cluster"], ops["node_busy_pct"], t)
        lines += cluster_lines
    lines += [line(u["area"], "unread", u["name"], "unknown", u["note"]) for u in ops["unread"]]

    order = {k: i for i, (k, _) in enumerate(STATES)}
    for x in lines:
        x["control"] = ops["controls"].get(x["kind"], "")
    lines.sort(key=lambda x: ([a for a, _ in AREAS].index(x["area"]), order[x["state"]]))
    counts = {a: {s: sum(x["area"] == a and x["state"] == s for x in lines) for s, _ in STATES} for a, _ in AREAS}
    doc = {"at": NOW.isoformat(timespec="minutes"), "title": ops.get("title", "Déploiement, sauvegardes et alertes"),
           "machine": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "", "engine_asked": bool(b),
           "areas": AREAS, "states": STATES, "counts": counts, "lines": lines, "worst_alerts": worst, "nodes": nodes,
           "cluster": (ops["cluster"] or {}).get("name", ""),
           "page_control": ops["controls"].get("page", "")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "ops.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "ops.html").write_text(page(doc), encoding="utf-8")
    for a, label in AREAS:
        c = counts[a]
        print(f"{label:34} " + "  ".join(f"{c[s]} {l.lower()}" for s, l in STATES if c[s]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
