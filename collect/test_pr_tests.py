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
        self.assertEqual((got["state"], pt.zone_of(got["state"], ["full", "review"])), ("queued", "waiting"))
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


class Sizes(unittest.TestCase):
    def size(self, *files, total=None, count=None, **opts):
        nodes = [{"path": p, "additions": a, "deletions": d} for p, a, d in files]
        return pt.size_of({"additions": total or sum(a for _, a, _ in files), "deletions": 0 if total else sum(d for _, _, d in files),
                           "changedFiles": count or len(files), "files": {"nodes": nodes}}, {**pt.DEFAULTS, **opts})

    def test_each_step_belongs_to_the_bigger_plane(self):
        self.assertEqual([self.size(("a.py", n, 0))["size"] for n in (0, 49, 50, 299, 300, 999, 1000, 4999, 5000, 500000)],
                         [0, 0, 1, 1, 2, 2, 3, 3, 4, 4])

    def test_the_lines_a_tool_writes_are_told_apart(self):
        got = self.size(("src/a.py", 20, 10), ("web/pnpm-lock.yaml", 4000, 900), ("web/vendor/lib.js", 9000, 0), ("docs/vendoring.md", 5, 0))
        self.assertEqual((got["lines"], got["by_tool"], got["size"], got["files"]), (35, 13900, 0, 4))

    def test_past_the_files_read_it_is_not_sure(self):
        got = self.size(("a.py", 10, 0), total=8000, count=90)
        self.assertEqual((got["size"], got["lines"], got["sure"]), (4, 8000, False))

    def test_the_steps_are_the_owner_s_and_there_are_five_planes(self):
        self.assertEqual(self.size(("a.py", 60, 0), sizes=[100, 200, 300, 400])["size"], 0)
        self.assertEqual(self.size(("a.py", 9999, 0), sizes=[1, 2, 3, 4, 5, 6])["size"], 4)


class Zones(unittest.TestCase):
    def test_where_a_pull_request_stands(self):
        def zone(state, checks, **opts):
            opts = {**pt.DEFAULTS, **opts}
            rollup = {"contexts": {"totalCount": len(checks), "nodes": checks}}
            state_of = pt.tests_of(rollup, opts)["state"]
            return pt.zone_of(state_of, pt.missing(state, state_of, pt.steps_of(rollup, state_of, "me/app", opts)))

        full, read = status("ci/full", "SUCCESS"), status("review", "SUCCESS")
        self.assertEqual(zone("draft", [full, read]), "parked")
        self.assertEqual(zone("free", [status("ci/full", "PENDING")]), "control")
        self.assertEqual(zone("conflict", [full, read]), "waiting")
        self.assertEqual(zone("free", [status("ci/full", "FAILURE"), read]), "waiting")
        self.assertEqual(zone("free", []), "waiting")
        self.assertEqual(zone("free", [read]), "waiting")               # read again, and no test says it works
        self.assertEqual(zone("crossing", [full]), "review")
        self.assertEqual(zone("free", [full, status("review", "FAILURE")]), "review")
        self.assertEqual(zone("crossing", [full, read]), "ready")
        # a quick suite is not the proof the repository asks for
        proof = {"me/*": {"quick": ["ci/quick"], "full": ["ci/full"]}}
        self.assertEqual(zone("free", [status("ci/quick", "SUCCESS"), read], proof=proof), "waiting")
        self.assertEqual(zone("free", [status("ci/quick", "SUCCESS"), full, read], proof=proof), "ready")

    def test_a_prototype_is_said_by_its_label_and_stands_apart_whatever_its_tests(self):
        def pr(*names):
            return {"title": "A prototype of the door", "labels": {"totalCount": len(names), "nodes": [{"name": n} for n in names]}}
        self.assertTrue(pt.is_prototype(pr("ui", "Prototype"), pt.DEFAULTS))
        self.assertFalse(pt.is_prototype(pr("ui"), pt.DEFAULTS))        # a title is not guessed
        self.assertFalse(pt.is_prototype(pr(), pt.DEFAULTS))            # read, and there is none
        self.assertTrue(pt.is_prototype(pr("kind/mock-up"), {**pt.DEFAULTS, "prototype": ["*/mock*"]}))
        many = [{"name": f"l{n}"} for n in range(12)]
        self.assertTrue(pt.is_prototype({"labels": {"totalCount": 13, "nodes": [*many, {"name": "prototype"}]}}, pt.DEFAULTS))
        self.assertFalse(pt.is_prototype({"labels": {"totalCount": 12, "nodes": many}}, pt.DEFAULTS))
        self.assertTrue(pt.is_prototype({"labels": {"totalCount": 13, "nodes": many}}, pt.DEFAULTS))    # one was not read
        for unread in ({}, {"labels": None}, {"labels": {}}, {"labels": {"nodes": []}}, {"labels": {"totalCount": None, "nodes": []}},
                       {"labels": {"totalCount": 1, "nodes": None}}, {"labels": {"totalCount": 1, "nodes": [None]}},
                       {"labels": {"totalCount": 1, "nodes": [{"name": None}]}}):
            self.assertTrue(pt.is_prototype(unread, pt.DEFAULTS), unread)
        done = {"quick": None, "full": "ok", "review": "ok"}
        self.assertEqual(pt.zone_of("green", pt.missing("free", "green", done, True)), "prototype")
        self.assertEqual(pt.zone_of("running", pt.missing("draft", "running", done, True)), "prototype")
        self.assertEqual(pt.zone_of("green", pt.missing("free", "green", done)), "ready")

    def test_the_steps_say_what_is_proven_and_what_nobody_said(self):
        opts = {**pt.DEFAULTS, "proof": {"me/app": {"quick": ["ci/quick"], "full": ["ci/full"]}}}
        rollup = {"contexts": {"totalCount": 2, "nodes": [status("ci/quick", "SUCCESS"), status("review", "PENDING")]}}
        self.assertEqual(pt.steps_of(rollup, "green", "me/app", opts), {"quick": "ok", "full": "none", "review": "run"})
        self.assertEqual(pt.steps_of(rollup, "green", "me/other", opts), {"quick": None, "full": "ok", "review": "run"})
        self.assertEqual(pt.steps_of(None, "refused", "me/other", opts), {"quick": None, "full": "none", "review": "none"})


if __name__ == "__main__":
    unittest.main()
