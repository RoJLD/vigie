"""python -m unittest test_departures   (no network: the rules, and a made-up code host)"""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

import departures as dep
import tower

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


def opened(n, files, draft=False, mergeable="MERGEABLE"):
    return {"number": n, "isDraft": draft, "mergeable": mergeable, "files": {"nodes": [{"path": f} for f in files]}}


def answer(open_=(), merged_=(), came=0, went=0, left=5000):
    return {"rateLimit": {"remaining": left}, "opened": {"issueCount": came}, "closed": {"issueCount": went},
            "repository": {"url": "https://example.org/me/app", "open": {"totalCount": len(open_), "nodes": list(open_)},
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


class NotSaid(unittest.TestCase):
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


class Pass(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out, self.asked, self.left, self.data = Path(self.dir.name), 0, 5000, answer(merged_=[merged(5)] * 20)
        (self.out / "tower.json").write_text(json.dumps({"rows": [{"source": "H", "repo": f"me/{n}", "cat": "free"} for n in "abc"]}))
        (self.out / "c.json").write_text(json.dumps({"sources": [{"name": "H", "type": "github", "owners": ["me"]}]}))
        self.addCleanup(setattr, tower, "run", tower.run)
        self.addCleanup(setattr, sys, "argv", sys.argv)
        tower.run = self.host
        sys.argv = ["departures.py", "--config", str(self.out / "c.json"), "--out", str(self.out)]

    def host(self, cmd, cwd=None):
        if "rate_limit" in cmd:
            return 0, json.dumps({"resources": {"graphql": {"remaining": self.left}}})
        self.asked += 1
        return (0, json.dumps({"data": self.data})) if self.data else (1, "")

    def test_every_active_repository_is_read_once(self):
        self.assertEqual(dep.main(), 0)
        self.assertEqual((self.asked, len(json.loads((self.out / "departures.json").read_text(encoding="utf-8"))["repos"])), (3, 3))

    def test_nothing_is_asked_when_few_calls_are_left(self):
        self.left = 100
        self.assertEqual((dep.main(), self.asked, (self.out / "departures.json").exists()), (0, 0, False))

    def test_a_host_that_does_not_answer_leaves_the_last_reading(self):
        (self.out / "departures.json").write_text("the last one")
        self.data = None
        self.assertEqual((dep.main(), (self.out / "departures.json").read_text()), (1, "the last one"))


if __name__ == "__main__":
    unittest.main()
