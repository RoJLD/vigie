# departures.py

The departures board of the Flux view: per active repository, the queue of its pull requests, how long one takes to be
merged, how long its tests wait and last, and which of two causes slows it.

```
python departures.py              # reads data/collect.json and tower.json, writes departures.json
python departures.py --config other.json --out elsewhere
python -m unittest test_departures     # the rules, no network
```

Run `tower.py` first: the repositories read are those it saw with an open pull request, or with a merge yesterday or
today (the open ones alone when several GitHub hosts are set). GitHub only.

## What it tells apart

| Sign | Reads as | Reason code |
|---|---|---|
| the tests wait, whatever they last | a lack of room for the tests: add a machine, or run fewer | `no_room` |
| the tests last long | split or shorten the tests | `long_tests` |
| many ready pull requests change a file another one changes | a repository, or a file, that everyone goes through | `same_files` |
| more pull requests come in than go out | the queue will be longer tomorrow | `grows` |
| slow to merge, none of the above | not measured here (a person, a hold) | `slow` |

A long queue alone proves nothing: only these signs together say whether splitting a repository would help.

**Stuck**: from opening to merge 2 h or more (median), or 1 test run in 10 waits 1 h or more, or the tests last 30 min
or more (median). **To watch**: 30, 20 and 10 min, or 4 ready pull requests in 10 that cross, or 10 more in than out.
These come from one owner's repositories, where most merge within minutes: set your own in `limits`.

## Limits

- The last 60 merged pull requests of each repository, the last commit of each: a test run on an earlier commit is not
  counted. They are the last updated ones: a comment brings an old one back. A pull request that changes more than 50
  files is compared on its first 50.
- Open pull requests are read to the last, 300 at most. Past that `read` is under `open`: the page says how many were
  read and draws the others as not read, and the shares are those of the ones read.
- A commit status has no start. When its description names a duration, the wait is what is left since the commit: it
  also holds the time before the push, so it is an upper bound.
- Where the code host refuses to start the jobs (`ci_unusable`, or « phantom » in the coverage map), its check runs are
  left out; the statuses another CI posts still count.
- Nothing forecasts one pull request: the range that held 8 merges in 10 is given instead. « Emptied in » is the
  queue over the window's pace, if nothing came in.

## Read again while someone looks

The hourly collection writes it. To follow it closer, set `"refresh_minutes": 10` in `data/vigie.json` (and `"python"`
when it is not on the PATH under that name), then start the app again: while the Flux view is in front, the server runs
this collector once its reading is older than that. Off without the setting; one at a time; what the last run said is
in `data/departures.log`.

**What it costs.** Measured: 7 points per repository, of GitHub's 5,000 an hour, so 140 for a pass over 20. The query
asks the host for its own cost and the reading keeps it (`cost`). From it the collector writes `floor_minutes`, the
shortest period that keeps the board under 1,000 points an hour: 9 minutes at 140 points, never under 5. The server
goes no faster, whatever the setting. Under `keep_calls` points left for the hour nothing is asked, and the last reading
stays. One call is given up after a minute.

## Settings, optional key `departures`

| Key | Default | What |
|---|---|---|
| `max_repos` | 20 | the most read in one pass, the longest queues first |
| `days` | 2 | the window of what came in and went out |
| `keep_calls` | 1500 | nothing is asked below this many points left |
| `duration` | `\bin (\d+) s\b` | where a commit status names the seconds of its run |
| `limits` | `lead` 30/120, `wait` 20/60, `run` 10/30 | minutes: to watch, stuck |
| `crossing`, `growth` | 0.4, 10 | to watch |

`shared_files` (the tower's) are left out of the crossings.

## For another page

- A link to one lane: `#flux/<repository>` (`#flux/me/app`, or its short name), on the machine that runs Vigie.
- The reading itself: `departures.json`, in the readings folder. `repo`, `state` and `why` are enough to colour a
  repository elsewhere. It names private repositories: it stays on the machine, never in a published page. `at` says
  how old it is.

## departures.json

```
{ "at", "days", "limits", "cost", "floor_minutes", "errors": ["me/app : non lu"],
  "repos": [{"repo", "url", "state": "stuck|watch|ok", "why": [code], "open", "read", "drafts", "conflicts", "crossing",
             "opened", "closed", "lead": {"median", "low", "high", "n"} | null,
             "tests": {"wait", "wait_high", "run", "n"} | null, "tests_unread", "empty_h" | null}] }     // minutes, but empty_h
```
