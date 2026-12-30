# tokens.py

Each secret deposited on GitHub: where, since when, until when, and whether its last use was refused.

```
python tokens.py                  # reads data/collect.json, writes data/readings/tokens.json
python tokens.py --config other.json --out elsewhere
python -m unittest test_tokens    # the rules, no network
```

A code host gives a secret's name and the day it was set, never whether it still works. A job may also swallow a refusal
and end green. So the log of the last job that used the secret is read too.

## It never holds a value

None can be read from the code host. Of a log, one answer is kept (a refusal was seen, or not), never a line. Of the
accesses' list, the name, the service, the machine, the end and the renewal page are kept; its free texts stay in the file.

## Read from

| What | From |
|---|---|
| the secrets, of the repository and of each environment | the code host through `gh`, whose sign-in must be allowed to list them |
| the last try | the newest completed job that names the secret in a workflow of the default branch, and its log |
| the end | the accesses' list named by `accesses`, through `links` |

About three calls per repository, and more only for those that hold a secret.

## States, worst first

| State | When |
|---|---|
| `refused` | tried since its deposit, and the job's log holds a refusal (401, « Bad credentials »...), even if the job is green |
| `expired`, `soon` | its end is past, or `soon_days` away or less |
| `failed` | the job failed, with no refusal in its log |
| `untried` | no try since its deposit, or no workflow names it |
| `unknown` | a workflow, a run or a log could not be read: never shown as fine |
| `ok` | the job succeeded, with no refusal in its log |

## Settings, under the optional `tokens` key

| Key | Default | What |
|---|---|---|
| `accesses` | none | the list's file, `{"v": 1, "accesses": [{"id", "service", "machine", "ends", "renews", "renew"}]}`: the [Accès](https://github.com/RoJLD/acces) app's own file does |
| `links` | [] | `{repo, environment, secret, access}`: which access a deposited secret is. Leave `environment` out for a repository's own secret. Without a link its end is unknown |
| `soon_days` | 14 | |
| `active_days` | 90 | a repository pushed longer ago is left out |
| `ignore` | [] | `owner/name` |
| `runs_read` | 5 | runs looked at per workflow for one that used the secret |
| `workers` | 8 | repositories read at once |

## Limits

- GitHub only. A Forgejo or GitLab source is said not read. An organisation's secrets and Dependabot's are not read.
- A refusal is found by its words. One in other words is missed; one that comes from another access of the same job is
  counted against each secret that job names.
- Workflows are read by pattern, not by parsing YAML. A secret passed by `secrets: inherit` is not seen used.
- A job is told by its displayed name. One whose name is computed at run time counts as using the secret when it is not
  one of the jobs known not to.
