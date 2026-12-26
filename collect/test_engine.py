"""The rules of engine.py, on invented timings and checks: no command is run."""

import datetime as dt
import unittest

import engine

NOW = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
ST = {**engine.DEFAULTS, "repo": "me/engine", "top": 2}
PERF = {"since": "a", "until": "b", "runs": 1000, "slow_s": 10.0, "kills_read": False,
        "categories": [{"hook": "guard", "category": "shell", "runs": 700, "slow": 3, "p95_s": 2.0, "max_s": 19.0},
                       {"hook": "guard", "category": "edit", "runs": 250, "slow": 0, "p95_s": 0.4, "max_s": 1.0},
                       {"hook": "announce", "category": "untagged", "runs": 50, "slow": 5, "p95_s": 3.0, "max_s": 12.0}]}


class Guards(unittest.TestCase):
    def test_the_week_of_the_guards(self):
        g = engine.guards_of(PERF, 2)
        self.assertEqual((g["runs"], g["slow"], g["slow_s"]), (1000, 8, 10.0))
        self.assertEqual([r["category"] for r in g["busiest"]], ["shell", "edit"])
        self.assertEqual([(r["category"], r["slow"]) for r in g["slowest"]], [("untagged", 5), ("shell", 3)])

    def test_an_answer_that_is_not_one_is_none(self):
        self.assertIsNone(engine.guards_of(None, 2))
        self.assertIsNone(engine.guards_of([], 2))


class Main(unittest.TestCase):
    def test_one_failure_makes_the_branch_red_and_names_it(self):
        m = engine.main_of([{"name": "tests", "status": "completed", "conclusion": "failure"},
                            {"name": "lint", "status": "completed", "conclusion": "success"},
                            {"name": "docs", "status": "completed", "conclusion": "skipped"},
                            {"name": "build", "status": "in_progress", "conclusion": None}])
        self.assertEqual((m["state"], m["failing"], m["success"], m["skipped"], m["running"]),
                         ("red", ["tests"], 1, 1, 1))

    def test_green_running_and_nothing(self):
        ok = {"name": "t", "status": "completed", "conclusion": "success"}
        self.assertEqual(engine.main_of([ok])["state"], "green")
        self.assertEqual(engine.main_of([ok, {"name": "b", "status": "queued"}])["state"], "running")
        self.assertEqual(engine.main_of([{"name": "d", "status": "completed", "conclusion": "skipped"}])["state"], "none")
        self.assertIsNone(engine.main_of(None))


class Reading(unittest.TestCase):
    def test_what_was_not_read_is_said_with_the_setting_to_fill(self):
        doc = engine.reading(None, None, {**ST, "repo": ""}, NOW, asked_engine=False)
        self.assertEqual((doc["guards"], doc["main"]), (None, None))
        self.assertIn("engine.brain", doc["errors"][0])
        self.assertIn("engine.repo", doc["errors"][1])
        doc = engine.reading(PERF, [], ST, NOW)
        self.assertEqual((doc["errors"], doc["main"]["state"], doc["guards"]["runs"]), ([], "none", 1000))


if __name__ == "__main__":
    unittest.main()
