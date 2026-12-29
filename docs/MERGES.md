# Asking for merges

From the departures board, on the machine that runs Vigie, the owner can pick pull requests and ask for their merge.
**Vigie merges nothing and holds no right to.** It writes what was picked in a folder of this machine; another tool
reads it, answers with a preview, and merges once the owner has confirmed that preview.

Off by default. In `data/vigie.json` (out of git): `"merge_requests": true` for `~/.brain/merge-requests`, or an absolute
folder outside every repository. Then start the app again. Without it the page has no button and the API refuses.

## On the page

1. **Pick.** A plane's card, a box in the table, or Ctrl and a click on planes; the ready ones of one runway from its
   card; all the ready ones from the bar. A zone takes only what is ready.
2. **Ask for a preview.** Nothing merges: the other tool says what would leave, in which order, and what holds the rest.
3. **Confirm**, before the preview expires. The button names how many leave.
4. **Follow.** Each one is checked again at its turn. A merged one takes off. « Arrêter » stops after the one under way.

## The files

One request at a time, ten pull requests at most. Each side writes its own files only, whole, then never again, but the
result, which the other tool writes again after each pull request.

| File | Written by | What |
|---|---|---|
| `<id>.request.json` | Vigie | `{v:1, id, at, ask:"preview", repos:[{repo, prs:[{number, head, explicit}]}]}` |
| `<id>.preview.json` | the other tool | `{v:1, id, at, expires_at, nonce, digest, limits:{max_prs, enabled}, prs:[{repo, number, head, order, verdict, why_code, why}]}`, `verdict`: `would_merge`, `held` |
| `<id>.confirm.json` | Vigie | `{v:1, id, digest, nonce, at}` |
| `<id>.result.json` | the other tool | `{v:1, id, state, why, prs:[{repo, number, head, state, why_code, why, merge_sha, at}]}`, `state`: `running`, `done`, `stopped`; of a pull request: `waiting`, `checking`, `merged`, `held`, `failed` |
| `<id>.stop.json` | Vigie | before the confirmation: dropped; after: stop once the one under way is over |

- `head` is the commit the page showed. Vigie refuses a request whose commit is not the one of its last reading, and the
  other tool has to refuse a commit that is no longer the pull request's.
- `explicit` is true for a pull request picked itself, false for one taken with a zone: a version's pull request, or a
  robot's, should leave only in the first case.
- `limits.enabled` false: the page says that merging on request is not enabled, and has no button to confirm.
- A request without a preview for 30 minutes no longer holds the next one back. Nothing here starts the other tool: when
  nothing has answered after 10 seconds and its `.lock` is not in the folder, the page says that it does not seem to be
  open. The request waits.
- `why_code` is put into words by the page; one it does not know is shown as it is, with a neutral text.
- A merged row may carry a code too. It is then said to be merged, in amber, and to be looked at: `main_moved_at_merge`,
  when it landed on another main than the one it was checked against (`main_judged` and `main_merged_into`, two commits;
  the second is empty when it could not be read), or any other code. No code ever makes a merged row read as held.

## What keeps another page, or a slip, from merging

- The API answers only when the address is this machine's own (`127.0.0.1`, `localhost`, `[::1]`): a name another site
  points at this machine is refused, and so is the page opened from another device.
- A request needs the page's own origin, and a token drawn at each start, given to that page alone.
- One click never merges: a preview, then a confirmation of that very preview (its `digest`), in time, once.
- The other tool checks everything again on the code host, and never takes a proof from these files.

**What it does not prevent.** A program that runs under the owner's account can write in the folder, or read the token as
the page does. Such a program could already merge with the owner's own access: the folder gives it nothing more.
