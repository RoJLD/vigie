# sessions.py

Who works on what right now, and where the work piles up. It answers the question a queue of pull requests does not:
several agents work at once, so which repository are they crowding.

What waits on the owner is not listed here: the Console lists it, and Vigie shows its figure and a link (README.md,
« What waits for you »).

```
python sessions.py                  # reads data/collect.json, writes data/readings/sessions.json
python sessions.py --config other.json --out elsewhere
python -m unittest test_sessions    # the rules, no command run
```

It asks the engine (`brain`) and computes as little as it can.

| Part | What it shows | Read from |
|---|---|---|
| sessions | each session that has not ended: title, state, minutes of silence, how full its context is, the items it holds, the pull requests it opened | `brain sessions --hours N --no-briefs --json` |
| repos | per repository, the live sessions with a pull request still open there, against the ceiling `per_repo` | the same, and `tower.json` for what is still open |
| shared | an item or an open pull request that two live sessions or more hold at once | the same |
| queue | two counts for the Moteur view: the entries the engine holds for the owner in all projects, and what its guards refused; no entry is kept | `brain queue --all --json` |

Both commands are reads: none answers, starts or stops anything.

## Settings

Under the optional `sessions` key of the settings file:

- `brain`: `{"cmd": "brain", "cwd": "/path/to/its/checkout"}`. Absent, `ops.brain` is used; without either nothing is
  asked and the reading says so.
- `hours` (12): the window asked of the engine.
- `live_minutes` (180): a session quiet for longer no longer counts as working.
- `per_repo` (0, none): a ceiling its owner chooses; more live sessions than this with an open pull request in one
  repository is then shown as over it. Without it the view counts and judges nothing.

## Limits of the reading

- A session's report names every pull request it opened. Which are still open comes from `tower.json`: run `tower.py`
  first (`run_all.py` does). Without it every pull request counts and `open_known` is false.
- The files a session is writing are not known here: a pile-up is counted in pull requests per repository.
- It reads this machine's sessions only.
- The reading holds titles of sessions. It stays in `data/`, out of git, like every
  reading; the tests use invented ones.

## Output

`sessions.json`:

```
{ "at": "...", "states": [[key, label]], "settings": {hours, live_minutes, per_repo},
  "open_known": true, "errors": ["..."],
  "counts": {"running": 0, "idle": 0, "stale": 0, "ended": 0, "live": 0, "blocked": 0},
  "sessions": [{"title": "...", "name": "...", "role": "...", "parent": "...", "state": "running|idle|stale",
                "quiet_min": 0, "live": true, "ctx_pct": 40, "blocked": false, "items": ["..."],
                "prs": [{"repo": "owner/name", "number": 1, "url": "...", "open": true}], "repos": ["owner/name"]}],
  "repos": [{"repo": "owner/name", "sessions": ["..."], "n": 2, "prs": 3, "over": false}],
  "shared": [{"kind": "item|pr", "what": "...", "sessions": ["...", "..."]}],
  "queue": {"total": 0, "refusals": {"total": 0, "days": 28, "by": [{"project": "...", "n": 0}]}} }
```

`sessions` and `queue` are `null` when the engine did not answer.
