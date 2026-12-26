# machine_state.py

This machine under load: how busy it was over the last 24 hours, what weighs the most now, and the test runs that
work, look stuck, or whose starter is gone. The Machine view draws it. It stops nothing and proposes no command.

```
python machine_state.py                  # reads data/collect.json, writes data/readings/machine.json
python machine_state.py --config other.json --out elsewhere
python -m unittest test_machine_state    # the rules, no command run
```

| Part | What it shows | Read from |
|---|---|---|
| `history` | per hour, the processor's median and the memory's highest; over the window, the share of the samples at or above the limits | the samples another tool writes |
| `now` | the newest sample, and its programs put together by family | the same, when it is less than `stale_minutes` old |
| `runs` | each test run: its label, its state, its age, its programs, its memory, its process id | this machine's list of processes, read twice |
| `extensions` | per extension named in the settings: the copies the sessions opened, their memory, its calls and the last one | the same list of processes, and the sessions' transcripts |

About 15 seconds, no network; up to `use_seconds` more while transcripts are read for the first time.

## The states of a run

| State | Means |
|---|---|
| `working` | its programs used the processor between the two reads, or it is younger than `stuck_minutes` |
| `stuck` | it is older than that and none of its programs used the processor between the two reads: it may also be waiting for something slow |
| `alone` | the program that started it has ended. This also happens to a run detached on purpose |

A run started by another one is part of it. A shell or an `ssh` whose command line holds a test's words is not a run.

## The samples

`machine.samples` names files of one JSON object per line, `{date}` standing for the UTC day (`2026-01-10`):

```
{"at": "2026-01-10T12:00:00Z", "cpu": {"pct": 50}, "memory": {"committed_pct": 60, "available_mb": 8000},
 "processes": {"count": 400, "owners": [{"kind": "other", "name": "browser", "count": 9, "cpu_pct": 1.0, "rss_mb": 900}]}}
```

`kind` may also be `session`, `mcp`, `docker` or `rest`: each is one family. Without `machine.samples` the runs are
still read, and the view says that the history is not.

## Settings

Under the optional `machine` key: `samples`, `hours` (24), `high_cpu` (85), `high_memory` (90), `stale_minutes` (15),
`top` (8 families), `watch_seconds` (8, between the two reads), `stuck_minutes` (60), `timeout` (90), and `runs`:
`[{label, match, helper}]`, regular expressions tried in order on each command line. Given, it replaces the default
list (Python, web and Node tests, browsers without a window). A `helper` is said only once its starter is gone.

## The extensions

`extensions`: `[{label, match, tool}]`. `match` finds a copy's command line (what a copy starts is part of it); `tool` finds the name
of its server in the transcripts, `mcp__<server>__<tool>`. `transcripts` is a glob of those files. A pass reads what was added since the
one before, for `use_seconds` (45) at most, and keeps its count in `extension_use.json` beside the readings: a number per day and
server, never a word of a transcript nor its name. « unused » is no call in `unused_days` (30), and is said only once the whole window was
read; until then the use is unknown. Calls alone are counted: an extension that only brings skills or hooks may serve without any.

## What it never writes

A command line, a path, a session's id. The reading holds labels, figures, names of programs and process ids.
