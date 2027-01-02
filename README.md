# Vigie

The control tower of every project at once: what holds each pull request, what waits for a release, what the CI
really checks, what is merged but not applied, what is backed up. Made for one person with many repositories.

It reads; it never writes to a code host. Collectors write readings as JSON files; Vigie draws them.

```
collectors (scripts)  ->  readings (JSON files)  ->  Vigie's server (/api/readings)  ->  the page
```

## The views

| View | Question it answers |
|---|---|
| Aujourd'hui | How many things wait for me (the Console lists them), what can go now, what is wrong |
| Flux | From written code to running code, stage by stage; the departures board (which repository is stuck, whether its tests lack room or it has grown heavy, and where each pull request's tests are: a table, or an airport in 3D); the flights board (the versions that left, the newest first, and whether each is really out: a published release of a public repository, a public tag announced nowhere, or a private repository's own); the arrivals board (one quay per machine, one line per unit: what runs against what should, and since when a reading saw it so: a table, or a port in 3D with the versions that left on its apron); then repo by repo (sorted, filtered: made for many repos) |
| Goulots | What slows the most, in order, with a remedy and who carries it: another tool's ranking, when one is set |
| Tendances | The same figures day by day: the queues, the time from opening to merge, the checks and protections |
| Sessions | Who works on what right now, which repository the agents crowd, how many things wait for me |
| Pull requests | What holds each one, the gestures ranked by what they free, the convoys and their order |
| Releases | The release train: who waits for a tag, who is late, the pins |
| Versions | Per project: the version being prepared, what it holds, what holds it back, the last tag, and the version wanted and installed on each machine. It shows: nothing there signs, tags or installs |
| Dépendances | Every link read between projects: who waits on a release, who must move together, who carries an old copy, who can go on alone |
| Moteur | The engine many projects call: its release, what its guards did this week, who calls it, its health |
| CI | What the CI really checks per repo, and its load over 7 days |
| Sécurité | The protections in place per repo, against the owner's security matrix |
| Jetons | Each secret deposited on GitHub: where, since when, until when, and whether its last use was refused. Never a value |
| Exploitation | Merged but applied here? Backups, the cluster, the open alerts |
| Machine | How loaded this computer is, which test runs work, look stuck or have lost their starter, what weighs the most |
| Inventaire | What is supposed to run and where, whether it does, the units reached from outside first |
| Réglages | The look, the notifications, where the readings come from |

## Two ways to use it

**The collectors alone**, with Python 3.12 and nothing else to install: they write the readings and one standalone
page per reading (`data/readings/index.html` for the pull requests). See « The collectors » below.

**The app**, with its views, its look and its installation on a computer. Its page and server are built on
a public kit, [app-kit](https://github.com/RoJLD/app-kit): this repository holds the app's own code (`src/`, `web/`,
`collect/`) and names the kit it takes (`kit.json`), never the kit's files (`.gitignore`'s block). With Node 24, pnpm and git:

```powershell
node setup.mjs                    # the plan
node setup.mjs --apply            # lays the kit out of git, installs, builds
node tools/app.mjs open           # http://127.0.0.1:8940/
pnpm test; pnpm typecheck; pnpm lint
```

Set up before 2026-12-29, from another address of the kit? Once: `node tools/app.mjs stop`, `git pull`,
`node setup.mjs --apply`. Then `node tools/app.mjs update` works as before.

Started without the hub, the app asks GitHub for a new version when it starts, then once a day. It takes nothing by itself:
its page says what is new, with a button, « Mettre à jour et relancer », on that computer.

## Where the readings come from

Vigie looks for `tower.json`, `coverage.json`, `release_train.json`, `runners.json`, `security.json`, `ops.json`,
`sessions.json`, `dependencies.json`, `engine.json`, `tokens.json`, `inventory.json`, `doors.json`, `machine.json` and `departures.json` in one folder, the first of
(`publications.json`, each version and whether it is really out, is written there too:
[docs/collect/PUBLICATIONS.md](docs/collect/PUBLICATIONS.md); `trends.json`, a few figures of each reading day by day:
[docs/collect/TRENDS.md](docs/collect/TRENDS.md)):

1. the environment variable `VIGIE_READINGS`;
2. `readings` in `data/vigie.json` (this machine's setting; `data/` is out of git);
3. `data/readings` in this folder.

A reading that is missing is said in the page (Réglages), never guessed.

The state of the units (the Inventaire view) may be computed by another tool that writes the same shape
(`hub.units/v1`): name its file in `VIGIE_UNITS`, or in `units` of `data/vigie.json`. It is read when it is there and
less than `units_max_hours` old (6); otherwise the view shows this repository's own `inventory.json`. When an
`index.json` beside it lists that file (`{readings: {name: {file, at, ok}}}`), its date and its `ok` are believed
over the file's own: a reading whose last run failed is not shown. The
collection runs that tool's command in place of `inventory_state.py` when `inventory.elsewhere` names one
(`{"cmd": [...], "cwd": "..."}`), and falls back to it when the command fails.

The Sécurité view starts with the open doors: what can be reached from the internet, or wider than declared, against
the list of what may be ([docs/collect/DOORS.md](docs/collect/DOORS.md)).

The Goulots view shows a ranking of bottlenecks written by another tool: name its file in `VIGIE_BOTTLENECKS`, or in
`bottlenecks` of `data/vigie.json`. Vigie ranks nothing itself; the shape it reads is in `docs/collect/BOTTLENECKS.md`.

## What waits for you

Vigie shows how many things wait for you and a link; the Console, another app, lists them.
Vigie's server asks the Console for its figure (`GET /api/waiting`) each time a page is opened and each minute after,
and keeps nothing of it. The Console is looked for at `http://127.0.0.1:8930/`, or at the address in `VIGIE_CONSOLE`,
or in `console` of `data/vigie.json`. When it does not answer, the page says so and shows « ? », never zero.

The figure is the Console's own, so it covers what the Console covers: the one project it is set to read.

## Asking for merges

On this machine only, and off by default: pick pull requests on the departures board, read a preview, confirm. Vigie
writes the request in a folder and merges nothing; another tool does it. `docs/MERGES.md` has the setting and the files.

## The collectors

They are in `collect/`: Python, standard library only, the `gh` CLI for GitHub, `kubectl` (read only) when a cluster
is named. They read the code hosts and this machine; they write nothing outside the readings folder.

```powershell
Copy-Item collect\config.example.json data\collect.json   # once, then fill it in: your code hosts, your holds
python collect/run_all.py                                 # everything, a few minutes
python collect/run_all.py --fast                          # without the two slow ones (CI load, security)
python -m unittest discover -s collect -p "test_*.py"     # their rules, no network
```

`data/collect.json` is this machine's setting and holds everything personal; nothing personal is in the code. Its keys
are described in `docs/collect/` (one file per collector) and, for the pull requests, below:

| Key | What |
|---|---|
| `sources[]` `type: github` | `owners` (users or organisations), optional `host`. Uses the `gh` CLI's own sign-in. |
| `type: forgejo` | `url`, `repos` (`owner/name`), `token_env`: the NAME of the environment variable holding a read token. Works for Gitea too. |
| `type: gitlab` | `url`, `token_env`, `scope` (`created_by_me`, `assigned_to_me`, `all`). |
| `type: git` | `checkouts[]` `{path, name, remote, github}`, `max_age_days`, `ignore_branches` (globs). Never fetches. |
| `holds[]` | `{match, who, reason, until_tag}`: a gesture someone owes. With `until_tag`, the hold lifts once that tag exists on the code host the pull request comes from; a host that does not answer keeps the hold. |
| `ci_unusable[]` | `{match, reason}`: repos whose CI result means nothing today. |
| `shared_files[]` | globs of files every pull request writes: they do not make two pull requests overlap. |

`collect/release_impact.py` answers one more question from the command line, for any range of tags: which contracts
of a provider a release changes, and which consumers call them. `collect/dependencies.py` gathers every link it can read between projects (those calls, the versions each
repository copies, a map of live uses, a registry's pairs, what a person declares) into one reading, which the
Dépendances view draws: an overview, then one project at a time (`docs/collect/DEPENDENCIES.md`).

`collect/sessions.py` also shows the lots: how many open pull requests each repository carries, whole and per zone of
files, against the ceiling its owner wrote. Vigie holds no ceiling and counts no lot itself. The optional setting
`sessions.lots` names a command, a list of words run with no shell, and the folder to run it from; it prints a JSON
list of `{repo, read, whole: {cap, lots, pulls}, zones: [{name, cap, lots, pulls}]}`. A `cap` that is absent means no
ceiling, so nothing is over; a `cap` that is there and is not a whole number is shown as a ceiling that could not be
read, never as « no ceiling »; a repository with `read` false, or with no line that holds a count, is shown as
unknown, never as under its ceiling. The command must exit 0 and print that list and nothing else: any other exit,
even with the list printed, is a command that failed, which the page says. It has its own time limit
(`sessions.lots_timeout`, 60 seconds), so that it never holds the sessions back. Its first word is looked up on the
PATH of whoever runs the collector, which for a scheduled task may not be the terminal's: a whole path is safer there.
Without the setting the block is not drawn.

Not done yet: the Forgejo and GitLab adapters are written from their API documentation and have not run against a
live server.

The one library of the page, three.js, is in `web/vendor/`: `docs/VENDOR.md` says where it comes from and how to make the
file again, byte for byte.

### On a schedule

```powershell
python collect/schedule.py            # the plan: what would be set, what is there now
python collect/schedule.py --apply    # every hour, on this machine, while you are signed in
python collect/schedule.py --remove   # stop it: the readings stay
```

The task runs `run_all.py --auto`: the pull requests, the sessions and the rest each time, the three costly readings
(CI coverage, CI load, security) only once one of them is six hours old. A pass never starts over another one, and a script that failed is named in the page
(Aujourd'hui and Réglages). A script still running after 45 minutes is stopped, counted as failed, and the next one
runs; a pass cut short is said too, with the script it was at.

The hours missed while the computer slept are made up for by one pass, never one each. It begins some minutes after the
wake: Windows waits first (ten minutes unless it is set otherwise), then the pass waits for two minutes awake in a row,
as every scheduled pass does. When the hour comes less than thirty minutes after that pass began, it is not done again.
On battery, none is started.

The task opens no window (`collect/windowless.py`) and
its result is the pass's own: 0, 1 when a script failed, 3 when another pass was running. What the last pass printed is
in `data/collect.log`. A task set before this keeps its old settings: `python collect/schedule.py` says when it does not
make up for a missed hour, and `--apply` sets it again. Elsewhere than Windows it prints the crontab line and sets nothing.

## What never enters this repo

- A real reading: they name private repositories and where each is least protected. Tests use made-up ones.
- A token: collectors read them from environment variables the owner sets.
- A backlog, a journal or a decision log: this repository holds the code only. Whoever runs Vigie keeps their
  settings and readings in `data/`, which git ignores, and tracks their work wherever they track the rest.

The server sends the readings with `Cache-Control: no-store`, and cut down (`src/readings.ts`): no sensitive path, no
raw alert message. The page keeps none of them on the device: with its server off it says so and shows nothing old.
