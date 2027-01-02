# Open doors

`collect/doors.py` answers: what can be reached from outside, and was it meant to be? It writes `doors.json`
(`vigie.doors/v1`), shown at the top of the Sécurité view. It changes nothing and connects to none of the doors.

## What it reads

| Door | Read from | Compared with |
|---|---|---|
| a name published on the internet | the tunnel's running configuration, a cluster's ConfigMap (`kubectl get`, the only verb passed) | `doors.expected`, then the unit's `exposure` in the inventory, then what the app keeps |
| a port of this machine | another tool's reading, `hub.ports/v1` | the exposure of the app that has that port |

The tunnel is read on the cluster, not in the repository that describes it: a name can be published there and be in no
file. Only names are kept; the service behind a name is an address, and is dropped.

## States

| State | When |
|---|---|
| `gap` | a published name that is not in `expected`, a name that opens all others (`*`), a unit the inventory does not say open to the internet or does not hold, an app at `private_level` or above |
| `late` | an expected name the tunnel no longer publishes, an expected name with no unit, an app listening wider than declared (a firewall may still close it) |
| `unknown` | the inventory was not read |
| `ok` | expected, and declared open to the internet |

A source that did not answer, or a configuration this reader does not fully understand, is listed in `unread`, and none
of its doors is believed.

## What it cannot see

- Names added from the tunnel provider's own dashboard, when the tunnel is managed there: they are not in the ConfigMap.
- A ConfigMap changed and not yet taken by the running tunnel, or the reverse.
- The router, other machines, another tunnel. Name them in `doors.unread`, so that the page says so.
- Whether what is behind a name asks for a sign-in.

## Settings (`doors` in the collectors' config)

| Key | What |
|---|---|
| `tunnel` | `{ "kubectl": "kubectl", "context": null, "namespace": "...", "configmap": "...", "key": "config.yaml" }` |
| `expected` | `[{ "host": "docs.example.org", "unit": "service:docs@cluster", "keeps": 1 }]`; `keeps` is optional |
| `levels` | a JSON file `{ "apps": { "<name>": { "keeps": 1 } } }`, read for units `app:<name>@...`; the higher of this and `expected.keeps` counts |
| `private_level` | 3: from this level on, never on the internet |
| `ports` | the file of a `hub.ports/v1` reading |
| `ports_max_hours` | 48: an older one is said unread |
| `unread` | `[{ "what": "...", "why": "..." }]` |

The inventory is the one of `inventory` ([INVENTORY_STATE.md](INVENTORY_STATE.md)).

```powershell
python collect/doors.py --config data/collect.json --out data/readings
```
