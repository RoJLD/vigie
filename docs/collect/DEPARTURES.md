# departures.py

The departures board of the Flux view: per active repository, the queue of its pull requests, how long one takes to be
merged, how long its tests wait and last, and which of two causes slows it.

```
python departures.py              # reads data/collect.json and tower.json, writes departures.json
python departures.py --config other.json --out elsewhere
python -m unittest test_departures     # the rules, no network
```

Run `tower.py` first: it says which repositories merged yesterday or today. GitHub only.

**Every repository of the owners is named.** One query lists them, with their open pull requests counted. Those that have
some, or merged lately, are read one by one (`repos`); the others are listed (`others`), archived ones included. The page
shows public, private, forked, quiet and archived repositories as five switches, the archived ones off at first. What is
private or a fork stays in the reading of this machine and on its page: no published file carries it.

## The two views

The same reading, as a table or as an airport: one runway per repository, one plane per open pull request. The view last
chosen is kept by the browser. A plane stands where what is proven on its last commit puts it (`zone`):

| Zone | Who |
|---|---|
| `ready`, by the runway | its full tests passed and its last commit was reviewed: nothing else gets there |
| `review`, behind them | its full tests passed, the review is missing, under way, or asks for a change |
| `control`, in the hall | its tests are running |
| `waiting`, behind the hall | no full tests yet (a quick suite alone changes nothing), jobs that wait for a machine, a red result, a conflict |
| `parked`, at the far end | a draft |
| `prototype`, on a pad of its own behind them | a pull request with the label `prototype`, whatever its tests |

The mast over a plane has one light per step, from the bottom: the quick tests (where the repository has some), the full
ones, the review. The card says them in words, and what is missing (`missing`). None of this is the owner's agreement.

**The steps.** `proof` names, by repository, the commit statuses a merge asks for:
`{"me/app": {"quick": ["ci/quick"], "full": ["ci/full"]}}`. A repository that names none: all its published tests are its
full ones. `review` names the commit status that says this commit was read again: success, pending, or failure when
something is to be corrected. It belongs to one commit, so a new push has to be reviewed again. Whoever may write to the
repository may set such a status: it says that somebody wrote it, no more. A review written as a comment is not seen.

**A prototype** is a pull request someone gave the label `prototype` (`gh label create prototype` once per repository):
neither its title nor its branch is guessed. Its plane is unpainted and has no mast; it crosses nobody, and the page
never offers it for merging. Labels that were not read, or not all of them, count as the label: what is not known is
not offered either.

**The runway says whose it is**: two white lines for a public repository, a fence for a private one, two ends for a fork.
The sign and the table say it in words. The hangars at the far end are the repositories without an open pull request.

Past 24 repositories the runways stand in rows of about twenty, one behind the other, the longest queues in front.

**What moves.** When a new reading comes, a plane rolls from where it stood to where it stands now, a new pull request
lands, a merged one takes off in its colour, one that was closed fades. One that was open for less than `fast_minutes`
leaves as a jet with a trail, as long as its own plane: it is only known to be fast once merged, so nothing shows before.
 The white planes play the average pace again.

The hall is as long as the tests last, the strip behind it as long as 1 run in 10 waits. Hovering, clicking or the arrow
keys say the tests by category. The table says the same under each line.
The airport needs WebGL: without it the table stays. Its library (`web/vendor/three-0.187.0.js`, MIT) is loaded only
when the view is opened; `docs/VENDOR.md` says how that file is made. Scrolled out of the frame, it draws nothing.

The plane says how big the pull request is to read: its lines changed, added and removed, without those of the files a
tool writes (`generated`: lock files, `vendor/`, `dist/`, pictures, snapshots).

| Lines changed (`sizes`) | Plane |
|---|---|
| under 50 | a small one with a propeller |
| 50 to 299 | two propellers |
| 300 to 999 | an airliner with two jets |
| 1,000 to 4,999 | a wide one with two decks |
| 5,000 and more | a giant freighter with six jets: it takes the two places of a row |

The colour stays the state's and the lights the steps': the shape says the size and nothing else. The planes are drawn by
`web/planes.js`, of no maker and without a mark. Only the first 50 files of a pull request are read: past them its lines
are said « environ », since a generated file may be left in the count. `sizes` takes four different steps; anything else is
said under the board and the usual ones are kept.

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

**What it costs.** Measured: 8 points per repository read, of GitHub's 5,000 an hour, and about 1 per 100 repositories
listed: 442 for a first pass over 55 with 69 others named, about 150 for the next one. A repository where nothing moved
keeps its row for `keep_minutes`, unless it was touched within the hour or has a test under way. A commit status changes
nothing the list shows: on a repository untouched for an hour, a new one is seen after `keep_minutes`. The query
asks the host for its own cost and the reading keeps it (`cost`). From it the collector writes `floor_minutes`, the
shortest period that keeps the board under 1,000 points an hour: 10 minutes at 160 points, never under 5. The server
goes no faster, whatever the setting. Under `keep_calls` points left for the hour nothing is asked, and the last reading
stays. One call is given up after a minute.

## Settings, optional key `departures`

| Key | Default | What |
|---|---|---|
| `max_repos` | 60 | the most read in one pass, the longest queues first |
| `keep_minutes` | 45 | how long a repository where nothing moved keeps its row; 0: never |
| `proof`, `review` | none; `review`, `*/review` | the commit statuses that prove the full tests, and the review |
| `fast_minutes` | 10 | open for less than this before its merge: it leaves as a jet |
| `prototype` | `prototype` | the labels (globs, any case) of what is not meant to be merged |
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
             "private", "fork", "read_at", "merged": [{"number", "commit", "minutes"}],                            // of the last day
             "prs": [{"number", "title", "opened_at", "state": "free|crossing|conflict|draft", "meets": [number],
                      "zone": "ready|review|control|waiting|parked|prototype", "prototype": bool,
                      "steps": {"quick" | null, "full", "review": "ok|bad|run|wait|none"}, "missing": [code],
                      "size": 0 to 4, "lines", "by_tool", "files", "sure",
                      "tests": {"state": "green|red|running|queued|none|refused", "partial",
                                "cats": [{"name", "total", "done", "bad", "run", "step", "files": [done, all] | null,
                                          "seconds"}]}}]}],
  "others": [{"repo", "url", "private", "fork", "archived", "pushed_at", "open"}] }
```
