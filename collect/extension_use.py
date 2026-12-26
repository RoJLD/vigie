"""How often agents called each extension (an MCP server) lately, from the transcripts their sessions leave on this machine.

Used by machine_state.py, not run by itself. It keeps its count in extension_use.json beside the readings: per day and
per server a number, and per transcript how far it was read, under a hash of its name. So a pass reads only what was
added since the one before, within a time budget; until the whole window has been read once, the count says it is not
complete. Only the name of the server a call went to and the day are kept: no text, no argument, no path.
"""

from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import re
import time
from pathlib import Path

CALL = re.compile(rb'"type":"tool_use"[^{}]{0,300}?"name":"mcp__([A-Za-z0-9_.-]+?)__')
DAY = re.compile(rb'"timestamp":"(\d{4}-\d\d-\d\d)T')
STATE = "extension_use.json"


def calls_in(line: bytes) -> tuple[str, list[str]]:
    """(the day, the servers called) of one line of a transcript; an empty list when it calls none."""
    if b'"tool_use"' not in line:
        return "", []
    found, day = CALL.findall(line), DAY.search(line)
    return (day.group(1).decode() if day else ""), [f.decode() for f in found]


def read_more(path: Path, start: int, days: dict, first_day: str, until: float) -> tuple[int, bool]:
    """Counts the lines added after `start`. (how far it read, whether it reached the end). A line still being
    written is left for the next pass."""
    with path.open("rb") as f:
        f.seek(start)
        at = start
        for n, line in enumerate(f):
            if not line.endswith(b"\n"):
                return at, True
            at += len(line)
            day, servers = calls_in(line)
            if day >= first_day:
                for s in servers:
                    days.setdefault(day, {})
                    days[day][s] = days[day].get(s, 0) + 1
            if n % 200 == 0 and time.monotonic() > until:
                return at, False
    return at, True


def update(state: dict, pattern: str, window: int, budget: float, now: dt.datetime) -> dict:
    """The count brought up to date, newest transcripts first, for at most `budget` seconds."""
    first_day = (now - dt.timedelta(days=window)).date().isoformat()
    days = {d: dict(c) for d, c in (state.get("days") or {}).items() if d >= first_day}
    read, until, complete = dict(state.get("read") or {}), time.monotonic() + budget, True
    oldest = (now - dt.timedelta(days=window)).timestamp()
    files = []
    for name in glob.glob(os.path.expanduser(pattern), recursive=True):
        try:
            st = os.stat(name)
        except OSError:
            continue
        if st.st_mtime >= oldest:
            files.append((st.st_mtime, st.st_size, name))
    kept = {}
    for _, size, name in sorted(files, reverse=True):
        key = hashlib.sha256(name.encode("utf-8", "replace")).hexdigest()[:20]
        start = read.get(key, 0)
        if start > size:                    # written again from its start: what it held is already counted
            start = size
        if start < size:
            if time.monotonic() > until:
                complete = False
            else:
                try:
                    start, ended = read_more(Path(name), start, days, first_day, until)
                    complete = complete and ended
                except OSError:
                    complete = False
        if start:
            kept[key] = start
    return {"days": days, "read": kept, "complete": complete, "window": window}


def refresh(out: Path, pattern: str, window: int, budget: float, now: dt.datetime) -> dict:
    path = out / STATE
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("window") != window:   # a wider window needs what was passed over: read it all again
            state = {}
    except (OSError, ValueError, AttributeError):
        state = {}
    state = update(state, pattern, window, budget, now)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(path)
    return state


def of(state: dict | None, tool: str) -> dict | None:
    """The calls to the servers whose name the pattern finds: {calls, last}; None when nothing was counted."""
    if not state or not tool:
        return None
    rx, calls, last = re.compile(tool, re.I), 0, None
    for day, servers in state.get("days", {}).items():
        n = sum(c for s, c in servers.items() if rx.search(s))
        if n:
            calls, last = calls + n, max(last or day, day)
    return {"calls": calls, "last": last, "complete": bool(state.get("complete"))}
