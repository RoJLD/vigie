"""python -m unittest test_tower   (no network: the rules only)"""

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
