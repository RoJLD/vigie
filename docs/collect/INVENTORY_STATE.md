# Inventory state

`collect/inventory_state.py` answers: for each thing that is supposed to run somewhere, does it run, and at the
version wanted? It writes `inventory.json` (`vigie.inventory/v1`).

The list of what should run is **not here**. It is a private file of yours (an inventory), given as a JSON file or as
a command that prints it. This repository holds the reader only: no machine, service nor network name.

## What it reads

| A unit that is | Read by | States |
|---|---|---|
| a checkout on this machine (`root`) | `git`, never fetching: its head against `origin/<wanted.ref>` | ok, late (n commits behind), unknown (fetch too old, no git there), gap (no folder) |
| deployed by ArgoCD on a named cluster | `kubectl get applications.argoproj.io` (the only verb passed) | ok (Synced and Healthy), late (OutOfSync), gap (Degraded, Missing, or absent), unknown |
| on another machine | that machine's own `inventory.json`, dropped in `readings_dir` | its state when fresh, else unknown |
| anything else | nothing | unknown, and said |

It also lists what a cluster runs that the inventory does not name (`undeclared`), and carries the inventory's own
`unread` list. A machine speaks for its own units only: a reading dropped by machine B cannot change a unit of
machine A.

The exposure (`local`, `lan`, `vpn`, `internet`, `unknown`) is carried as the inventory says it. This script looks
for no address and prints none; the units reached from the internet come first.

## The inventory it expects

```json
{ "units": [
  { "id": "app:notes@laptop", "on": "laptop", "kind": "app", "deployer": "hub", "root": "~/code/notes",
    "wanted": { "kind": "branch", "ref": "main" }, "exposure": "local", "via": "none" },
  { "id": "service:wiki@cluster", "on": "cluster", "kind": "service", "deployer": "argocd",
    "wanted": { "kind": "branch", "ref": "HEAD" }, "exposure": "internet", "via": "tunnel" } ],
  "unread": [ { "what": "the NAS" } ] }
```

For a cluster unit, the part of the id between `:` and `@` is the ArgoCD application's name.

## Settings (`inventory` in the collectors' config)

| Key | What |
|---|---|
| `file` | the inventory, a JSON file |
| `source` | or `{ "cmd": [...], "cwd": "..." }`, a command that prints it |
| `machine` | this machine's name in the units' `on`; absent, the computer's name |
| `cluster` | `{ "on": "the name in on", "kubectl": "kubectl", "context": null }`; absent, no cluster is asked |
| `readings_dir` | a folder of other machines' `inventory.json`, one `<machine>.json` each |
| `reading_max_hours` | 48: an older reading cannot say what runs |
| `fetch_stale_hours` | 24: a checkout not fetched for longer cannot say how late it is |

```powershell
python collect/inventory_state.py --config data/collect.json --out data/readings
python -m unittest discover -s collect -p "test_inventory_state.py"
```

## The reading

```json
{ "schema": "vigie.inventory/v1", "at": "...", "machine": "laptop",
  "counts": { "units": 2, "by_state": { "gap": 0, "late": 1, "unknown": 0, "ok": 1 },
              "by_exposure": { "internet": 1, "vpn": 0, "lan": 0, "local": 1, "unknown": 0 },
              "exposed_not_ok": 1, "by_machine": { "laptop": 1, "cluster": 1 } },
  "units": [ { "id": "...", "name": "...", "on": "...", "kind": "...", "deployer": "...", "wanted": {},
               "exposure": "...", "via": "...",
               "running": { "state": "late", "why": "...", "behind": 3, "branch": "main" } } ],
  "undeclared": [ { "name": "...", "on": "cluster", "state": "ok", "why": "..." } ],
  "unread": [ { "what": "..." } ] }
```

It proposes nothing and applies nothing: each unit names its `deployer`, the tool that would.

## On the page

The Inventaire view lists the units. The Flux view shows the same reading as an arrivals board (`web/arrivals.js`): one
quay per machine, the machine that took the reading first, and per unit its state, what was read, and since when. That
date is `running.since`, with `running.was` the state left: a hub's `hub.units/v1` carries them from one reading to the
next; this collector's own reading does not, and the board then says « non daté ». A line comes first only when a reading
saw its state change in the last 24 hours. The board computes no state and guesses no trip.
