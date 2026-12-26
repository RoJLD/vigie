"""The rules of dependencies.py, on an invented result of release_impact: no git is run."""

import datetime as dt
import unittest

import dependencies

NOW = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
RES = {"range": "v1..main", "files": 40,
       "contracts": {"cli": {"status": "M", "new": "A", "old": "D", "moved": "R"}, "other": {"format": "M"}},
       "consumers": [{"name": "quiet", "reads": 0, "declared": False, "changed": [], "removed": []},
                     {"name": "safe", "reads": 5, "declared": False, "changed": [], "removed": []},
                     {"name": "touched", "reads": 2, "declared": True, "changed": ["status"], "removed": []},
                     {"name": "broken", "reads": 9, "declared": False, "changed": ["status"], "removed": ["old"]},
                     {"name": "away", "missing": True}]}


class Reading(unittest.TestCase):
    def test_the_worst_first_and_what_each_waits_on(self):
        doc = dependencies.reading("engine", RES, [], NOW)
        self.assertEqual([(r["name"], r["state"]) for r in doc["consumers"]],
                         [("broken", "removed"), ("touched", "changed"), ("safe", "safe"), ("quiet", "none"),
                          ("away", "missing")])
        self.assertEqual(doc["counts"], {"removed": 1, "changed": 1, "safe": 1, "none": 1, "missing": 1})
        self.assertEqual(doc["contracts"], {"cli_changed": 1, "cli_new": 1, "cli_removed": 2, "other_changed": 1,
                                            "other_new": 0})

    def test_declared_links_are_kept_when_they_name_both_ends(self):
        doc = dependencies.reading("engine", RES, [{"from": "kit", "to": "app", "why": "installs it"}, {"from": "x"},
                                                   "noise"], NOW)
        self.assertEqual(doc["links"], [{"from": "kit", "to": "app", "why": "installs it"}])

    def test_a_result_that_could_not_be_computed_is_said(self):
        doc = dependencies.reading("engine", None, [], NOW, error="no tag")
        self.assertEqual((doc["consumers"], doc["error"]), ([], "no tag"))


if __name__ == "__main__":
    unittest.main()
