# trends.py

A few figures of each reading, kept over time. No call to any code host: it reads the other scripts' files.

`run_all.py` runs it at the end of each pass. It adds one line to `trends.jsonl` per reading that is newer than the
last one kept, then writes `trends.json`, which the Tendances view draws.

- **One value a day**, the last reading of the day (UTC), over 90 days. Every point is kept for 30 days, then the last of each day.
- **A reading that did not run leaves no point**, and a day that read fewer sources than a day less than a week away is `null`: the page
  draws a hole, never a fall that did not happen.
- **The commits that wait for a version** leave out the repositories that stopped tagging (`lapsed`).
- **The pull requests merged in a day** are at most 60 per repository, what `departures.py` reads.
- **The time from opening to merge** is the median over the pull requests merged in the 24 hours before the reading, all
  repositories read by `departures.py` together. A day without a merge has no value.
- The first run starts from `history.jsonl`, which `tower.py` wrote until this script existed. That file is left as it is.
- `trends.jsonl` is the one file of the readings folder that cannot be made again: back it up if the past matters.

```
trends.jsonl   {"reading", "at", "unread" (sources in error, null when the point does not say), "figures": {name: number}}
trends.json    {"schema": "vigie.trends/v1", "at", "days",
                "series": [{"key": "tower.open", "group", "title", "unit", "better": "down|up",
                            "points": [["2026-01-10", 12], ["2026-01-11", null]]}],
                "left_out": [readings present whose figures could not be taken]}
```
