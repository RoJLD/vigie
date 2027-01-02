# coverage.py

Which checks each repository declares, and which of them really ran. No model, no write outside `out/`.

```
python coverage.py                  # reads config.json, writes out/coverage.json and out/coverage.html
python coverage.py --config other.json --out elsewhere
python -m unittest test_coverage    # the rules, no network
```

About a minute and 200 to 250 API calls for 50 repositories.

## What it answers

- **Does anything verify this repository?** One verdict per repository, worst first:
  `phantom` (the code host reported a failure without running a step, so nothing was checked), `none`, `declared` (a
  workflow file, no run ever read), `stale` (a real run, older than `fresh_days`), `verified`.
- **What kind of check?** Tests, lint and types, security, build, publication, dependency updates: each `runs`,
  `phantom`, `declared`, `none`, or `unknown` (none seen, and a workflow file could not be read).
- **Why?** The code host's own words for a refused job (its first sentence), and the date of the last real run.

A red check that executed steps counts as verifying: the question here is whether the check runs, not whether the
code passes.

## How it reads

- Repositories: those of the `sources` of `config.json`, pushed within `active_days`, forks left out.
- Workflows: the files of `.github/workflows`, `.forgejo/workflows`, `.gitea/workflows` on the default branch, and
  `.gitlab-ci.yml`. A workflow's kind is guessed from plain words (`kinds`) in its file name and in
  what its live jobs and steps say (`workflow_file.py`): a comment, a step or job with `if: false`, and a job that
  needs a disabled one do nothing, and count for nothing. `.gitlab-ci.yml` is read as text, without its comment lines.
- Runs: the last `runs_sampled` of the repository, plus a workflow's own last runs when the sample holds none. For a
  failure it reads the run's jobs: no step at all is a phantom. A refused job can wait in a queue first, so a long
  failure is read too; three reads per workflow at most.
- Statuses another runner posted on the default branch's head (a local or self-hosted CI) count as checks.

## Limits

- A workflow's kind is a guess by keywords: a workflow that tests through a script with an unusual name reads as
  « nature non reconnue ».
- Statuses are read on the default branch only, not on pull request heads.
- GitHub is the only code host that tells whether a step ran. On Forgejo, Gitea and GitLab a short failure is red, never
  phantom. Those two readers follow the documented APIs and were not run against a live server yet.
- A workflow file under `.forgejo/` seen through GitHub is `unread`: GitHub cannot say whether Forgejo ran it.
- `git` checkouts with no code host: files only.

## config.json, optional key `coverage`

Absent, the defaults below apply.

| Key | Default | What |
|---|---|---|
| `active_days` | 30 | a repository pushed longer ago is left out |
| `fresh_days` | 14 | a real run older than this no longer verifies |
| `phantom_seconds` | 30 | below this, a failure past the three reads is taken as the refusal already seen |
| `runs_sampled` | 50 | last runs read per repository |
| `include_forks` | false | |
| `ignore` | [] | globs on `owner/name` |
| `workers` | 8 | repositories read at once |
| `kinds` | see `DEFAULTS` | `{kind: [words]}`, merged over the defaults: `test`, `lint`, `security`, `build`, `deploy` |
| `title` | Carte de couverture des vérifications | |

## out/coverage.json

```
{ "at": "2026-12-25T19:56+00:00", "title": "...",
  "settings": {"active_days", "fresh_days", "phantom_seconds", "runs_sampled"},
  "kinds":    [["test", "Tests"], ...],            // column order and labels
  "verdicts": [["phantom", "Refusée : ..."], ...], // sorting order (worst first) and labels
  "sources":  [{"name", "type", "count", "error"}],
  "repos": [{
     "source", "repo", "url", "private" (true, false or null), "pushed" (days), "default",
     "verdict", "why",
     "kinds": {"test": "runs|phantom|declared|none|unknown", "lint", "security", "build", "deploy", "deps"},
     "workflows": [{"file", "name", "codehost", "declared", "kinds": [], "state": "ok|red|phantom|running|never|unread",
                    "last", "last_real", "age", "real_age" (days or null), "event", "branch", "note",
                    "unread" (true: its text could not be read, absent otherwise)}],
     "statuses": [{"context", "state", "age"}],
     "deps": "the file found, or empty", "hooks": ["local hook files"] }] }
```

`repos` is already sorted. The repository name is `owner/name`, as in `tower.json`'s `repo`.
