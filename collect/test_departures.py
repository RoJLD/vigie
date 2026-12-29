"""python -m unittest test_departures   (no network: the rules, and a made-up code host)"""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

import departures as dep

REAL_RUN = dep.run
START = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)


def at(minute):
    return (START + dt.timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%SZ")


def merged(lead, wait=1, run=2, status=False):
    commit = {"committedDate": at(0), "status": None, "checkSuites": {"nodes": []}}
    if status:
        commit["status"] = {"contexts": [{"description": f"success in {run * 60} s", "createdAt": at(wait + run)}]}
    else:
        commit["checkSuites"]["nodes"] = [{"createdAt": at(0), "checkRuns": {"nodes": [
            {"startedAt": at(wait), "completedAt": at(wait + run), "conclusion": "SUCCESS"},
            {"startedAt": at(0), "completedAt": at(0), "conclusion": "SKIPPED"}]}}]
    return {"createdAt": at(0), "mergedAt": at(lead), "commits": {"nodes": [{"commit": commit}]}}


def opened(n, files, draft=False, mergeable="MERGEABLE", check=None):
    rollup = {"contexts": {"totalCount": 1, "nodes": [{"__typename": "CheckRun", "name": "tests", "status": check,
                                                      "conclusion": "SUCCESS" if check == "COMPLETED" else None}]}} if check else None
    return {"number": n, "title": f"Change {n}", "isDraft": draft, "mergeable": mergeable, "createdAt": at(0),
            "additions": 10 * len(files), "deletions": 0, "changedFiles": len(files), "labels": {"totalCount": 0, "nodes": []},
            "files": {"nodes": [{"path": f, "additions": 10, "deletions": 0} for f in files]}, "commits": {"nodes": [{"commit": {"statusCheckRollup": rollup}}]}}


def answer(open_=(), merged_=(), came=0, went=0, left=5000, total=None, more=False):
    return {"rateLimit": {"cost": 8, "remaining": left}, "opened": {"issueCount": came}, "closed": {"issueCount": went},
            "repository": {"url": "https://example.org/me/app", "open": {
                "totalCount": total or len(open_), "nodes": list(open_), "pageInfo": {"hasNextPage": more, "endCursor": "c"}},
                           "merged": {"nodes": list(merged_)}}}


def row(data, **kw):
    return dep.row_of("me/app", data, dep.DEFAULTS, ["*CHANGELOG.md"], **kw)


class Causes(unittest.TestCase):
    def test_tests_that_wait_are_a_lack_of_room_and_long_ones_are_not(self):
        waits = row(answer(merged_=[merged(20, wait=90, run=5)] * 20))
        self.assertEqual((waits["state"], waits["why"]), ("stuck", ["no_room"]))
        lasts = row(answer(merged_=[merged(20, wait=1, run=50)] * 20))
        self.assertEqual((lasts["state"], lasts["why"]), ("stuck", ["long_tests"]))

    def test_a_status_that_names_its_duration_gives_the_wait_too(self):
        got = row(answer(merged_=[merged(20, wait=30, run=10, status=True)] * 20))["tests"]
        self.assertEqual((got["wait"], got["run"], got["n"]), (30, 10, 20))

    def test_ready_pull_requests_that_cross_are_counted_without_the_shared_files_and_the_drafts(self):
        prs = [opened(n, ["src/a.py", "CHANGELOG.md"]) for n in range(5)] + [opened(n, [f"src/{n}.py", "CHANGELOG.md"]) for n in range(5, 9)]
        got = row(answer(prs + [opened(20, ["src/a.py"], draft=True)]))
        self.assertEqual((got["open"], got["drafts"], got["crossing"]), (10, 1, 5))
        self.assertEqual((got["state"], got["why"]), ("watch", ["same_files"]))

    def test_a_queue_that_grows_is_watched_and_a_short_one_says_no_share(self):
        self.assertEqual(row(answer(came=30, went=20))["why"], ["grows"])
        self.assertEqual(row(answer([opened(1, ["a"]), opened(2, ["a"])]))["state"], "ok")

    def test_a_slow_repository_with_no_cause_seen_says_only_that(self):
        got = row(answer(merged_=[merged(200, run=2)] * 20, went=1))
        self.assertEqual((got["state"], got["why"]), ("stuck", ["slow"]))

    def test_a_repository_asleep_is_not_a_slow_one(self):
        self.assertEqual(row(answer(merged_=[merged(9000, run=2)] * 20))["state"], "ok")


class Planes(unittest.TestCase):
    def test_each_open_pull_request_says_its_state_its_tests_and_where_it_stands(self):
        got = row(answer([opened(1, ["a"], check="COMPLETED"), opened(2, ["a"], check="IN_PROGRESS"), opened(3, ["b"]),
                          opened(4, ["c"], mergeable="CONFLICTING", check="COMPLETED"), opened(5, ["d"], draft=True)]))
        self.assertEqual([(p["number"], p["state"], p["tests"]["state"], p["zone"], p["meets"]) for p in got["prs"]],
                         [(1, "crossing", "green", "review", [2]), (2, "crossing", "running", "control", [1]),
                          (3, "free", "none", "waiting", []), (4, "conflict", "green", "waiting", []), (5, "draft", "none", "parked", [])])

    def test_a_pull_request_says_how_big_it_is(self):
        p = row(answer([opened(1, ["a.py"] * 6 + ["pnpm-lock.yaml"])]))["prs"][0]
        self.assertEqual((p["size"], p["lines"], p["by_tool"], p["files"], p["sure"]), (1, 60, 10, 7, True))

    def test_a_merge_says_how_long_the_pull_request_was_open(self):
        now, start = dep.NOW, dep.NOW - dt.timedelta(minutes=30)
        one = {**merged(5), "number": 7, "createdAt": start.isoformat(), "mergedAt": (start + dt.timedelta(minutes=8)).isoformat(), "mergeCommit": {"oid": "abc"}}
        old = {**one, "number": 6, "mergedAt": (now - dt.timedelta(days=2)).isoformat()}
        self.assertEqual(row(answer(merged_=[one, old]))["merged"], [{"number": 7, "commit": "abc", "minutes": 8.0}])

    def test_a_prototype_crosses_nobody(self):
        proto = {**opened(2, ["a"]), "labels": {"totalCount": 1, "nodes": [{"name": "prototype"}]}}
        got = row(answer([opened(1, ["a"]), proto]))
        self.assertEqual([(p["number"], p["prototype"], p["meets"], p["zone"]) for p in got["prs"]], [(1, False, [], "waiting"), (2, True, [], "prototype")])

    def test_without_a_test_nothing_is_proven(self):
        p = row(answer([opened(1, ["a"])]))["prs"][0]
        self.assertEqual((p["zone"], p["missing"], p["steps"]), ("waiting", ["full", "review"], {"quick": None, "full": "none", "review": "none"}))
        self.assertEqual(row(answer([opened(1, ["a"], check="COMPLETED")]), ci_says_nothing="refused")["prs"][0]["tests"]["state"], "refused")


class NotSaid(unittest.TestCase):
    def test_a_share_is_of_the_pull_requests_read(self):
        got = row(answer([opened(n, ["src/a.py"]) for n in range(5)] + [opened(n, [str(n)]) for n in range(5, 10)], total=200))
        self.assertEqual((got["open"], got["read"], got["crossing"], got["why"]), (200, 10, 5, ["same_files"]))

    def test_what_too_few_pull_requests_show_is_left_out(self):
        got = row(answer([opened(1, ["a"])], [merged(5)] * 7, went=3))
        self.assertEqual((got["lead"], got["tests"], got["empty_h"]), (None, None, None))
        self.assertTrue(got["tests_unread"])

    def test_a_ci_that_says_nothing_gives_no_time(self):
        got = row(answer(merged_=[merged(20, run=50)] * 20), ci_says_nothing="refused")
        self.assertEqual((got["tests"], got["tests_unread"], got["state"]), (None, "refused", "ok"))

    def test_refused_jobs_do_not_hide_the_status_of_a_ci_run_elsewhere(self):
        got = row(answer(merged_=[merged(20, wait=30, run=10, status=True)] * 20), ci_says_nothing="refused")
        self.assertEqual((got["tests"]["run"], got["tests_unread"]), (10, ""))

    def test_a_job_refused_at_once_is_not_a_test(self):
        self.assertEqual(dep.test_times(merged(5, run=0)["commits"]["nodes"][0]["commit"], "x"), [])

    def test_the_time_to_empty_the_queue_leaves_the_drafts_out(self):
        got = row(answer([opened(n, [str(n)]) for n in range(10)] + [opened(99, ["z"], draft=True)], went=20))
        self.assertEqual(got["empty_h"], 24)


class Active(unittest.TestCase):
    def test_open_ones_and_those_merged_lately_the_longest_queue_first(self):
        rows = [{"source": "H", "repo": "me/a", "cat": "free"}] + [{"source": "H", "repo": "me/b", "cat": "draft"}] * 2 + [
            {"source": "H", "repo": "me/x", "cat": "branch"}, {"source": "Other", "repo": "me/o", "cat": "free"}]
        doc = {"rows": rows, "flow": {"me/c": [0, 0, 0, 0, 0, 1, 0], "me/old": [9, 0, 0, 0, 0, 0, 0]}}
        self.assertEqual(dep.active(doc, "H", 9), ["me/b", "me/a", "me/c"])
        self.assertEqual(dep.active(doc, "H", 1), ["me/b"])
        # two hosts: a merge does not say whose it is, so its repository is asked of neither
        self.assertEqual(dep.active(doc, "H", 9, alone=False), ["me/b", "me/a"])


    def test_the_list_of_all_has_the_last_word_on_what_is_open(self):
        doc = {"rows": [{"source": "H", "repo": "me/a", "cat": "free"}, {"source": "H", "repo": "me/shut", "cat": "free"}], "flow": {"me/c": [0, 1]}}
        known = {n: {"open": o, "archived": n == "me/shut"} for n, o in (("me/a", 0), ("me/b", 4), ("me/c", 0), ("me/shut", 2), ("me/quiet", 0))}
        self.assertEqual(dep.active(doc, "H", 9, known=known), ["me/b", "me/c"])


class Pass(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.odd, self.all = {}, []
        self.out, self.asked, self.left, self.data = Path(self.dir.name), 0, 5000, answer(merged_=[merged(5)] * 20)
        (self.out / "tower.json").write_text(json.dumps({"rows": [{"source": "H", "repo": f"me/{n}", "cat": "free"} for n in "abc"]}))
        (self.out / "c.json").write_text(json.dumps({"sources": [{"name": "H", "type": "github", "owners": ["me"]}]}))
        self.addCleanup(setattr, dep, "run", dep.run)
        self.addCleanup(setattr, sys, "argv", sys.argv)
        dep.run = self.host
        sys.argv = ["departures.py", "--config", str(self.out / "c.json"), "--out", str(self.out)]

    def host(self, cmd):
        if "rate_limit" in cmd:
            return 0, json.dumps({"resources": {"graphql": {"remaining": self.left}}})
        name = next((x[2:] for x in cmd if x.startswith("n=")), None)
        if name is None:        # the list of every repository
            return (0, json.dumps({"data": {"rateLimit": {"cost": 1}, "repositoryOwner": {"repositories": {
                "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": self.all}}}})) if self.all is not None else (1, "")
        self.asked += 1
        if name in self.odd:
            return 0, json.dumps(self.odd[name])
        return (0, json.dumps({"data": self.data})) if self.data else (1, "")

    def board(self):
        return json.loads((self.out / "departures.json").read_text(encoding="utf-8"))

    def test_every_active_repository_is_read_once(self):
        self.assertEqual(dep.main(), 0)
        self.assertEqual((self.asked, len(json.loads((self.out / "departures.json").read_text(encoding="utf-8"))["repos"])), (3, 3))

    def test_a_pass_says_what_it_cost_and_how_often_it_may_run(self):
        dep.main()
        self.assertEqual((self.board()["cost"], self.board()["floor_minutes"]), (25, 5))
        self.assertEqual([dep.floor_minutes(c) for c in (0, 160, 400)], [5, 10, 24])

    def test_an_answer_of_another_shape_loses_its_repository_and_no_other(self):
        no_files, no_runs = answer([opened(1, ["a"])]), answer(merged_=[merged(5)] * 20)
        no_files["repository"]["open"]["nodes"][0]["files"] = None
        no_runs["repository"]["merged"]["nodes"][0]["commits"]["nodes"][0]["commit"]["checkSuites"]["nodes"][0]["checkRuns"] = None
        for odd in ({"data": None}, {"data": {"repository": None}}, [], {"data": no_files}, {"data": no_runs}):
            self.odd = {"b": odd}
            self.assertEqual(dep.main(), 0)
            self.assertEqual((len(self.board()["repos"]), self.board()["errors"]), (2, ["me/b : non lu"]))

    def test_a_host_without_limits_is_read(self):
        self.data["rateLimit"] = None
        self.assertEqual((dep.main(), self.board()["cost"], len(self.board()["repos"])), (0, 1, 3))

    def one(self, name, open_=0, moved=9000, **more):
        ago = (dep.NOW - dt.timedelta(minutes=moved)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"nameWithOwner": "me/" + name, "url": "u", "isPrivate": False, "isFork": False, "isArchived": False, "pushedAt": ago,
                "pullRequests": {"totalCount": open_, "nodes": [{"updatedAt": ago}] if open_ else []}, **more}

    def test_every_repository_is_named_and_only_those_with_a_queue_are_read(self):
        self.all = [self.one("a", 1, isPrivate=True), self.one("b", 1), self.one("c", 1, isFork=True), self.one("z"), self.one("old", 3, isArchived=True)]
        dep.main()
        got = self.board()
        self.assertEqual({r["repo"]: (r["private"], r["fork"]) for r in got["repos"]}, {"me/a": (True, False), "me/b": (False, False), "me/c": (False, True)})
        self.assertEqual([(r["repo"], r["archived"], r["open"]) for r in got["others"]], [("me/z", False, 0), ("me/old", True, 3)])

    def test_where_nothing_moved_the_row_is_kept_and_not_asked_again(self):
        self.all = [self.one("a", 1), self.one("b", 1), self.one("c", 1, moved=20)]
        dep.main()
        dep.main()
        self.assertEqual(self.asked, 4)         # c moved within the hour: a status could still come
        self.all[0] = self.one("a", 2)
        dep.main()
        self.assertEqual(self.asked, 6)
        (self.out / "c.json").write_text(json.dumps({"sources": [{"name": "H", "type": "github", "owners": ["me"]}], "departures": {"days": 3}}))
        dep.main()
        self.assertEqual(self.asked, 9)         # another setting: every row is made again

    def test_a_row_with_a_test_under_way_is_read_again(self):
        self.data = answer([opened(1, ["a"], check="IN_PROGRESS")])
        self.all = [self.one(n, 1) for n in "abc"]
        dep.main()
        dep.main()
        self.assertEqual(self.asked, 6)

    def test_a_size_setting_that_is_not_four_steps_is_said_and_left_out(self):
        for steps, said in (([1, 2, 3, 4], 0), ([1, 2, 3, 4, 5], 1), ([1, 2, 3], 1), ([1, 2, 2, 4], 1), (["a", 2, 3, 4], 1), (50, 1)):
            (self.out / "c.json").write_text(json.dumps({"sources": [{"name": "H", "type": "github", "owners": ["me"]}], "departures": {"sizes": steps}}))
            self.assertEqual(dep.main(), 0)
            self.assertEqual((len(self.board()["errors"]), self.board()["sizes"]), (said, [50, 300, 1000, 5000] if said else [1, 2, 3, 4]))

    def test_a_list_that_does_not_come_is_said_and_the_active_ones_are_read(self):
        self.all = None
        self.assertEqual((dep.main(), len(self.board()["repos"]), self.board()["others"], len(self.board()["errors"])), (0, 3, [], 1))

    def test_the_open_ones_past_the_first_page_are_read_and_a_queue_too_long_says_so(self):
        self.data = answer([opened(n, [f"{n}"]) for n in range(60)], total=90, more=True)
        self.odd = {}
        dep.PAGES, pages = 2, dep.PAGES
        self.addCleanup(setattr, dep, "PAGES", pages)
        dep.main()
        got = self.board()["repos"][0]
        self.assertEqual((got["open"], got["read"], self.asked), (90, 120, 6))      # the made-up host repeats its page

    def test_a_call_that_lasts_is_given_up(self):
        dep.CALL_SECONDS, seconds = 0.2, dep.CALL_SECONDS
        self.addCleanup(setattr, dep, "CALL_SECONDS", seconds)
        self.assertEqual(REAL_RUN([sys.executable, "-c", "import time; time.sleep(5)"]), (1, "TimeoutExpired"))

    def test_nothing_is_asked_when_few_calls_are_left(self):
        self.left = 100
        self.assertEqual((dep.main(), self.asked, (self.out / "departures.json").exists()), (0, 0, False))

    def test_a_host_that_does_not_answer_leaves_the_last_reading(self):
        (self.out / "departures.json").write_text("the last one")
        self.data = None
        self.assertEqual((dep.main(), (self.out / "departures.json").read_text()), (1, "the last one"))


if __name__ == "__main__":
    unittest.main()
