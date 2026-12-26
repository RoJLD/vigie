# The ranking of the bottlenecks

The Goulots view shows what slows its owner the most, in order. No collector of this repository makes that ranking: it
needs the owner's goals and backlog, which are not Vigie's. Another tool writes it as one JSON file, and Vigie draws it.

## Settings

`VIGIE_BOTTLENECKS`, else `bottlenecks` in `data/vigie.json`: the file's path, absolute or from the app's folder. The
server reads it at each request, so nothing is copied. Without a setting the view says so; a file that is absent, broken
or of another shape is said unreadable. Neither counts as a missing reading.

## The shape read

```json
{ "at": "2026-01-10T06:00:00Z", "host": "laptop", "window_days": 7,
  "kept": [ { "key": "ci:app", "family": "projects", "title": "...", "measure": "one sentence, with its figures",
              "lost_h": 2.5, "lost_is": "what these hours a week are", "goal": "id or null", "goal_name": "...",
              "item": "who carries it, or null", "item_status": "todo", "remedy": "..." } ],
  "others": [ { "title": "...", "measure": "...", "lost_h": 0.4, "aside": true } ],
  "coverage": [ { "project": "app", "speed": ["CI"] } ],
  "unread": { "a source": "why it was not read" } }
```

- `kept` is already sorted: its order is the ranking. `others` were seen and left out; `aside`: set aside on purpose.
- `family`: `speed`, `projects`, `flow` or `cost`; another one is shown as written.
- `goal`: a goal the bottleneck holds up now. When it is null, `goal_name` is not shown.
- `item_status`: `todo`, `doing`, `blocked`, `done` or `dropped`.
- `at` must be a date. The page says how old the ranking is, as for any reading. Any other key is ignored and never sent
  to the page.
