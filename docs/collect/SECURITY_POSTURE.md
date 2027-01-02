# security_posture.py

Per repository, which protections are in place and what is open. No model, no write outside `out/`.

```
python security_posture.py                  # reads config.json, writes out/security.json and out/security.html
python security_posture.py --config other.json --out elsewhere
python -m unittest test_security_posture    # the rules, no network
```

About two minutes and 400 API calls for 50 repositories. Run `coverage.py` first: whether a secret scan really runs
in CI is read from its `out/coverage.json` (absent, only the code host's own scanning counts, and the page says so).

## It never shows a secret

It reads no file content except the workflow files. For a secret alert it asks the code host for a count only (the
alert's body never reaches the script). For a tracked file it keeps the repository and the path. Neither the JSON nor
the page can hold a value.

## The seven checks

Each is `alert` (the code host holds something open), `look` (a file's name asks for a look), `gap` (a protection
missing), `accepted`, `ok`, `unknown` (the code host would not say) or `na`.

| Check | `ok` when | `gap`, `look` or `alert` when |
|---|---|---|
| `secrets` | the code host scans, or a secret scanner (gitleaks, trufflehog and the like; a dependency audit does not count) really runs in CI | no scan (`gap`); a tracked file named like a secret (`look`); an open alert (`alert`) |
| `vulns` | dependency alerts are on and none is open | alerts switched off while the repository declares dependencies (`gap`); open alerts (`alert`) |
| `locks` | every ecosystem with a manifest has a lock file | a manifest with no lock (node, python, rust, go) |
| `actions` | every `uses:` names a commit | an action named by a tag or a branch |
| `perms` | every job is bounded, by its workflow's `permissions` or its own, none by `write-all`, and no workflow uses `pull_request_target` | otherwise |
| `branch` | the default branch is protected : the classic setting and the rulesets, together, close both a direct push (pull requests required, `update`, or a locked branch) and a forced one. The cell says when the classic setting leaves its administrators out | it accepts a direct or forced push |
| `policy` | a SECURITY.md exists | a public repository without one (`na` for a private one) |

A repository's verdict: `alert` if any check is, else `gaps` if any is `gap` or `look`, else `sound`.

## Against the security standard

This view is not a second grid. The standard is a matrix file you name (format `hub.security-matrix/v1`: families
by targets by levels, each control with a declared state). This view measures, on every active repository, the
controls of that matrix that a code host can show, and says where the measure and the matrix disagree.

- `controls` names, by their ids in your matrix, the controls each check gives evidence for (none by default);
  `controls_from_views` takes two more from the coverage map (tests really run before a merge: `coverage`) and the
  release train (tags whose signature the code host verified: `release`; a signature nobody checked stays `unknown`), as `{"<id>": "coverage"}`.
- `matrix` (`{checkout, file, ref}`) is where the matrix file is read, from git. Absent, there is no comparison.
- A cell's state becomes the matrix's word: `ok` present, `look` and `accepted` partial, `gap` and `alert` absent,
  `unknown` unknown; `na` says nothing.
- Each row of `matrix` in the output has a `reading`: `optimistic` (declared present or partial, absent in some
  repositories), `now_measured` (declared unknown), `pessimistic`, `agrees`, `unread` (nothing was measured, so nothing is confirmed), or `undeclared` (the matrix holds no
  such control: the code host's secret scanning and dependency alerts today).

The matrix file is never written from here: its states are its owner's to change.

## Limits

- GitHub only: the other forges do not expose these settings through one API.
- A file's name is a hint, not a finding. Tune `sensitive_names` and `sensitive_allow`.
- A private repository often reads `unknown` for the branch and has no code host-side secret scanning: the plan does not
  offer them, so the code host cannot say.
- Locks are found by file name anywhere in the repository, not checked against each manifest.
- A very large repository's file list is truncated by the code host; the row says so.
- Vulnerability alerts are read with the `gh` sign-in's own rights: a refusal that does not say « disabled » reads
  `unknown`.

## config.json, optional key `security`

| Key | Default | What |
|---|---|---|
| `active_days` | 30 | a repository pushed longer ago is left out |
| `include_forks` | false | |
| `ignore` | [] | globs on `owner/name` |
| `sensitive_names` | see `DEFAULTS` | globs on a file's name (lower case) |
| `sensitive_allow` | see `DEFAULTS` | globs on the name or the whole path that are known to hold no secret |
| `accept` | [] | `{match, check, reason}`: a gap the owner accepted; shown as accepted, never hidden. An alert cannot be accepted. |
| `title` | Sécurité par dépôt | |

A list given here replaces the default list.

## out/security.json

```
{ "at", "title", "settings": {"active_days", "coverage_read"},
  "checks":   [["secrets", "Secrets"], ...],            // column order and labels
  "verdicts": [["alert", ...], ["gaps", ...], ["sound", ...]],
  "sources":  [{"name", "type", "count", "error"}],
  "repos": [{
     "source", "repo", "url", "private", "default", "pushed" (days),
     "verdict", "alerts" (count of alert cells), "gaps" (count of gap and look cells),
     "cells": {"secrets": {"state", "why"}, "vulns", "locks", "actions", "perms", "branch", "policy"},
     "sensitive": ["paths, 40 at most"], "sensitive_count",
     "unpinned": [{"file", "uses": []}], "tree_truncated" }],
  "matrix_error", "matrix_controls" (count read),
  "matrix": [{"control", "text", "priority", "level", "declared": "present|partial|absent|unknown|",
              "measured": {"present", "partial", "absent", "unknown"},
              "reading": "optimistic|now_measured|pessimistic|unread|undeclared|agrees", "absent_in": ["owner/name"]}] }
```

Each cell also carries `controls`, the matrix ids it gives evidence for.

`repos` is already sorted: verdict, public first, then the most alerts and gaps.

## Limits of the reading

- A workflow is read by its structure (`workflow_file.py`, standard library only: the part of YAML workflows use). A
  file it does not understand (an anchor, a tag, several documents) is `unread`, so its cells say unknown unless
  another file shows a fault. `write-all` is the one value of `permissions` reported as a fault. An action called by
  a disabled step still has to name a commit: one word turns that step on.
- The classic protection is readable by an administrator of the repository only. Refused, the cell is `unknown`
  unless the rulesets alone close both pushes. Who may bypass a ruleset is not read.
- What could not be read (an alert count, a workflow, the list of files) is said unknown, never in place.
- A code host's token is sent to the configured host only: a redirect to another host does not carry it. A code host
  configured with `http://` still sends it in clear on that network: prefer `https://`.
