# dependencies.py

Every link that can be read between projects, its kind, and whether it holds anybody back. It answers: who waits on
whom, who must move together, who merely carries an old copy, and who can go on alone.

```
python dependencies.py                  # reads data/collect.json, writes data/readings/dependencies.json
python dependencies.py --config other.json --out elsewhere
python -m unittest test_dependencies    # the rules, nothing is run
```

A link runs from the provider to who depends on it. It recomputes nothing another tool already knows.

| Kind | What it is | Read from | Its state |
|---|---|---|---|
| `calls` | the consumer calls the provider's commands | `release_impact.py`, git only (settings key `release_impact`) | `waits` when the release to come changes or removes a command it calls, else `free` |
| `pin` | the repository copies a version of the provider | one file of each repository, through the `gh` CLI (`dependencies.pins`) | `drift` when the copy is older than the latest, else `free`; `unknown` when the latest was not read |
| `live` | a part uses another at run time | a map somebody else computes (`dependencies.map`) | `together` |
| `contract` | two parts share a contract, such as a topic of a bus | the same map | `free` |
| `pair` | a public copy of a private repository | a registry of projects (`dependencies.registry`) | `together` |
| `declared` | what a person wrote because no file says it | `dependencies.links` | `together` when its `kind` is `together` or its reason says « ensemble », else `unknown` |

Only `waits` and `together` hold a project. A late copy holds nobody: it is drift, to catch up when its owner wants.

## Settings

Under the optional `dependencies` key; every source is optional, and one that is absent is listed in `unread`.

```json
"dependencies": {
  "pins": [{"provider": "owner/kit", "name": "kit", "file": "kit.json", "path": "kit_version", "latest_file": "VERSION"},
           {"provider": "owner/engine", "name": "engine", "file": "config.json", "path": "engine.pin", "latest_tag": "v\\d+\\.\\d+\\.\\d+"}],
  "map": {"cmd": ["python", "build.py", "--json"], "cwd": "/path/to/the/map", "types": ["uses", "bus"], "state": "today"},
  "registry": {"cmd": ["engine", "projects", "--json"], "cwd": "/path", "pair_suffix": "-app"},
  "aliases": {"another-name": "project"},
  "links": [{"from": "library", "to": "an-app", "why": "pinned by tag, read on 2026-01-10"}]
}
```

- `pins[]`: `file` is read at the root of each repository the coverage map last listed (run `coverage.py` first);
  `path` is a dotted path in that JSON file. `latest_file` is a file of the provider holding its current version,
  `latest_tag` a pattern its version tags match.
- `map`: the command prints `{generated, nodes: [{id, label}], links: [{source, target, type, state, label}]}`. A type
  named `bus` is a contract; the other types kept are live uses, read as « `source` uses `target` ».
- `registry`: the command prints `{projects: [{name, repos: [...]}]}`.
- A measured link replaces a declared one between the same two projects.

## Limits of the reading

- Code dependencies (packages, container images, shared CI templates) are not read.
- Versions copied are read in the repositories of the `github` sources only, and in one file each.
- The map and the registry are taken at their word, with the date they give.
- Two names of one project are two nodes until `aliases` says otherwise.

## Output

`dependencies.json`:

```
{ "at": "...", "kinds": [[key, label]], "states": [[key, label]],
  "release": {"provider": "...", "range": "v1..main", "files": 0, "consumers": 0, "missing": []},
  "unread": ["..."],
  "counts": {"nodes": 0, "links": 0, "alone": 0, "waits": 0, "together": 0, "drift": 0, "free": 0, "unknown": 0},
  "nodes": [{"id": "...", "label": "...", "needs": 0, "feeds": 0, "held": "waits|together|drift|free|none"}],
  "links": [{"from": "provider", "to": "dependent", "kind": "...", "state": "...", "detail": "...", "source": "...",
             "at": "...", "weight": 1}] }
```

`held` is the worst state among the links a project depends on; `none` when it depends on nothing that was read.
