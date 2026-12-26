"""This machine under load: the last 24 hours, what weighs the most now, the test runs, and what nobody owns any more.

Usage:  python machine_state.py [--config config.json] [--out out]

Two reads. The samples: files of one JSON object per line that another tool writes each minute (`machine.samples`),
for the processor, the memory promised and the weight per family of programs. The processes: this machine's own list,
read twice a few seconds apart, to find the runs named by `machine.runs` (test suites, browsers without a window) and
say of each whether it works, looks stuck, or has lost whoever started it.

It stops nothing and proposes no command. No command line, path nor session id is written: a run is its label, its
process id, its age and its weight. No network. Everything tunable is under the optional `machine` key; DEFAULTS is
what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import extension_use

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    "samples": "",            # the samples' files, {date} standing for the UTC day; absent: no history is read
    "hours": 24,              # the window of the history
    "high_cpu": 85,           # a sample at or above this share counts as a busy one
    "high_memory": 90,
    "stale_minutes": 15,      # past that, the newest sample no longer speaks for now
    "top": 8,                 # families kept, the heaviest first
    "watch_seconds": 8,       # between the two reads of the processes
    "stuck_minutes": 60,      # a run at least this old that used no processor between the two reads looks stuck
    "timeout": 90,
    # [{label, match, tool}]: the extensions agents' sessions open a copy of. `match` finds a copy's command line, `tool`
    # the name of its server in the transcripts; absent: no table
    "extensions": [],
    "transcripts": "",        # a glob of the sessions' transcripts (one JSON object per line); absent: no use is read
    "unused_days": 30,       # an extension nobody called for that long looks unused
    "use_seconds": 45,       # the time one pass may spend reading transcripts
    # what a run is: the first pattern found in a command line names it. `helper` patterns are only counted once
    # they have lost whoever started them (a browser without a window that its test left behind)
    "runs": [
        {"label": "Tests Python", "match": r"-m (unittest|pytest)\b"},
        {"label": "Tests web", "match": r"\b(vitest|jest)\b"},
        {"label": "Tests Node", "match": r"\bnode(\.exe)?\"? --test\b"},
        {"label": "Navigateur sans fenêtre", "match": r"--headless", "helper": True},
    ],
}

# A shell given a line to run holds the run's words without being it: the run is what it starts. With ssh it runs on
# another machine.
SHELL = re.compile(r'^\s*("[^"]*[\\/])?([^\s"]*[\\/])?(bash|sh|dash|zsh|cmd|ssh)(\.exe)?"?(\s|$)', re.I)

STATES = [["alone", "Son lanceur n'est plus là"], ["stuck", "Semble bloqué"], ["working", "Travaille"]]
KINDS = {"session": "Sessions d'agents", "mcp": "Outils des sessions (MCP)", "docker": "Conteneurs", "rest": "Le reste"}


# ---------------------------------------------------------------- rules (no command: test_machine_state.py)

def samples_of(lines: list[str], since: dt.datetime) -> list[dict]:
    """The samples of the window, oldest first. A line cut short or of another kind is skipped."""
    out = []
    for text in lines:
        try:
            s = json.loads(text)
            at = dt.datetime.fromisoformat(str(s["at"]).replace("Z", "+00:00"))
            cpu, mem = float(s["cpu"]["pct"]), float(s["memory"]["committed_pct"])
        except (ValueError, KeyError, TypeError):
            continue
        if at >= since:
            procs = s.get("processes") if isinstance(s.get("processes"), dict) else {}
            out.append({"at": at, "cpu": cpu, "mem": mem, "free_mb": s["memory"].get("available_mb"),
                        "count": procs.get("count"), "owners": procs.get("owners") or []})
    return sorted(out, key=lambda s: s["at"])


def history_of(samples: list[dict], now: dt.datetime, st: dict) -> dict | None:
    """Per hour, the middle and the worst; over the window, the worst and how long it was high. None without samples."""
    if not samples:
        return None
    hours: list[dict] = []
    for back in range(int(st["hours"]) - 1, -1, -1):
        end = now - dt.timedelta(hours=back)
        got = [s for s in samples if end - dt.timedelta(hours=1) < s["at"] <= end]
        hours.append({"until": end.isoformat(timespec="minutes"), "n": len(got),
                      "cpu": round(statistics.median(s["cpu"] for s in got), 1) if got else None,
                      "mem": round(max(s["mem"] for s in got), 1) if got else None})
    counts = [s["count"] for s in samples if isinstance(s["count"], int)]
    return {"n": len(samples), "hours": hours, "cpu_median": round(statistics.median(s["cpu"] for s in samples), 1),
            "mem_max": round(max(s["mem"] for s in samples), 1), "processes_max": max(counts) if counts else None,
            "cpu_high_pct": round(100 * sum(s["cpu"] >= st["high_cpu"] for s in samples) / len(samples)),
            "mem_high_pct": round(100 * sum(s["mem"] >= st["high_memory"] for s in samples) / len(samples))}


def families_of(owners: list, top: int) -> list[dict]:
    """The newest sample's owners put together by family. A session's id is dropped here: only their number is kept."""
    out: dict[str, dict] = {}
    for o in owners:
        if not isinstance(o, dict):
            continue
        name = KINDS.get(str(o.get("kind"))) or str(o.get("name") or o.get("kind") or "?")[:60]
        f = out.setdefault(name, {"name": name, "count": 0, "cpu": 0.0, "ram_mb": 0})
        f["count"] += int(o.get("count") or 0)
        f["cpu"] += float(o.get("cpu_pct") or 0)
        f["ram_mb"] += int(o.get("rss_mb") or 0)
    rows = sorted(out.values(), key=lambda f: (-f["ram_mb"], f["name"]))[:top]
    return [{**f, "cpu": round(f["cpu"], 1)} for f in rows]


def now_of(samples: list[dict], now: dt.datetime, st: dict) -> dict | None:
    if not samples or now - samples[-1]["at"] > dt.timedelta(minutes=st["stale_minutes"]):
        return None
    s = samples[-1]
    return {"at": s["at"].isoformat(timespec="minutes"), "cpu": round(s["cpu"], 1), "mem": round(s["mem"], 1),
            "free_mb": s["free_mb"], "processes": s["count"], "families": families_of(s["owners"], st["top"])}


def tree_of(pid: int, children: dict[int, list[int]]) -> list[int]:
    seen, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.append(p)
            todo += children.get(p, [])
    return seen


def runs_of(first: dict[int, dict], second: dict[int, dict], now: float, st: dict, own: int = 0) -> list[dict]:
    """The runs still there at the second read. A process is {ppid, start, cpu, ram, cmd}; its parent counts only when
    it started before it, since Windows gives a freed id to another program. A run inside another one is part of it."""
    up = {p: r["ppid"] for p, r in second.items() if r["ppid"] in second and second[r["ppid"]]["start"] <= r["start"]}
    children: dict[int, list[int]] = {}
    for p, parent in up.items():
        children.setdefault(parent, []).append(p)
    rules = [(r["label"], re.compile(r["match"], re.I), bool(r.get("helper"))) for r in st["runs"]]
    named = {}
    for p, r in second.items():
        hit = next(((label, helper) for label, rx, helper in rules if rx.search(r["cmd"])), None)
        if hit and p != own and not SHELL.match(r["cmd"]):
            named[p] = hit
    out = []
    for p, (label, helper) in named.items():
        above, q = [], up.get(p)
        while q is not None and q not in above:
            above.append(q)
            q = up.get(q)
        alone = p not in up
        if any(a in named for a in above) or own in above or (helper and not alone):
            continue
        tree = tree_of(p, children)
        used = sum(second[t]["cpu"] - first.get(t, {"cpu": 0.0})["cpu"] for t in tree)
        age = max(0, round((now - second[p]["start"]) / 60))
        state = "alone" if alone else "stuck" if used < 0.05 and age >= st["stuck_minutes"] else "working"
        out.append({"label": label, "pid": p, "state": state, "age_min": age, "processes": len(tree),
                    "ram_mb": round(sum(second[t]["ram"] for t in tree) / 2**20)})
    order = [k for k, _ in STATES]
    return sorted(out, key=lambda r: (order.index(r["state"]), -r["age_min"]))


def extensions_of(table: dict[int, dict], st: dict, use: dict | None) -> list[dict]:
    """Per extension: the copies open, their programs and memory, and its last call. A copy is a matching process none of
    whose parents matches: what it started is part of it."""
    up = {p: r["ppid"] for p, r in table.items() if r["ppid"] in table and table[r["ppid"]]["start"] <= r["start"]}
    children: dict[int, list[int]] = {}
    for p, parent in up.items():
        children.setdefault(parent, []).append(p)
    out = []
    for e in st["extensions"]:
        rx = re.compile(e["match"], re.I)
        hits = {p for p, r in table.items() if rx.search(r["cmd"])}
        roots = []
        for p in hits:
            above, q = [], up.get(p)
            while q is not None and q not in above:
                above.append(q)
                q = up.get(q)
            if not hits.intersection(above):
                roots.append(p)
        trees = {t for p in roots for t in tree_of(p, children)}
        used = extension_use.of(use, e.get("tool", ""))
        state = "unknown" if used is None or (not used["calls"] and not used["complete"]) else "used" if used["calls"] else "unused"
        out.append({"name": e["label"], "copies": len(roots), "processes": len(trees), "state": state,
                    "ram_mb": round(sum(table[t]["ram"] for t in trees) / 2**20), "calls": used and used["calls"], "last": used and used["last"]})
    return sorted(out, key=lambda x: (-x["ram_mb"], x["name"]))


def reading(samples: list[dict], runs: list[dict] | None, st: dict, now: dt.datetime = NOW, machine: str = "",
            extensions: list[dict] | None = None) -> dict:
    errors = []
    if not samples:
        errors.append("historique non lu : " + ("aucun point sur la période" if st["samples"] else
                                                "réglez la clé machine.samples"))
    elif now_of(samples, now, st) is None:
        errors.append("le dernier point est trop vieux pour dire l'état actuel")
    if runs is None:
        errors.append("processus non lus : cette machine n'a pas répondu")
    counts = {k: sum(r["state"] == k for r in runs or []) for k, _ in STATES}
    return {"at": now.isoformat(timespec="minutes"), "machine": machine, "states": STATES,
            "limits": {"cpu": st["high_cpu"], "mem": st["high_memory"]}, "now": now_of(samples, now, st),
            "history": history_of(samples, now, st), "runs": runs, "counts": counts, "errors": errors,
            "unused_days": st["unused_days"], "extensions": extensions}


# ---------------------------------------------------------------- reads

def lines_of(pattern: str, now: dt.datetime, hours: int) -> list[str]:
    out: list[str] = []
    days = sorted({(now - dt.timedelta(hours=h)).date().isoformat() for h in range(int(hours) + 1)})
    for day in days if "{date}" in pattern else [""]:
        try:
            out += Path(pattern.replace("{date}", day)).expanduser().read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
    return out


# The kernel and user times are in units of 100 ns; the start is given in seconds since 1970.
WINDOWS = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | ForEach-Object { "
           "[pscustomobject]@{ p = $_.ProcessId; u = $_.ParentProcessId; c = $_.CommandLine; r = $_.WorkingSetSize; "
           "t = ($_.KernelModeTime + $_.UserModeTime) / 1e7; "
           "s = if ($_.CreationDate) { ([DateTimeOffset]$_.CreationDate).ToUnixTimeMilliseconds() / 1000 } else { 0 } } } "
           "| ConvertTo-Json -Compress")


def seconds_of(text: str) -> float:
    """ps's [[dd-]hh:]mm:ss, with or without hundredths."""
    days, _, rest = text.rpartition("-")
    total = 0.0
    for part in rest.split(":"):
        total = total * 60 + float(part)
    return total + 86400 * int(days or 0)


def posix_table(text: str, now: float) -> dict[int, dict]:
    out = {}
    for row in text.splitlines():
        parts = row.split(None, 5)
        try:
            out[int(parts[0])] = {"ppid": int(parts[1]), "start": now - seconds_of(parts[2]), "cpu": seconds_of(parts[3]),
                                  "ram": int(parts[4]) * 1024, "cmd": parts[5] if len(parts) > 5 else ""}
        except (ValueError, IndexError):
            continue
    return out


def windows_table(text: str) -> dict[int, dict]:
    try:
        rows = json.loads(text)
    except ValueError:
        return {}
    return {int(r["p"]): {"ppid": int(r["u"]), "start": float(r["s"]), "cpu": float(r["t"]), "ram": int(r["r"] or 0),
                          "cmd": r["c"] or ""} for r in (rows if isinstance(rows, list) else [rows])}


def processes(timeout: int) -> dict[int, dict]:
    windows = os.name == "nt"
    cmd = (["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS] if windows else
           ["ps", "-axo", "pid=,ppid=,etime=,time=,rss=,args="])
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if windows else {}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           shell=False, **flags)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return windows_table(p.stdout) if windows else posix_table(p.stdout, time.time())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    st = {**DEFAULTS, **cfg.get("machine", {})}
    samples = samples_of(lines_of(st["samples"], NOW, st["hours"]), NOW - dt.timedelta(hours=st["hours"])) if st["samples"] else []
    first = processes(st["timeout"])
    time.sleep(st["watch_seconds"] if first else 0)
    second = processes(st["timeout"]) if first else {}
    runs = runs_of(first, second, time.time(), st, os.getpid()) if second else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    use = (extension_use.refresh(out, st["transcripts"], int(st["unused_days"]), st["use_seconds"], NOW)
           if st["extensions"] and st["transcripts"] else None)
    extensions = extensions_of(second, st, use) if st["extensions"] and second else None
    doc = reading(samples, runs, st, machine=platform.node(), extensions=extensions)
    (out / "machine.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    c = doc["counts"]
    print(f"machine: {len(samples)} samples; runs: {c['working']} working, {c['stuck']} stuck, {c['alone']} alone"
          + "".join("\n  " + e for e in doc["errors"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
