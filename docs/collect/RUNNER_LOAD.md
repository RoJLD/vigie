# runner_load.py

Where the CI jobs ran over the last days, how long they waited and how long they took. No model, no write outside
`out/`.

```
python runner_load.py                  # reads config.json, writes out/runners.json and out/runners.html
python runner_load.py --config other.json --out elsewhere
python -m unittest test_runner_load    # the rules, no network
```

About a minute and 250 API calls for 50 repositories. Run `coverage.py` first: a repository whose every workflow is
refused before a step is then counted from its run list alone, without reading its jobs.

## What it answers

- **Which runners carry the load?** Per pool (the code host's hosted runners by label, each self-hosted runner by name):
  jobs, busy minutes, their share, the wait before a job starts (median, and what 1 job in 10 exceeds), minutes per day.
- **Is a pool short of runners?** When 1 job in 10 waits longer than `slow_wait_seconds`.
- **Which jobs cost the most time?** Grouped by repository and job name: runs, total, median and longest duration.
- **Per repository**: runs, runs refused before any step, jobs, minutes, wait.
- **What counts on the plan**: minutes of private repositories on hosted runners, weighted by system (`weights`).
  An estimate from job timings, not the invoice.

## Limits

- GitHub only. Runners of another code host, of a cluster or of a machine's local CI are not read: name them under
  `unread` so the page says what it leaves out.
- A job's wait is its start minus its creation: a job held by a `needs:` or a concurrency group waits without any
  runner being short.
- Per repository, the jobs of the newest `runs_per_repo` runs of the window are read; the row says how many older
  runs were left out.
- It says nothing of a machine's own load (CPU, memory): a PC saturated by something other than CI jobs does not
  show here.

## config.json, optional key `runners`

| Key | Default | What |
|---|---|---|
| `days` | 7 | the window read |
| `runs_per_repo` | 25 | newest runs whose jobs are read, per repository |
| `slow_wait_seconds` | 120 | beyond this for 1 job in 10, the pool is short |
| `weights` | ubuntu 1, windows 2, macos 10 | what a hosted minute counts for a private repository |
| `unread` | [] | `{name, note}`: pools this cannot read, listed on the page |
| `include_forks`, `ignore`, `workers`, `title` | | as in the other views |

## out/runners.json

```
{ "at", "title", "settings": {"days", "runs_per_repo", "slow_wait_seconds"},
  "days": ["2026-12-19", ...],                       // the window, oldest first: the axis of every per_day
  "sources": [{"name", "type", "count", "error"}], "unread": [{"name", "note"}],
  "total": FIGURES, "refused": 311,
  "pools": [{"name", "kind": "hosted|self", "online", "busy_now" (null for hosted), ...FIGURES}],
  "repos": [{"source", "repo", "url", "private", "runs", "queued", "refused", "unread_runs", ...FIGURES}],
  "heaviest": [{"repo", "job", "pool", "runs", "minutes", "median", "longest"}] }   // minutes

FIGURES = {"jobs", "running", "minutes", "billed", "wait_median" (s), "wait_p90" (s), "short", "per_day": [minutes]}
```

`pools`, `repos` and `heaviest` are already sorted, the most minutes first.
