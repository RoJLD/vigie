# ops_state.py

What is merged and not applied on this machine, and whether backups and alerts hold. No model, no write outside
`out/`.

```
python ops_state.py                  # reads config.json, writes out/ops.json and out/ops.html
python ops_state.py --config other.json --out elsewhere
python -m unittest test_ops_state    # the rules, no command run
```

About 40 seconds, most of it the engine's alerts. Run `release_train.py` first: the pins are read from its
`out/release_train.json`.

## What it reads, and from where

It reads this machine only, and computes as little as it can: the engine (`brain`) already knows most of this.

| Area | Line | Read from |
|---|---|---|
| deploy | the engine installed against its last tag and its pins | `brain update --check --json`, `out/release_train.json` |
| deploy | each checkout against its default branch | git, as of the last fetch (never fetches) |
| deploy | the scheduled tasks declared, installed here or not | `brain schedule list` |
| backup | the sealed spool and where it goes | `brain spool status` |
| backup | the vault's health and warnings | `brain health vault` |
| backup | the apps' daily backups | the folders of `backup_dirs` (`<dir>/<app>/<yyyy-mm-dd>/`) |
| backup | the last drills | dated folders of a repository (`drills`) |
| alerts | open alerts per project, the gravest and oldest | `brain alerts --all --quick --json` |
| alerts | whether the alerts pass reaches anybody | `brain schedule list` |

With `ops.cluster`, a Kubernetes cluster is read too, by `kubectl get ... -o json` and `kubectl top nodes` and
nothing else (the code path can pass no other verb):

| Area | Line | Read from |
|---|---|---|
| deploy | nodes that do not answer or are set aside, and how idle or loaded the others are | `get nodes`, `top nodes` |
| deploy | ArgoCD applications out of sync or unhealthy, and how many commits the repository is ahead | `get applications.argoproj.io -A`, a local checkout |
| backup | each Velero schedule: its newest backup, its age and its phase | `get schedules.velero.io`, `get backups.velero.io` |
| alerts | resources that fail a rule of the cluster | `get policyreports.wgpolicyk8s.io -A` |

The output then also holds `nodes` (`{name, ready, schedulable, cpu_pct, mem_pct}`, a reading of the instant) and
`cluster` (its name). A cluster that does not answer reads `unknown`.

Every engine command above is a read: none sends, installs or records. Without `ops.brain` those lines read
« non lu ». A line's `control` names the control of your security matrix it gives evidence for (`controls`, none
by default); the key `page` is for the control this page itself answers: one page that shows each day what holds.

States: `gap` (a protection missing), `late` (something merged or due, not applied here), `unknown` (this machine
cannot say), `ok`.

## Limits

- One machine. A cluster, another PC or a NAS is not asked: name them under `unread` so the page says so. Run it on
  each machine to compare them.
- A checkout's lateness is as of its last fetch; older than `fetch_stale_hours`, it reads `unknown`.
- The engine's text outputs (`schedule list`, `spool status`, `health vault`) are parsed line by line: a change of
  their wording reads `unknown`, never `ok`.
- A fix that is a command of the owner's is not repeated on the page.
- An alert's message is the engine's own text, cut at 200 characters.

## config.json, optional key `ops`

| Key | Default | What |
|---|---|---|
| `brain` | none | `{cmd, cwd}`: the engine's command and its brain's checkout |
| `checkouts` | those of the `git` source | `{path, name, remote}` |
| `fetch_stale_hours` | 24 | |
| `backup_dirs` | [] | folders of daily app backups, `<dir>/<app>/<yyyy-mm-dd>/` |
| `backup_max_days` | 2 | a newest backup older than this is late |
| `drills` | none | `{checkout, ref, path, kinds: {word in the folder name: label}}` |
| `drill_max_days` | 90 | |
| `alerts_shown` | 12 | |
| `cluster` | none | `{kubectl, context, name, repo_checkout, repo_ref}`: a cluster read with `get` and `top` only |
| `node_busy_pct` | 70 | a node above this share of CPU or memory is named as loaded |
| `unread` | [] | `{area, name, note}` |
| `controls` | {} | matrix control per kind of line: `engine`, `checkout`, `spool`, `app_backup`, `drill`, `alerts_pass`, `page` |
| `timeout`, `title` | 180 | |

## out/ops.json

```
{ "at", "title", "machine", "engine_asked", "page_control",
  "areas":  [["deploy", "Fusionné, mais appliqué ici ?"], ["backup", ...], ["alerts", ...]],
  "states": [["gap", "Manque"], ["late", "En retard"], ["unknown", "Non lu"], ["ok", "En ordre"]],
  "counts": {"deploy": {"gap", "late", "unknown", "ok"}, "backup": {...}, "alerts": {...}},
  "lines": [{"area", "kind": "engine|checkout|schedule|spool|vault|app_backup|drill|alerts_pass|alerts|unread",
             "name", "state", "why", "control", ...}],      // extra keys by kind: behind, dirty, age, open, grave, ...
  "worst_alerts": [{"project", "projects" (how many carry it), "level", "subject", "message", "since_days"}] }
```

`lines` is already sorted: area, then the state's order.
