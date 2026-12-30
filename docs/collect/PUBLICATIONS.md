# publications.py

For each repository, its versions and whether each one is really out. No model, no write outside `out/`, and nothing
is created, changed or deleted on a code host: every call is a read.

```
python publications.py                   # reads data/collect.json, writes data/readings/publications.json
python publications.py --config other.json --out elsewhere
python -m unittest test_publications     # the rules and what a failed call leaves, no network
```

Some minutes for a hundred repositories on a loaded computer: a handful of calls per version and one per active
repository. `run_all.py` therefore runs it with the slow readings, not at each pass.

A source that fails or answers only in part keeps its own repositories of the reading already there, says since
when in `kept_from`, and the script ends in error. The other sources are written fresh: one source in trouble never
holds back another's reading, and a poorer reading never replaces a whole one.

It does not read pull requests (`departures.py`, `tower.py`), nor say what waits for a tag (`release_train.py`), nor
what runs on a machine.

## What it answers

- **The repository**: its visibility (`public`, `private`, `internal`), archived or not, a fork or not and of what,
  its default branch.
- **Its last version tags** (`tags`, five by default, by `tag_pattern`): the commit the tag points at, its date, its
  signature (the words of `release_train.py`: `verified`, `signed`, `unsigned`, `light`, `unknown`), and the tag before
  it with its commit, so that a reader can list what one version brought. « Before » is by the date the tag was made (the tagged commit's for a lightweight tag), among the tags of the same
  family (`kit-v1.2.0` follows a `kit-v…`), not by version number: a fix tagged on an older line after a newer
  version follows that newer version. A tag that points at another tag, a tree or a file is left out. Older tags
  are asked only while the versions wanted are not all there, a thousand tags at most; on Forgejo every tag is
  read, five hundred at most, and beyond that no version is given.
- **The release** the code host publishes for the tag: draft, pre-release, date, and each file with its size and its
  digest when the code host gives one. `null` means the code host answered that the tag has no release. Its text is
  not kept.
- **The pull request** whose merge is the tagged commit, when there is one: the trace that a version's pull request
  was merged before its tag. `null` means the code host knows none, as for a tag on a commit pushed after the merge.
- **The checks** on the tag's commit, for the last `checks` tags (three by default): check runs and commit statuses in
  one list, with their conclusion (`null` while it runs) and when it ended. Of two runs of one check of one app, the
  last; a status and a check of one name, or two apps' checks, stay two rows.
- **The packages** the repository publishes in the code host's registry, with their last versions. A package tied to
  no repository is not written.
- **The deployments** the code host knows, for a repository pushed within `active_days`: environment, ref, commit,
  state (`null` when no state was posted yet), date. Nothing is supposed when there is none.

## Read, or said unread

A value that was not read is absent, and `<field>_unread` beside it says why, in French, for the page. An empty list
or `null` is always an answer of the code host, never a call that failed.

| Field | Unread when |
|---|---|
| `signature_unread`, `pull_unread` | the code host did not answer |
| `release_unread` | the code host did not answer, or the tag's release was not in the releases read (five hundred; two hundred and fifty on Forgejo) |
| `checks_unread` | the code host did not answer, or gave more checks than one page holds; `checks` beyond the last `checks` tags |
| `previous_unread` (a version), `older_versions_unread` (a repository) | older tags exist that were not read: the tag before, or other versions, may be among them |
| `packages_unread` | the sign-in may not list packages, the code host did not answer, or the list is longer than what is read: a hundred packages of one kind on GitHub, a hundred package versions of a project on GitLab, two hundred of an owner on Forgejo |
| `tags_unread` (a repository, GitLab and Forgejo) | some tags came without a name, a commit or a date and were left out: a version may be missing, and the oldest version read then says `previous_unread` |
| `merged_at_unread` (a pull request, GitLab) | the code host gave the merge request without the date of its merge |
| `deployments_unread` | the repository is archived or was not pushed within `active_days`; the code host did not answer |
| `state_unread` (a deployment) | the code host did not answer for its state |
| `versions_unread` (a package) | the code host gave the package without its versions |
| `versions_unread` (a repository, GitLab and Forgejo) | the code host did not give its tags; on Forgejo, also when it has more than five hundred |
| `repo_unread` (Forgejo) | a repository the source names did not answer: not found, or private without a token. The row holds nothing else |
| `conclusion_unread` (a check, GitLab and Forgejo) | the code host gave a state this collector does not know |

## Code hosts

| Code host | Read | Access |
|---|---|---|
| GitHub | everything above | the `gh` CLI's sign-in; packages need its `read:packages` scope (`gh auth refresh -s read:packages`), without it they are `packages_unread` and the rest is read |
| GitLab | the projects the token's owner is a member of | a token with `read_api`, named by `token_env` |
| Forgejo, Gitea | the repositories the source names in `repos` | a read token with `read:repository`, and `read:package` for the packages, named by `token_env` |

What the three do not say in the same way:

| | GitHub | GitLab | Forgejo |
|---|---|---|---|
| A release | `draft`, `prerelease`, files with size and digest | never a draft (`draft: false`), no pre-release (the key is absent), `upcoming` when dated in the future, file names without size | `draft`, `prerelease`, files with size |
| The pull request of a tag | the one whose merge commit is the tagged commit | the merge request whose merge commit, squashed commit, or last commit when merged without one, is the tagged commit | the one the code host gives for the commit |
| A check | check runs and statuses, `kind` says which | statuses | statuses |
| A package's visibility | its own | its project's | its repository's |
| Deployments | read | read | `deployments_unread`: the code host keeps no such list |
| An annotated tag's signature | `verified`, `signed`, `unsigned` | `verified`, `signed`, and `unsigned` when the code host answers that it carries none | `verified` or `signed` only when the verification is made on the tag's own text; else `unknown`, because the code host then answers with its commit's. Never `unsigned` |
| A check that failed to run | `error` (a status) | `failure` | `error` |
| A package | listed for its owner, shown on the repository it is tied to | listed for its project | listed for its owner, shown on the repository it is linked to; one linked to none is not written |

To check on a first real run of GitLab: whether the statuses of a tag's own pipeline come without naming the tag
(the documentation says the default branch is assumed), and whether one job run twice comes twice.

GitLab and Forgejo are optional. A source whose `token_env` names a variable that holds nothing is **off**: the
reading lists it with `off` and no `error`, so no page has anything to warn about, and nothing is asked of the
code host. A variable that holds something no header can carry (a tab, a line break inside) is an `error`, not
off. To turn one on:

1. On the code host, create a token that can only read: `read_api` on GitLab; `read:repository` (and
   `read:package`) on Forgejo.
2. Put it in the environment variable the source's `token_env` names, where the collector runs. Never in a file
   of this repository.
3. Run `python publications.py`: the source's line says how many repositories it read, or why not.

Not run against a real code host: the GitHub packages reader (no sign-in here may list packages), and the whole
of the GitLab and Forgejo readers, which follow the documented APIs and are tested on invented answers only. A
first real run is to be compared with the code host's own pages before its reading is trusted.

## config.json, optional key `publications`

| Key | Default | Meaning |
|---|---|---|
| `tag_pattern` | `^(?:[a-z][a-z0-9_.]*-)?v?\d+\.\d+` | what counts as a version tag: `v1.2.0`, `1.2.0`, and a product's own, as `kit-v1.2.0` |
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
