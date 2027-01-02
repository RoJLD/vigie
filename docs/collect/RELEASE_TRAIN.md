# release_train.py

What waits for a tag or a signature in each repository, and since when. No model, no write outside `out/`.

```
python release_train.py                  # reads config.json, writes out/release_train.json and out/release_train.html
python release_train.py --config other.json --out elsewhere
python -m unittest test_release_train    # the rules, no network
```

About ten seconds for 50 repositories. Run `tower.py` first: the pull requests a missing tag holds are read from its
`out/tower.json` (absent, the count is 0).

It does not say what a release changes for the projects that use it: that is `release_impact.py`.

## What it answers

A repository is in the train when it carries a version tag (`tag_pattern`), or when a hold of the tower waits for a tag
that does not exist yet. One state each, the first that fits:

| State | When |
|---|---|
| `gesture` | a hold with `until_tag` whose tag is missing, or the default branch announces a version no tag carries |
| `overdue` | commits wait and the last tag is older than the rhythm declared for the repository (`cadence`) |
| `loaded` | commits wait since the last tag |
| `lapsed` | the last tag is older than `lapsed_days` and no rhythm is declared: the repository stopped tagging |
| `current` | the last tag is the head of the default branch |

For each: the last tag, its age, its signature (`verified`, `signed`: a signature the code host has no key to check,
`unsigned`, `light`: a lightweight tag, `unknown`), the commits the tag does not hold and the age of the oldest one.

Pins: each declared pin (`pins`) against the pinned repository's tags, with how many versions it lags.

## Limits

- What the next version holds (`waiting`) is read on GitHub only, from the last hundred closed pull requests of the
  default branch; a commit pushed without one is counted in `ahead` and not named.
- « Since » is the committer date of the oldest commit the tag does not hold; a commit written before the tag and
  merged after it reads older than the tag.
- `signed` says a signature is there, not that it is valid: checking it needs the releaser's keys, which this never
  reads.
- Pins are read on GitHub only. The Forgejo, Gitea and GitLab readers follow the documented APIs and were not run
  against a live server yet; they report `unknown` for a signature.
- `git` checkouts no code host covered: as of their last fetch.

## config.json, optional key `release_train`

Absent, the defaults apply and there is no version file, rhythm or pin to read.

| Key | Default | What |
|---|---|---|
| `active_days` | 30 | a repository pushed longer ago is left out |
| `lapsed_days` | 30 | a last tag older than this, with no rhythm declared, is `lapsed` |
| `tag_pattern` | `^v?\d+\.\d+` | what counts as a version tag |
| `include_forks` | false | |
| `ignore` | [] | globs on `owner/name` |
| `versions` | [] | `{match, file, pattern}`: where the default branch announces its version (regex, group 1) |
| `cadence` | [] | `{match, days}`: the release rhythm a repository promised itself |
| `pins` | [] | `{name, repo, file, pattern, of}`: `repo` pins a tag of `of` in `file` (regex, group 1) |
| `title` | Train de release | |

It also reads `holds` (the entries with `until_tag`) of the tower's own configuration.

## out/release_train.json

```
{ "at", "title", "settings": {"active_days", "lapsed_days", "tag_pattern"},
  "states":  [["gesture", "Attend un tag ou une signature"], ...],   // sorting order and labels
  "sources": [{"name", "type", "count", "untagged", "error"}],
  "untagged": 48,                                                     // active repositories with no version tag
  "wagons": [{
     "source", "repo", "url", "private", "default",
     "state", "why",
     "tag", "tag_age" (days), "signature": "verified|signed|unsigned|light|unknown",
     "ahead" (commits the tag does not hold), "since" (days, the oldest of them, or null),
     "waiting": [{"number", "title"}] (the pull requests merged since the tag, newest first; null: not read),
     "waiting_cut" (true: there are more than the page read),
     "prepared" (the version announced and not tagged, or empty),
     "awaiting": {"tag", "who", "reason"} or null, "held_prs",
     "cadence_days" (or null), "lapsed_days" }],
  "pins": [{"name", "repo", "of", "file", "pinned", "latest", "behind", "state": "late|current|unread"}] }
```

`wagons` is already sorted: state first, then the longest wait.
