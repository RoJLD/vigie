"""Trends: a few figures of each reading kept over time, one value a day.

Usage:  python trends.py [--out out]

Each reading is overwritten by the next one, so nothing could be compared. This script asks no code host: it takes the
readings present in --out, adds to trends.jsonl one line per reading that is newer than the last one kept, and
writes trends.json, which the page draws. A reading that did not run leaves no point, never a repeated one.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from pathlib import Path

NOW = dt.datetime.now(dt.timezone.utc)
SCHEMA = "vigie.trends/v1"
DAYS = 90           # what the page draws
AROUND = 7          # a day is compared with the days this close, before and after
WHOLE_DAYS = 30     # every point is kept this long; then the last one of each day
READY = ("free", "ordered")


def _count(rows: list, **want) -> int:
    return sum(all(r.get(k) == v for k, v in want.items()) for r in rows)


def _tower(d: dict) -> dict:
    cats = [r["cat"] for r in d["rows"]]
    opened = [c for c in cats if c != "branch"]
    return {"open": len(opened), "ready": sum(c in READY for c in opened), "held": opened.count("hold"),
            "red": opened.count("ci_red")}


def _departures(d: dict) -> dict:
    took = [m["minutes"] for r in d["repos"] for m in r.get("merged") or [] if m.get("minutes") is not None]
    return {"merged": len(took), **({"lead": round(statistics.median(took), 1)} if took else {})}


# reading -> its figures. A figure the reading does not give raises and the reading is left out, whole.
FIGURES = {
    "tower": _tower,
    "departures": _departures,
    # a repository that stopped tagging waits for no version: its commits would hide the others'
    "release_train": lambda d: {"loaded": sum(w["ahead"] or 0 for w in d["wagons"] if w["state"] != "lapsed")},
    "coverage": lambda d: {"verified": _count(d["repos"], verdict="verified"), "phantom": _count(d["repos"], verdict="phantom")},
    "security": lambda d: {"alerts": sum(r["alerts"] for r in d["repos"]), "gaps": sum(r["gaps"] for r in d["repos"])},
    "runners": lambda d: {"wait": round(d["total"]["wait_p90"])},
}

# what the page draws, in order: reading, figure, group, title, unit, which way is better
SERIES = [
    ("tower", "open", "Files d'attente", "PR ouvertes", "", "down"),
    ("tower", "held", "Files d'attente", "PR qui attendent un geste", "", "down"),
    ("tower", "red", "Files d'attente", "PR dont la CI est rouge", "", "down"),
    ("release_train", "loaded", "Files d'attente", "Commits qui attendent une version", "", "down"),
    ("departures", "lead", "Vitesse", "De l'ouverture à la fusion, médiane du jour", "min", "down"),
    ("departures", "merged", "Vitesse", "PR fusionnées en un jour, 60 au plus par dépôt", "", "up"),
    ("runners", "wait", "Vitesse", "Attente d'une machine, 1 job sur 10 au-delà", "s", "down"),
    ("coverage", "verified", "Solidité", "Dépôts que la CI vérifie vraiment", "", "up"),
    ("security", "alerts", "Solidité", "Alertes de sécurité ouvertes", "", "down"),
    ("security", "gaps", "Solidité", "Protections qui manquent", "", "down"),
]


def instant(at: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def point(reading: str, doc: dict) -> dict | None:
    """One line of trends.jsonl, None when the reading lacks what the figures need."""
    try:
        errors = doc.get("sources") or []
        return {"reading": reading, "at": instant(doc["at"]).isoformat(timespec="seconds"),
                "unread": sum(bool(s.get("error")) for s in errors), "figures": FIGURES[reading](doc)}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def newer(points: list[dict], candidates: list[dict]) -> list[dict]:
    """The candidates that say something new: later than the last point kept of the same reading."""
    last: dict = {}
    for p in points:
        last[p["reading"]] = max(last.get(p["reading"], instant(p["at"])), instant(p["at"]))
    return [c for c in candidates if c["reading"] not in last or instant(c["at"]) > last[c["reading"]]]


def last_of_day(points: list[dict]) -> dict:
    """{(reading, day): the last point of that day}, days in UTC."""
    out: dict = {}
    for p in sorted(points, key=lambda p: instant(p["at"])):
        out[(p["reading"], instant(p["at"]).astimezone(dt.timezone.utc).date())] = p
    return out


def pruned(points: list[dict], now: dt.datetime) -> list[dict]:
    """Every point of the last WHOLE_DAYS, the last of each day before."""
    limit = now - dt.timedelta(days=WHOLE_DAYS)
    old = [p for p in points if instant(p["at"]) < limit]
    kept = {id(p) for p in last_of_day(old).values()}
    return [p for p in points if instant(p["at"]) >= limit or id(p) in kept]


def short_of_a_source(day: dt.date, p: dict, days: list) -> bool:
    """Whether a day near this one read more sources. A point that does not say (None) proves nothing either way."""
    known = [q["unread"] for d, q in days if abs((d - day).days) <= AROUND and q.get("unread") is not None]
    return p.get("unread") is not None and p["unread"] > min(known)


def series(points: list[dict], now: dt.datetime) -> list[dict]:
    """Per figure its value each day. A day whose reading missed a source that the days around it had is null: the fall it
    would show did not happen. Only the days around count, so a source gone for good stops hiding the rest."""
    since = now.date() - dt.timedelta(days=DAYS - 1)
    by_day = {k: p for k, p in last_of_day(points).items() if k[1] >= since}
    out = []
    for reading, figure, group, title, unit, better in SERIES:
        days = sorted((day, p) for (r, day), p in by_day.items() if r == reading)
        values = [[day.isoformat(), None if short_of_a_source(day, p, days) else p["figures"].get(figure)]
                  for day, p in days]
        if any(v is not None for _, v in values):
            out.append({"key": f"{reading}.{figure}", "group": group, "title": title, "unit": unit, "better": better,
                        "points": values})
    return out


def lines(path: Path) -> list[dict]:
    """The JSON lines of a file, those cut short or not ours left out."""
    out = []
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        try:
            row = json.loads(line)
            instant(row["at"])
            out.append(row)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def first_points(out: Path) -> list[dict]:
    """The tower's own history.jsonl, written since before this script: its counts are the start of the queues.
    That file does not say which sources were read: `unread` is None."""
    got = []
    for row in lines(out / "history.jsonl"):
        c = row.get("counts")
        if isinstance(c, dict):
            got.append({"reading": "tower", "at": instant(row["at"]).isoformat(timespec="seconds"), "unread": None, "figures": {
                "open": sum(n for k, n in c.items() if k != "branch"), "ready": sum(c.get(k, 0) for k in READY),
                "held": c.get("hold", 0), "red": c.get("ci_red", 0)}})
    return got


def replace(path: Path, text: str) -> None:
    """Whole or not at all: the history is the one file here that cannot be read again."""
    draft = path.with_suffix(path.suffix + ".new")
    draft.write_text(text, encoding="utf-8")
    os.replace(draft, path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", help="not read: run_all.py gives it to every script")
    ap.add_argument("--out", default=str(Path(__file__).parent.parent / "data" / "readings"))
    out = Path(ap.parse_args().out)
    store = out / "trends.jsonl"
    started = store.exists()
    stored = [p for p in lines(store) if p.get("reading") in FIGURES and isinstance(p.get("figures"), dict)] \
        if started else first_points(out)
    points = stored
    if started:     # the first version wrote 0 on the points it took from history.jsonl, which reads as « all sources read »
        taken = {p["at"] for p in first_points(out)}
        points = [{**p, "unread": None} if p["reading"] == "tower" and p["at"] in taken else p for p in points]

    found, left_out = [], []
    for reading in FIGURES:
        try:
            doc = json.loads((out / f"{reading}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        p = point(reading, doc) if isinstance(doc, dict) else None
        if p:
            found.append(p)
        else:
            left_out.append(reading)
    again = {(p["reading"], instant(p["at"])): p for p in found}    # a reading kept already, its figures counted as today
    points = [again.get((p["reading"], instant(p["at"])), p) for p in points]
    new = newer(points, found)
    kept = pruned(points + new, NOW)
    out.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in kept)
    if started and points == stored and len(kept) == len(points) + len(new):
        with store.open("a", encoding="utf-8") as f:
            f.write("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in new))
    else:
        replace(store, text)
    replace(out / "trends.json", json.dumps({"schema": SCHEMA, "at": NOW.isoformat(timespec="minutes"), "days": DAYS,
                                             "series": series(kept, NOW), "left_out": left_out}, ensure_ascii=False, indent=1))
    print(f"trends: {len(new)} new point(s), {len(kept)} kept" + (f"; no figure from {', '.join(left_out)}" if left_out else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
