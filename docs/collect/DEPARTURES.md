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

## The two views

The same reading, as a table or as an airport: one runway per repository, one plane per open pull request. The view last
chosen is kept by the browser. A plane stands where its tests put it (`zone`):

| Zone | Who |
|---|---|
| `ready`, by the runway | its tests passed, or its repository has none |
| `control`, in the hall | its tests are running |
| `waiting`, behind the hall | no result yet, jobs that wait for a machine, a red result, or a conflict |
| `parked`, at the far end | a draft |

The hall is as long as the tests last, the strip behind it as long as 1 run in 10 waits. The light over a plane is the
state of its tests; hovering, clicking or the arrow keys say them by category. The table says the same under each line.
The airport needs WebGL: without it the table stays. Its library (`web/vendor/three-0.187.0.js`, MIT) is loaded only
when the view is opened; `docs/VENDOR.md` says how that file is made.

The plane says how big the pull request is to read: its lines changed, added and removed, without those of the files a
tool writes (`generated`: lock files, `vendor/`, `dist/`, pictures, snapshots).

| Lines changed (`sizes`) | Plane |
|---|---|
| under 50 | a small one with a propeller |
| 50 to 299 | two propellers |
| 300 to 999 | an airliner with two jets |
| 1,000 to 4,999 | a wide one with two decks |
| 5,000 and more | a giant freighter with six jets: it takes the two places of a row |

The colour stays the state's and the light the tests': the shape says the size and nothing else. The planes are drawn by
`web/planes.js`, of no maker and without a mark. Only the first 50 files of a pull request are read: past them its lines
are said « environ », since a generated file may be left in the count.

### The tests of a pull request

- The jobs the code host runs (check runs) are read one by one, while they run too, and gathered by their name into
  `categories` (`[[name, regular expression], ...]`, the first that fits; the others are « Autres vérifications »).
- Jobs left and not one under way: they wait for a machine (`queued`, an amber light). It is the lack of room this board
  looks for, so it is never shown as tests running.
- A commit status is a category of its own, under the name `status_names` gives it (`{"ci/quick": "Suite courte"}`), else
  its context. While it is pending, a text of the form « step 3 of 7: The bus's tests, 12 of 40 files » is read as where
  the run is; any other text is not guessed.
- `not_tests` (globs, `["*review*"]`) are the statuses that test nothing.
- Where the host refuses to start the jobs, they are not shown: « Tests refusés ».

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

**What it costs.** Measured: 8 points per repository, of GitHub's 5,000 an hour, so 160 for a pass over 20. The query
asks the host for its own cost and the reading keeps it (`cost`). From it the collector writes `floor_minutes`, the
shortest period that keeps the board under 1,000 points an hour: 10 minutes at 160 points, never under 5. The server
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
| `categories`, `status_names`, `not_tests` | see above | how a check becomes a category |
| `sizes`, `generated` | 50, 300, 1000, 5000; see above | which plane a pull request gets |

`shared_files` (the tower's) are left out of the crossings.

## For another page

- A link to one lane: `#flux/<repository>` (`#flux/me/app`, or its short name), or to one pull request:
  `#flux/<repository>/<number>`, on the machine that runs Vigie.
- The reading itself: `departures.json`, in the readings folder. `repo`, `state` and `why` are enough to colour a
  repository elsewhere. It names private repositories: it stays on the machine, never in a published page. `at` says
  how old it is.

## departures.json

```
{ "at", "days", "limits", "sizes", "cost", "floor_minutes", "errors": ["me/app : non lu"],
  "repos": [{"repo", "url", "state": "stuck|watch|ok", "why": [code], "open", "read", "drafts", "conflicts", "crossing",
             "opened", "closed", "lead": {"median", "low", "high", "n"} | null,
             "tests": {"wait", "wait_high", "run", "n"} | null, "tests_unread", "empty_h" | null,          // minutes, but empty_h
             "prs": [{"number", "title", "opened_at", "state": "free|crossing|conflict|draft", "meets": [number],
                      "zone": "ready|control|waiting|parked",
                      "size": 0 to 4, "lines", "by_tool", "files", "sure",
                      "tests": {"state": "green|red|running|queued|none|refused", "partial",
                                "cats": [{"name", "total", "done", "bad", "run", "step", "files": [done, all] | null,
                                          "seconds"}]}}]}] }
```
