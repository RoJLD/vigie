# engine.py

The engine at work: how its guards ran this week, and whether its main branch is green. The Moteur view puts this
beside what other readings already hold (its release in the release train, who calls it in the dependencies, its
alerts and schedules in the operations, the refusals of its guards in the sessions reading).

```
python engine.py                  # reads data/collect.json, writes data/readings/engine.json
python engine.py --config other.json --out elsewhere
python -m unittest test_engine    # the rules, no command run
```

| Part | What it shows | Read from |
|---|---|---|
| `guards` | the runs of the engine's hooks over the window, the slow ones, the categories run the most and the slowest | `brain perf --categories --since Nd --json` |
| `main` | the checks of the main branch's head commit: passed, failed, running, skipped, and the names that failed | the code host, through the `gh` CLI |

Both are reads. A run killed at its timeout is counted only when the engine read the transcripts for it
(`kills_read`); this collector does not ask for that, it is slow.

## Settings

Under the optional `engine` key:

- `brain`: `{"cmd": "brain", "cwd": "/path/to/its/checkout"}`. Absent, `ops.brain` is used; without either the
  guards are not read and the reading says so.
- `repo`: `owner/name` of the engine on the code host, `host` for a GitHub host other than github.com, `branch`
  (`main`). Without `repo` its main branch is not read.
- `days` (7): the window of the guards' timing. `top` (6): categories kept.

## Output

`engine.json`:

```
{ "at": "...", "repo": "owner/name", "branch": "main", "days": 7, "errors": ["..."],
  "guards": {"since": "...", "until": "...", "runs": 0, "slow_s": 10.0, "slow": 0, "kills_read": false, "killed": 0,
             "busiest": [{"hook": "...", "category": "...", "runs": 0, "slow": 0, "killed": 0, "p95_s": 0, "max_s": 0}],
             "slowest": [the same rows, the most slow runs first]},
  "main": {"state": "green|red|running|none", "success": 0, "failure": 0, "running": 0, "skipped": 0,
           "failing": ["..."]} }
```

`guards` and `main` are `null` when they were not read.
