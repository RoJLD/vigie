"""Sessions in parallel: who works on what right now, and where they pile up.

Usage:  python sessions.py [--config config.json] [--out out]

Per live session: its title, its state, how long it has been quiet, how full its context is, the items it holds and
the pull requests it opened. Per repository: how many live sessions have a pull request open there, against a
ceiling (which ones are still open comes from tower.json in --out, when tower.py has run; without it all count).
Then what two sessions hold at once, and two counts of the engine's: the entries it holds for the owner, the refusals of
its guards. What those entries are is the Console's to list: no title of one is kept here.
And the lots: how many open pull requests each repository carries, whole and per zone of files, against the ceiling
its owner wrote. Vigie holds no ceiling and counts no lot: a command of the settings answers both (`sessions.lots`),
and a repository it could not read is unknown, never under its ceiling.
No model, no write anywhere but --out (sessions.json).

Source: the engine's own read commands (`brain sessions --json`, `brain queue --all --json`), run from the folder the
settings name. This computes nothing the engine already knows: it keeps, counts and sorts. Without the `brain`
setting nothing is asked and the reading says so.
Everything tunable is under the optional `sessions` key; DEFAULTS is what an absent key means.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)

DEFAULTS = {
    # the engine's command and the folder to run it from; None: `ops.brain` is used, and without it nothing is asked
    "brain": None,                # {"cmd": "brain", "cwd": "/path/to/its/checkout"}
    "hours": 12,                  # the window asked of the engine
    "live_minutes": 180,          # a session quiet for longer is no longer counted as working
    "per_repo": 0,                # a ceiling of live sessions per repository, when its owner sets one; 0: none, so
                                  # nothing is called a pile-up on a number nobody chose
    # the command that says the lots and their ceilings, as JSON on its output, and the folder to run it from; None:
    # not asked. A list of words, run as it is, with no shell:
    # {"cmd": ["python", "scripts/lot_caps.py", "--json"], "cwd": "/path/to/where/the/ceilings/are"}
    "lots": None,
    "lots_timeout": 60,           # its own limit: a command that hangs must not hold the sessions back
    "timeout": 300,
}

STATES = [("running", "Travaille"), ("idle", "Attend"), ("stale", "Silencieuse"), ("ended", "Terminée")]


def run(cmd: list[str], cwd: str | None, timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd,
                           timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, type(e).__name__
    return p.returncode, p.stdout


# ---------------------------------------------------------------- rules (no network: test_sessions.py)

def quiet_minutes(active_ms, now: dt.datetime = NOW):
    """Minutes since the session last moved; None when the engine does not know."""
    if not active_ms:
        return None
    return max(0, round((now.timestamp() * 1000 - active_ms) / 60000))


def shape(raw: dict, live_minutes: int, now: dt.datetime = NOW, open_prs=None) -> dict:
    """One session, cut down to what a screen needs. `live`: it moved recently and has not ended.
    `open_prs`: the pull requests still open, as (owner/name in lower case, number), from the tower's reading; a
    session names every pull request it opened, merged ones included. None: not read, so `open` is None too."""
    report = raw.get("report") or {}
    quiet = quiet_minutes(raw.get("active"), now)
    state = raw.get("state") if raw.get("state") in dict(STATES) else "ended"
    prs = [{"repo": p.get("repo", ""), "number": p.get("number"), "url": p.get("url", ""),
            "open": None if open_prs is None else (str(p.get("repo", "")).lower(), p.get("number")) in open_prs}
           for p in report.get("prs") or [] if isinstance(p, dict)]
    return {"title": (raw.get("title") or raw.get("name") or "")[:160], "name": raw.get("name") or "",
            "role": raw.get("role") or "", "parent": raw.get("parent_name") or "", "state": state,
            "quiet_min": quiet, "live": state in ("running", "idle") and quiet is not None and quiet <= live_minutes,
            "ctx_pct": raw.get("ctx_pct"), "blocked": bool(report.get("blocked")),
            "items": [str(i) for i in report.get("items") or []][:12], "prs": prs[:12],
            "repos": sorted({p["repo"] for p in prs if p["repo"] and p["open"] is not False})}


def per_repo(sessions: list[dict], ceiling: int) -> list[dict]:
    """Repositories where live sessions have pull requests, the most crowded first."""
    by: dict[str, dict] = {}
    for s in sessions:
        if not s["live"]:
            continue
        for repo in s["repos"]:
            row = by.setdefault(repo, {"repo": repo, "sessions": [], "prs": 0})
            row["sessions"].append(s["title"] or s["name"])
            row["prs"] += sum(p["repo"] == repo and p["open"] is not False for p in s["prs"])
    rows = [{**r, "n": len(r["sessions"]), "over": bool(ceiling) and len(r["sessions"]) > ceiling} for r in by.values()]
    return sorted(rows, key=lambda r: (-r["n"], -r["prs"], r["repo"].lower()))


def shared(sessions: list[dict]) -> list[dict]:
    """What two live sessions or more hold at once: the same item, or the same pull request."""
    held: dict[tuple[str, str], list[str]] = {}
    for s in sessions:
        if not s["live"]:
            continue
        who = s["title"] or s["name"]
        for i in s["items"]:
            held.setdefault(("item", i), []).append(who)
        for p in s["prs"]:
            if p["open"] is False:
                continue
            held.setdefault(("pr", f"{p['repo']}#{p['number']}"), []).append(who)
    rows = [{"kind": k, "what": w, "sessions": sorted(set(v))} for (k, w), v in held.items() if len(set(v)) > 1]
    return sorted(rows, key=lambda r: (-len(r["sessions"]), r["kind"], r["what"]))


def queue_of(projects: list[dict]) -> dict:
    """What the engine holds for the owner, all projects together, counted; and what its guards refused."""
    refused = [{"project": p.get("project", ""), "n": int(p.get("guard_refusals") or 0)} for p in projects
               if isinstance(p.get("guard_refusals"), int) and p["guard_refusals"]]
    days = next((p.get("days") for p in projects if p.get("days")), None)
    return {"total": sum(isinstance(e, dict) for p in projects for e in p.get("entries") or []),
            "refusals": {"total": sum(r["n"] for r in refused), "days": days,
                         "by": sorted(refused, key=lambda r: -r["n"])[:6]}}


NOT_ASKED = object()


def whole_number(v):
    """A count or a ceiling as the command gave it: a whole number, zero or more; anything else is None."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


LOTS_UNREAD = "lots non lus : la commande réglée (sessions.lots) n'a pas répondu"


def lot_row(raw, name: str):
    """One line of lots: the whole repository, or a zone of its files. A line without a count is dropped.
    `cap_state` says what is known of the ceiling: `set` (a whole number, in `cap`), `none` (absent or null: no
    ceiling was written, so nothing is over), `unread` (there is one and it is not a whole number: whether the line
    is over is unknown, never « no ceiling »)."""
    if not isinstance(raw, dict) or whole_number(raw.get("lots")) is None:
        return None
    lots, cap = raw["lots"], whole_number(raw.get("cap"))
    state = "set" if cap is not None else "none" if raw.get("cap") is None else "unread"
    pulls = [n for n in raw.get("pulls") or [] if whole_number(n) is not None][:200] if isinstance(raw.get("pulls"), list) else []
    return {"name": name, "cap": cap, "cap_state": state, "lots": lots, "over": max(0, lots - cap) if cap is not None else 0,
            "pulls": pulls}


def lots_of(raw) -> dict:
    """What the lots command answered, cut down to what the screen draws. `state`: `unset` (no command in the
    settings), `unread` (it failed, or its answer is not the list expected), `read`.
    A repository the command could not read is kept, with `read` false and no line: unknown, never under."""
    if raw is NOT_ASKED:
        return {"state": "unset", "repos": []}
    if not isinstance(raw, list):
        return {"state": "unread", "repos": []}
    repos = []
    for r in raw:
        if not isinstance(r, dict) or not isinstance(r.get("repo"), str) or not r["repo"]:
            continue
        zones = r.get("zones")
        rows = [lot_row(r.get("whole"), "")]
        rows += [lot_row(z, str(z.get("name") or "?")[:80]) for z in zones if isinstance(z, dict)] if isinstance(zones, list) else []
        rows = [x for x in rows if x]
        # not read, zones that are no list, or no line with a count: nothing can be said of it, so it is unknown
        if r.get("read") is not True or (zones is not None and not isinstance(zones, list)) or not rows:
            repos.append({"repo": r["repo"][:120], "read": False, "rows": [], "over": 0})
            continue
        repos.append({"repo": r["repo"][:120], "read": True, "rows": rows, "over": sum(x["over"] for x in rows)})
    # the repositories over their ceiling first, then the unknown ones, then by name
    repos.sort(key=lambda r: (-r["over"], r["read"], r["repo"].lower()))
    return {"state": "read", "repos": repos}


def lots_safely(raw) -> dict:
    """lots_of, and `unread` for an answer whose shape it did not foresee: the lots are an optional block, and
    never the reason the sessions are not written."""
    try:
        return lots_of(raw)
    except Exception:  # noqa: BLE001 - any shape the command may print
        return {"state": "unread", "repos": []}


def reading(raw_sessions, raw_queue, st: dict, now: dt.datetime = NOW, open_prs=None, raw_lots=NOT_ASKED) -> dict:
    """The whole reading from what the engine answered; None for an answer that did not come."""
    doc: dict = {"at": now.isoformat(timespec="minutes"), "states": STATES,
                 "settings": {k: st[k] for k in ("hours", "live_minutes", "per_repo")}, "errors": [],
                 "open_known": open_prs is not None}
    if raw_sessions is None:
        doc["errors"].append("sessions non lues : le moteur n'a pas répondu")
        doc.update(sessions=None, repos=[], shared=[], counts={})
    else:
        rows = [shape(r, st["live_minutes"], now, open_prs) for r in raw_sessions if isinstance(r, dict)]
        rows.sort(key=lambda s: (not s["live"], s["quiet_min"] if s["quiet_min"] is not None else 10 ** 9))
        counts = {k: sum(s["state"] == k for s in rows) for k, _ in STATES}
        doc.update(sessions=[s for s in rows if s["state"] != "ended"], repos=per_repo(rows, st["per_repo"]),
                   shared=shared(rows), counts={**counts, "live": sum(s["live"] for s in rows),
                                                "blocked": sum(s["live"] and s["blocked"] for s in rows)})
    if raw_queue is None:
        doc["errors"].append("file non lue : le moteur n'a pas répondu")
        doc["queue"] = None
    else:
        doc["queue"] = queue_of([p for p in raw_queue if isinstance(p, dict)])
    doc["lots"] = lots_safely(raw_lots)
    if doc["lots"]["state"] == "unread":
        doc["errors"].append(LOTS_UNREAD)
    return doc


# ---------------------------------------------------------------- the engine

def open_pull_requests(out_dir: Path):
    """{(owner/name in lower case, number)} from the tower's last reading; None when it was not written."""
    try:
        rows = json.loads((out_dir / "tower.json").read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        return None
    return {(str(r.get("repo", "")).lower(), r.get("number")) for r in rows if r.get("number")}


def ask(brain: dict, args: list[str], timeout: int):
    code, out = run([brain.get("cmd", "brain"), *args], brain.get("cwd"), timeout)
    if code:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def ask_lots(lots, timeout: int):
    """The lots command's answer; NOT_ASKED without one in the settings, None when it is not a list of words, when
    its folder is not a text, when it fails (it must exit 0) or when it prints something else than JSON."""
    if not lots:
        return NOT_ASKED
    cmd = lots.get("cmd") if isinstance(lots, dict) else None
    if not isinstance(cmd, list) or not cmd or not all(isinstance(w, str) and w for w in cmd):
        return None
    cwd = lots.get("cwd")
    if cwd is not None and (not isinstance(cwd, str) or not cwd):
        return None
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        timeout = DEFAULTS["lots_timeout"]
    code, out = run(cmd, cwd, timeout)
    if code:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    here = Path(__file__).parent
    ap.add_argument("--config", default=str(here.parent / "data" / "collect.json"))
    ap.add_argument("--out", default=str(here.parent / "data" / "readings"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    st = {**DEFAULTS, **cfg.get("sessions", {})}
    brain = st["brain"] or (cfg.get("ops") or {}).get("brain")
    open_prs = open_pull_requests(Path(args.out))
    raw_lots = ask_lots(st["lots"], st["lots_timeout"])
    if not brain:
        doc = reading(None, None, st, raw_lots=raw_lots)
        doc["errors"] = (["le moteur n'a pas été interrogé : réglez la clé sessions.brain (ou ops.brain)"]
                         + [e for e in doc["errors"] if e == LOTS_UNREAD])
    else:
        doc = reading(ask(brain, ["sessions", "--hours", str(st["hours"]), "--no-briefs", "--json"], st["timeout"]),
                      ask(brain, ["queue", "--all", "--json"], st["timeout"]), st, open_prs=open_prs, raw_lots=raw_lots)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sessions.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    live = (doc.get("counts") or {}).get("live", 0)
    print(f"sessions: {live} live, queue {(doc['queue'] or {}).get('total', 'non lue')}"
          + ("".join("\n  " + e for e in doc["errors"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
