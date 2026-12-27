"""python -m unittest test_tower   (no network: the rules only)"""

import datetime as dt
import json
import re
import unittest

import tower


def pr(number=1, repo="me/app", **kw):
    base = {"repo": repo, "number": number, "title": "t", "url": "", "draft": False, "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z", "base": "main", "head": f"b{number}", "default": "main",
            "mergeable": "ok", "ci": "green", "red_checks": [], "files": [], "author": ""}
    return {**base, **kw}


class Sorting(unittest.TestCase):
    def cat(self, p, cfg=None, overlaps=None):
        return tower.classify(p, cfg or {}, overlaps or {}, {})[0]

    def test_a_tag_is_asked_of_the_host_the_pull_request_comes_from(self):
        asked, cfg = [], {"sources": [{"name": "Other", "type": "forgejo", "url": "https://git.example.org/"},
                                      {"name": "Mine", "type": "github", "host": "ghe.example.org"}],
                          "holds": [{"match": "me/*", "who": "x", "reason": "y", "until_tag": "v1"}]}
        rest, run = tower.rest, tower.run
        tower.rest = lambda url, token, header: asked.append(url) or {}
        tower.run = lambda cmd, cwd=None: (asked.append(" ".join(cmd)), (0, ""))[1]
        try:
            self.assertEqual(self.cat(pr(source="Other"), cfg), "free")
            self.assertEqual(self.cat(pr(source="Mine"), cfg), "free")
            self.assertEqual(asked, ["https://git.example.org/api/v1/repos/me/app/tags/v1",
                                     "gh api --hostname ghe.example.org repos/me/app/git/ref/tags/v1 --silent"])

            def down(url, token, header):
                raise OSError("no answer")
            tower.rest = down
            self.assertEqual(self.cat(pr(source="Other"), cfg), "hold")      # not checked: the hold stays
            self.assertEqual(self.cat(pr(source="Elsewhere"), {**cfg, "sources": [
                {"name": "Elsewhere", "type": "git"}]}), "hold")
        finally:
            tower.rest, tower.run = rest, run

    def test_nothing_holds_it(self):
        self.assertEqual(self.cat(pr()), "free")

    def test_first_rule_wins(self):
        # a draft in conflict with a red CI is a draft: the author is not asking for a merge yet
        self.assertEqual(self.cat(pr(draft=True, mergeable="conflict", ci="red")), "draft")
        self.assertEqual(self.cat(pr(mergeable="conflict", ci="red", base="feat/x")), "conflict")
        self.assertEqual(self.cat(pr(ci="red", base="feat/x")), "stacked")
        self.assertEqual(self.cat(pr(ci="red", red_checks=["tests"])), "ci_red")
        self.assertEqual(self.cat(pr(ci="running")), "ci_run")

    def test_a_hold_comes_before_everything(self):
        cfg = {"holds": [{"match": "me/app#7", "who": "Owner", "reason": "a word"}]}
        self.assertEqual(self.cat(pr(7, draft=True), cfg), "hold")
        self.assertEqual(self.cat(pr(8, draft=True), cfg), "draft")

    def test_a_repo_hold_covers_every_pr_of_it(self):
        cfg = {"holds": [{"match": "me/app", "who": "Owner", "reason": "frozen"}]}
        self.assertEqual(self.cat(pr(3), cfg), "hold")
        self.assertEqual(self.cat(pr(3, repo="me/other"), cfg), "free")

    def test_a_ci_that_cannot_run_does_not_hold(self):
        cfg = {"ci_unusable": [{"match": "me/app", "reason": "runner off"}]}
        cat, why = tower.classify(pr(ci="red", red_checks=["x"]), cfg, {}, {})
        self.assertEqual(cat, "free")
        self.assertIn("runner off", why)

    def test_no_ci_is_said(self):
        self.assertIn("aucune CI", tower.classify(pr(ci="none"), {}, {}, {})[1])


class MergedFlow(unittest.TestCase):
    """A code host that counts everything and gives 1,000 results a query, as the real one does."""

    def setUp(self):
        self.run, self.asked, self.merged = tower.run, [], []
        self.addCleanup(setattr, tower, "run", self.run)
        tower.run = self.host

    def host(self, cmd, cwd=None):
        self.asked.append(cmd)
        a = {x.split("=", 1)[0]: x.split("=", 1)[1] for x in cmd if re.match(r"(q|after)=", x)}
        lo, hi = re.search(r"merged:(\S+)\.\.(\S+)", a["q"]).groups()
        hits = [m for m in self.merged if lo <= m[0] <= hi]
        start = int(a.get("after", 0))
        end = min(start + 100, len(hits), tower.SEARCH_CAP)
        return 0, json.dumps({"data": {"search": {
            "issueCount": len(hits), "pageInfo": {"hasNextPage": end < min(len(hits), tower.SEARCH_CAP), "endCursor": str(end)},
            "nodes": [{"mergedAt": at, "repository": {"nameWithOwner": repo}} for at, repo in hits[start:end]]}}})

    def merge(self, n, repo, days_ago, first_hour=0, every=20):
        day = dt.datetime.combine(tower.NOW.date() - dt.timedelta(days=days_ago), dt.time(first_hour), dt.timezone.utc)
        self.merged += [(f"{day + dt.timedelta(seconds=i * every):%Y-%m-%dT%H:%M:%SZ}", repo) for i in range(n)]

    def test_a_week_past_the_search_limit_is_counted_whole(self):
        self.merge(30, "me/quiet", 6)
        for d in range(6):
            self.merge(400, "me/busy", d)
        self.assertEqual(tower.github_flow({"owners": ["me"]}), {"me/quiet": [30, 0, 0, 0, 0, 0, 0],
                                                                "me/busy": [0, 400, 400, 400, 400, 400, 400]})

    def test_a_day_past_the_search_limit_is_cut_and_nothing_is_counted_twice(self):
        self.merge(2500, "me/busy", 1)
        self.assertEqual(tower.github_flow({"owners": ["me"]})["me/busy"], [0, 0, 0, 0, 0, 2500, 0])

    def test_a_host_that_stops_answering_gives_no_count_rather_than_a_short_one(self):
        self.merge(150, "me/app", 0)
        tower.run = lambda cmd, cwd=None: (1, "") if any(x.startswith("after=") for x in cmd) else self.host(cmd)
        self.assertIsNone(tower.github_flow({"owners": ["me"]}))

    def test_an_error_answered_in_place_of_the_data_is_not_read_and_stops_nothing(self):
        for out in ('{"data": null, "errors": [{"message": "x"}]}', '{"data": {"search": null}}', "not json", "[]"):
            tower.run = lambda cmd, cwd=None, out=out: (0, out)
            self.assertIsNone(tower.github_flow({"owners": ["me"]}), out)

    def test_a_host_that_never_says_the_last_page_is_left(self):
        self.merge(100, "me/app", 6)
        page = json.dumps({"data": {"search": {"issueCount": 100, "pageInfo": {"hasNextPage": True, "endCursor": "0"}, "nodes": []}}})
        tower.run = lambda cmd, cwd=None: (self.asked.append(cmd), (0, page))[1]
        self.assertIsNone(tower.github_flow({"owners": ["me"]}))
        self.assertLess(len(self.asked), 20)

    def test_more_than_the_limit_in_one_minute_is_not_guessed(self):
        self.merge(1200, "me/app", 0, every=0)
        self.assertIsNone(tower.github_flow({"owners": ["me"]}))

    def test_the_host_of_the_source_is_the_one_asked(self):
        tower.github_flow({"owners": ["me"], "host": "ghe.example.org"})
        self.assertTrue(all(c[2:4] == ["--hostname", "ghe.example.org"] for c in self.asked))


class Overlaps(unittest.TestCase):
    def test_two_prs_on_one_file_meet(self):
        o = tower.find_overlaps([pr(1, files=["a.py"]), pr(2, files=["a.py", "b.py"]), pr(3, files=["c.py"])], [])
        self.assertEqual(o, {"me/app#1": {2}, "me/app#2": {1}})

    def test_shared_files_and_other_repos_do_not_count(self):
        o = tower.find_overlaps([pr(1, files=["notes/journal.md"]), pr(2, files=["notes/journal.md"]),
                                 pr(3, repo="me/other", files=["a.py"]), pr(4, files=["a.py"])], ["*journal.md"])
        self.assertEqual(o, {})

    def test_a_draft_blocks_nobody(self):
        self.assertEqual(tower.find_overlaps([pr(1, files=["a.py"], draft=True), pr(2, files=["a.py"])], []), {})


class Convoys(unittest.TestCase):
    def test_a_chain_is_one_convoy_oldest_first(self):
        rows = [{"repo": "me/app", "number": n, "cat": "ordered", "age": age} for n, age in ((1, 1.0), (2, 3.0), (3, 2.0))]
        rows.append({"repo": "me/app", "number": 9, "cat": "ordered", "age": 5.0})
        tower.convoys(rows, {"me/app#1": {2}, "me/app#2": {1, 3}, "me/app#3": {2}, "me/app#9": {77}})
        by = {r["number"]: r for r in rows}
        self.assertEqual({by[1]["convoy"], by[2]["convoy"], by[3]["convoy"]}, {by[1]["convoy"]})
        self.assertEqual([by[2]["rank"], by[3]["rank"], by[1]["rank"]], [1, 2, 3])
        self.assertEqual(by[9]["convoy_size"], 1)


if __name__ == "__main__":
    unittest.main()
