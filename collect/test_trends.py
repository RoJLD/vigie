"""python -m unittest test_trends   (no network: invented readings)"""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import trends

NOW = dt.datetime(2026, 3, 1, 12, tzinfo=dt.timezone.utc)


def at(days=0.0):
    return (NOW - dt.timedelta(days=days)).isoformat()


def p(days, n, reading="tower", unread=0):
    return {"reading": reading, "at": at(days), "unread": unread, "figures": {"open": n}}


def values(points, key="tower.open"):
    return next((s["points"] for s in trends.series(points, NOW) if s["key"] == key), None)


class Points(unittest.TestCase):
    def test_the_figures_of_the_queues_and_of_the_speed(self):
        rows = [{"cat": c} for c in ("free", "ordered", "hold", "ci_red", "branch")]
        self.assertEqual(trends.point("tower", {"at": at(), "rows": rows})["figures"],
                         {"open": 4, "ready": 2, "held": 1, "red": 1})
        d = {"at": at(), "repos": [{"merged": [{"minutes": 10}, {"minutes": 50}]}, {"merged": [{"minutes": 20}]}, {}]}
        self.assertEqual(trends.point("departures", d)["figures"], {"merged": 3, "lead": 20})
        self.assertEqual(trends.point("departures", {"at": at(), "repos": []})["figures"], {"merged": 0})

    def test_a_reading_without_what_is_needed_gives_no_point(self):
        for doc in ({}, {"at": at()}, {"at": "x", "rows": []}, {"at": at(), "rows": [3]}):
            self.assertIsNone(trends.point("tower", doc))

    def test_a_repository_that_stopped_tagging_waits_for_no_version(self):
        doc = {"at": at(), "wagons": [{"state": "loaded", "ahead": 3}, {"state": "lapsed", "ahead": 900}, {"state": "gesture", "ahead": None}]}
        self.assertEqual(trends.point("release_train", doc)["figures"], {"loaded": 3})

    def test_the_same_reading_is_kept_once(self):
        self.assertEqual(trends.newer([p(1, 3)], [p(1, 3), p(0, 4, "security")]), [p(0, 4, "security")])
        self.assertEqual(trends.newer([p(1, 3)], [p(0, 4)]), [p(0, 4)])


class Series(unittest.TestCase):
    def test_one_value_a_day_the_last(self):
        self.assertEqual(values([p(1, 5), p(1.2, 9), p(0, 3)]), [["2026-02-28", 5], ["2026-03-01", 3]])

    def test_a_day_that_missed_a_source_is_a_hole_not_a_fall(self):
        self.assertEqual([v for _, v in values([p(2, 9), p(1, 2, unread=1), p(0, 8)])], [9, None, 8])

    def test_a_source_that_never_answers_hides_nothing(self):
        self.assertEqual([v for _, v in values([p(1, 9, unread=1), p(0, 8, unread=1)])], [9, 8])

    def test_a_source_gone_for_good_hides_a_week_not_the_rest(self):
        points = [p(20, 9)] + [p(d, d, unread=1) for d in range(19, -1, -1)]
        got = [v for _, v in values(points)]
        self.assertEqual((got[0], got[1:8], got[8:]), (9, [None] * 7, list(range(12, -1, -1))))

    def test_points_that_do_not_say_what_was_read_hide_nothing(self):
        self.assertEqual([v for _, v in values([p(2, 9, unread=None), p(1, 8, unread=2), p(0, 7, unread=2)])], [9, 8, 7])

    def test_older_than_the_window_is_not_drawn(self):
        self.assertIsNone(values([p(trends.DAYS + 1, 9)]))

    def test_old_points_are_thinned_to_one_a_day(self):
        recent, old = [p(0, 1), p(0.1, 2)], [p(50, 3), p(50.1, 4), p(51, 5)]
        self.assertEqual(trends.pruned(old + recent, NOW), [old[0], old[2], *recent])


class Run(unittest.TestCase):
    def run_in(self, d):
        with mock.patch.object(sys, "argv", ["trends.py", "--out", str(d)]), mock.patch("builtins.print"), \
                mock.patch.object(trends, "NOW", NOW):
            self.assertEqual(trends.main(), 0)
        return trends.lines(d / "trends.jsonl"), json.loads((d / "trends.json").read_text(encoding="utf-8"))

    def test_it_starts_from_the_tower_s_history_then_adds_what_is_new(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "history.jsonl").write_text(json.dumps({"at": at(2), "counts": {"hold": 1, "free": 2, "branch": 9}})
                                             + "\n{cut", encoding="utf-8")
            (d / "tower.json").write_text(json.dumps({"at": at(1), "rows": [{"cat": "free"}]}), encoding="utf-8")
            (d / "security.json").write_text("{half", encoding="utf-8")
            kept, doc = self.run_in(d)
            self.assertEqual([x["figures"]["open"] for x in kept], [3, 1])
            self.assertEqual(len(self.run_in(d)[0]), 2)
            self.assertEqual(doc["series"][0]["points"], [["2026-02-27", 3], ["2026-02-28", 1]])
            self.assertIsNone(kept[0]["unread"])

    def test_points_first_written_as_fully_read_are_put_right(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "history.jsonl").write_text(json.dumps({"at": at(2), "counts": {"free": 3}}), encoding="utf-8")
            wrong = {**trends.first_points(d)[0], "unread": 0}
            (d / "trends.jsonl").write_text(json.dumps(wrong) + "\n" + json.dumps(p(1, 5, unread=2)) + "\n", encoding="utf-8")
            kept, doc = self.run_in(d)
            self.assertEqual([v for _, v in doc["series"][0]["points"]], [3, 5])
            self.assertEqual([q["unread"] for q in kept], [None, 2])

    def test_a_reading_kept_already_takes_the_figures_counted_now(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "trends.jsonl").write_text(json.dumps({"reading": "release_train", "at": at(1), "unread": 0, "figures": {"old": 9}}) + "\n",
                                            encoding="utf-8")
            (d / "release_train.json").write_text(json.dumps({"at": at(1), "wagons": [{"state": "loaded", "ahead": 3}]}), encoding="utf-8")
            kept, doc = self.run_in(d)
            self.assertEqual([q["figures"] for q in kept], [{"loaded": 3}])
            self.assertEqual([v for _, v in doc["series"][0]["points"]], [3])


if __name__ == "__main__":
    unittest.main()
