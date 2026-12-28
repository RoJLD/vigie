"""python -m unittest test_pr_tests   (no network: the rules only)"""

import unittest

import pr_tests as pt


def job(name, status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion if status == "COMPLETED" else None}


def status(context, state="SUCCESS", description=""):
    return {"__typename": "StatusContext", "context": context, "state": state, "description": description}


def tests(*nodes, total=None, jobs=True, **opts):
    return pt.tests_of({"contexts": {"totalCount": total or len(nodes), "nodes": list(nodes)}}, {**pt.DEFAULTS, **opts}, jobs)


def cats(got):
    return {c["name"]: (c["done"], c["total"], c["bad"], c["run"]) for c in got["cats"]}


class Jobs(unittest.TestCase):
    def test_each_category_says_how_far_its_jobs_are(self):
        got = tests(job("tests (windows, 1)"), job("tests (windows, 2)", "IN_PROGRESS"), job("tests (windows, 3)", "QUEUED"),
                    job("lint"), job("compat-prev", conclusion="FAILURE"), job("release-tag", conclusion="SKIPPED"), job("voice"))
        self.assertEqual(got["state"], "running")
        self.assertEqual(cats(got), {"Compatibilité": (1, 1, 1, 0), "Écriture du code": (1, 1, 0, 0),
                                     "Tests sous Windows": (1, 3, 0, 1), pt.OTHER: (1, 1, 0, 0)})

    def test_jobs_that_only_wait_for_a_machine_are_not_tests_under_way(self):
        got = tests(job("tests (linux)", "QUEUED"), job("tests (windows)", "QUEUED"))
        self.assertEqual((got["state"], pt.zone_of("free", got["state"], True)), ("queued", "waiting"))
        self.assertEqual(tests(job("lint"), job("tests (linux)", "QUEUED"))["state"], "queued")     # the rest waits
        self.assertEqual(tests(job("tests (linux)", "QUEUED"), job("lint", "IN_PROGRESS"))["state"], "running")
        self.assertEqual(tests(job("tests (linux)", "QUEUED"), status("ci/local", "PENDING"))["state"], "running")

    def test_red_once_over_and_green_only_when_all_was_read(self):
        self.assertEqual(tests(job("tests"), job("lint", conclusion="CANCELLED"))["state"], "red")
        self.assertEqual(tests(job("tests"))["state"], "green")
        cut = tests(job("tests"), total=90)
        self.assertEqual((cut["state"], cut["partial"]), ("none", True))

    def test_refused_jobs_say_nothing_and_a_status_still_speaks(self):
        self.assertEqual(tests(job("tests", conclusion="FAILURE"), jobs=False), {"state": "refused", "cats": [], "partial": False})
        self.assertEqual(tests(job("tests", conclusion="FAILURE"), status("ci/local"), jobs=False)["state"], "green")
        self.assertEqual(pt.tests_of(None, pt.DEFAULTS)["state"], "none")


class Statuses(unittest.TestCase):
    def test_a_step_said_while_it_runs_is_a_progress(self):
        got = tests(status("ci/local", "PENDING", "step 7 of 7: The app's tests, 49 of 112 files"), status_names={"ci/local": "Suite entière"})
        c = got["cats"][0]
        self.assertEqual((got["state"], c["name"], c["done"], c["total"], c["run"], c["step"], c["files"]),
                         ("running", "Suite entière", 6, 7, 1, "The app's tests", [49, 112]))
        c = tests(status("ci/local", "PENDING", "step 8 of 7: One more"))["cats"][0]
        self.assertEqual((c["done"], c["total"], c["step"], c["files"]), (7, 8, "One more", None))
        c = tests(status("ci/local", "PENDING", "step 0 of 0: Not yet"))["cats"][0]
        self.assertEqual((c["done"], c["total"]), (0, 1))       # never under zero: it is drawn as a width

    def test_another_text_is_never_read_as_one(self):
        c = tests(status("ci/other", "PENDING", "3 of 7 done"))["cats"][0]
        self.assertEqual((c["done"], c["total"], c["run"], c["step"]), (0, 1, 1, ""))

    def test_a_verdict_keeps_its_duration_and_a_review_is_no_test(self):
        got = tests(status("ci/local", "FAILURE", "failure in 84 s, main 1234 merged"), status("team/review"))
        self.assertEqual((got["state"], len(got["cats"]), got["cats"][0]["seconds"], got["cats"][0]["bad"]), ("red", 1, 84, 1))


class Zones(unittest.TestCase):
    def test_where_a_pull_request_stands(self):
        self.assertEqual(pt.zone_of("draft", "running", True), "parked")
        self.assertEqual(pt.zone_of("free", "running", True), "control")
        self.assertEqual(pt.zone_of("conflict", "green", True), "waiting")
        self.assertEqual(pt.zone_of("free", "red", True), "waiting")
        self.assertEqual(pt.zone_of("free", "none", True), "waiting")
        self.assertEqual(pt.zone_of("free", "none", False), "ready")
        self.assertEqual(pt.zone_of("crossing", "green", True), "ready")
        self.assertEqual(pt.zone_of("free", "refused", True), "ready")


if __name__ == "__main__":
    unittest.main()
