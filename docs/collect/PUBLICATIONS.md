# publications.py

For each repository, its versions and whether each one is really out. No model, no write outside `out/`, and nothing
is created, changed or deleted on a code host: every call is a read.

```
python publications.py                   # reads config.json, writes out/publications.json
python publications.py --config other.json --out elsewhere
python -m unittest test_publications     # the rules, no network
```

Six minutes for 126 repositories and 46 versions on a loaded computer: a handful of calls per version and one per
active repository. `run_all.py` therefore runs it with the slow readings, not at each pass.

It does not read pull requests (`departures.py`, `tower.py`), nor say what waits for a tag (`release_train.py`), nor
what runs on a machine.

## What it answers

- **The repository**: its visibility (`public`, `private`, `internal`), archived or not, a fork or not and of what,
  its default branch.
- **Its last version tags** (`tags`, five by default, by `tag_pattern`): the commit the tag points at, its date, its
  signature (the words of `release_train.py`: `verified`, `signed`, `unsigned`, `light`, `unknown`), and the tag before
  it with its commit, so that a reader can list what one version brought.
- **The release** the code host publishes for the tag: draft, pre-release, date, and each file with its size and its
  digest when the code host gives one. `null` means the code host answered that the tag has no release. Its text is
  not kept.
- **The pull request** whose merge is the tagged commit, when there is one: the trace that a version's pull request
  was merged before its tag. `null` means the code host knows none.
- **The checks** on the tag's commit, for the last `checks` tags (three by default): check runs and commit statuses in
  one list, the last of each name, with its conclusion (`null` while it runs) and when it ended.
- **The packages** the repository publishes in the code host's registry, with their last versions.
- **The deployments** the code host knows, for a repository pushed within `active_days`: environment, ref, commit,
  state, date. Nothing is supposed when there is none.

## Read, or said unread

A value that was not read is absent, and `<field>_unread` beside it says why, in French, for the page. An empty list
or `null` is always an answer of the code host, never a call that failed.

| Field | Unread when |
|---|---|
| `release_unread`, `pull_unread`, `checks_unread` | the code host did not answer; `checks` beyond the last `checks` tags |
| `packages_unread` | the sign-in may not list packages, or the code host did not answer |
| `deployments_unread` | the repository is archived or was not pushed within `active_days`; the code host did not answer |
| `state_unread` (a deployment) | the code host gave the deployment without its state |
| `versions_unread` (a package) | the code host gave the package without its versions |

## Code hosts

| Code host | Read | Access |
|---|---|---|
| GitHub | everything above | the `gh` CLI's sign-in; packages need its `read:packages` scope (`gh auth refresh -s read:packages`), without it they are `packages_unread` and the rest is read |
| Forgejo, Gitea | not yet: the source is listed with why | a read token with `read:repository` and `read:package`, named by `token_env` |
| GitLab | not yet: the source is listed with why | a token with `read_api`, named by `token_env` |

The packages reader follows GitHub's documented API and was not run against a sign-in that may list packages.

## config.json, optional key `publications`

| Key | Default | Meaning |
|---|---|---|
| `tag_pattern` | `^v?\d+\.\d+` | what counts as a version tag |
| `tags` | 5 | the last version tags read per repository |
| `checks` | 3 | of those, how many have the checks of their commit read |
| `active_days` | 30 | deployments are asked only of a repository pushed within this |
| `deployments` | 10 | the last deployments read per repository |
| `package_types` | container, npm, maven, rubygems, nuget, docker | the registries asked |
| `ignore` | none | globs on `owner/name` |
| `workers` | 8 | calls at once |

## out/publications.json

Schema `vigie.publications/v1`. One shape for every code host; `codehost` and `repo` together name a repository.

```json
{
  "schema": "vigie.publications/v1",
  "at": "2026-01-12T10:00+00:00",
  "settings": {"tag_pattern": "^v?\\d+\\.\\d+", "tags": 5, "checks": 3, "active_days": 30, "deployments": 10},
  "sources": [{"name": "GitHub", "type": "github", "count": 1, "error": ""}],
  "repos": [{
    "codehost": "github", "source": "GitHub", "repo": "your-login/project", "url": "https://github.com/your-login/project",
    "visibility": "public", "archived": false, "fork": false, "parent": null, "default": "main",
    "versions": [{
      "tag": "v1.2.0", "commit": "<sha>", "date": "2026-01-10T10:00:00Z", "annotated": true, "signature": "verified",
      "previous": {"tag": "v1.1.0", "commit": "<sha>"},
      "release": {"draft": false, "prerelease": false, "published_at": "2026-01-10T10:05:00Z", "url": "https://...",
                  "assets": [{"name": "project-1.2.0.zip", "size": 1024, "digest": "sha256:..."}]},
      "pull": {"number": 12, "merged_at": "2026-01-10T09:55:00Z", "base": "main"},
      "checks": [{"name": "tests", "kind": "check", "conclusion": "success", "completed_at": "2026-01-10T10:03:00Z"}]
    }],
    "packages_unread": "la connexion gh n'a pas le droit read:packages (gh auth refresh -s read:packages)",
    "deployments": [{"environment": "production", "ref": "v1.2.0", "commit": "<sha>", "at": "2026-01-10T10:06:00Z",
                     "state": "success"}]
  }]
}
```
