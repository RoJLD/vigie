"""python -m unittest test_coverage   (no network: the rules only)"""

import datetime as dt
import unittest

import coverage

TABLE = coverage.DEFAULTS["kinds"]


def ago(days=0.0, seconds=0.0):
    return (coverage.NOW - dt.timedelta(days=days, seconds=seconds)).isoformat()


def a_run(days=0.0, took=120, conclusion="success", status="completed", **kw):
    """A run that ended `days` ago and lasted `took` seconds."""
    return {"id": 1, "name": "ci", "status": status, "conclusion": conclusion, "started": ago(days, took),
            "updated": ago(days), "event": "push", "branch": "main", **kw}


def state(runs, stepless=lambda r: (False, "")):
    return coverage.workflow_state(runs, 30, stepless)


def wf(st, real_days=None, kinds=("test",), name="ci", note=""):
    return {"name": name, "state": st, "last_real": ago(real_days) if real_days is not None else "", "kinds": list(kinds),
            "note": note}


class Kinds(unittest.TestCase):
    def test_read_from_the_text(self):
        self.assertEqual(coverage.kinds_of("ci.yml", "run: pytest -q\nrun: ruff check .", TABLE), ["test", "lint"])

    def test_read_from_the_file_name(self):
        self.assertEqual(coverage.kinds_of(".github/workflows/gitleaks.yml", "", TABLE), ["security", "secrets"])

    def test_nothing_recognised(self):
        self.assertEqual(coverage.kinds_of("x.yml", "run: echo hello", TABLE), [])

    def kinds(self, steps, name="ci.yml", head="on: push\njobs:\n  a:\n    runs-on: x\n"):
        return coverage.workflow_kinds(name, head + "    steps:\n" + steps, TABLE)

    def test_a_comment_or_a_disabled_step_scans_nothing(self):
        live = "      - run: pytest -q\n"
        self.assertEqual(self.kinds(live + "      - uses: x/gitleaks-action@v2\n")["kinds"], ["test", "security", "secrets"])
        for dead in ("      # - uses: x/gitleaks-action@v2\n",
                     "      - uses: x/gitleaks-action@v2\n        if: false\n",
                     "      - if: ${{ false }}\n        run: gitleaks detect\n",
                     "      - run: |\n          echo start\n          # gitleaks detect\n"):
            self.assertEqual(self.kinds(live + dead), {"kinds": ["test"]}, dead)

    def test_a_file_whose_jobs_are_all_off_has_no_kind_whatever_its_name(self):
        self.assertEqual(self.kinds("      - run: gitleaks detect\n        if: false\n", "gitleaks.yml"), {"kinds": []})

    def test_a_file_that_could_not_be_read_says_unknown_never_none(self):
        for text in (None, "jobs: &all\n  a: {}\n"):
            got = coverage.workflow_kinds("ci.yml", text, TABLE)
            self.assertEqual(got, {"kinds": [], "unread": True})
            cells = coverage.kind_cells([{**wf("ok", 1), **got}, wf("ok", 1)], {}, 14)
            self.assertEqual((cells["test"], cells["secrets"], cells["deps"]), ("runs", "unknown", "none"))


class WorkflowState(unittest.TestCase):
    def test_no_run(self):
        self.assertEqual(state([])["state"], "never")

    def test_green_and_red_are_both_real(self):
        self.assertEqual(state([a_run()])["state"], "ok")
        s = state([a_run(conclusion="failure")])
        self.assertEqual((s["state"], bool(s["last_real"])), ("red", True))

    def test_a_short_failure_without_a_step_is_a_phantom(self):
        s = state([a_run(took=8, conclusion="failure")], lambda r: (True, "not started: payments"))
        self.assertEqual((s["state"], s["last_real"], s["note"]), ("phantom", "", "not started: payments"))

    def test_a_short_failure_that_ran_a_step_is_red(self):
        self.assertEqual(state([a_run(took=8, conclusion="failure")])["state"], "red")

    def test_a_refusal_that_waited_in_a_queue_is_still_a_phantom(self):
        self.assertEqual(state([a_run(took=200, conclusion="failure")], lambda r: (True, ""))["state"], "phantom")

    def test_the_last_real_run_is_found_behind_the_phantoms(self):
        runs = [a_run(0, took=8, conclusion="failure"), a_run(1, took=8, conclusion="failure"), a_run(5)]
        s = state(runs, lambda r: (True, ""))
        self.assertEqual(s["state"], "phantom")
        self.assertEqual(s["last_real"], runs[2]["updated"])

    def test_a_fast_success_is_not_asked_about(self):
        def never(r):
            raise AssertionError("a success is not looked at")
        self.assertEqual(coverage.workflow_state([a_run(took=5)], 30, never)["state"], "ok")

    def test_three_reads_at_most(self):
        asked = []
        runs = [a_run(d, took=8, conclusion="failure") for d in range(10)]
        coverage.workflow_state(runs, 30, lambda r: (asked.append(r), (True, ""))[1])
        self.assertEqual(len(asked), 3)

    def test_skipped_and_cancelled_runs_say_nothing(self):
        self.assertEqual(state([a_run(conclusion="skipped"), a_run(conclusion="cancelled"), a_run(2)])["state"], "ok")

    def test_a_run_in_progress_stays_shown_and_the_last_real_one_is_kept(self):
        s = state([a_run(status="in_progress", conclusion=""), a_run(1)])
        self.assertEqual((s["state"], bool(s["last_real"])), ("running", True))


class Verdict(unittest.TestCase):
    def v(self, workflows, statuses=()):
        return coverage.verdict_of(workflows, list(statuses), 14)[0]

    def test_nothing(self):
        self.assertEqual(self.v([]), "none")

    def test_declared_only(self):
        self.assertEqual(self.v([wf("never")]), "declared")
        self.assertEqual(self.v([wf("unread")]), "declared")

    def test_a_recent_real_run_verifies_even_red(self):
        self.assertEqual(self.v([wf("ok", 1)]), "verified")
        verdict, why = coverage.verdict_of([wf("red", 1)], [], 14)
        self.assertEqual(verdict, "verified")
        self.assertIn("en échec : ci", why)

    def test_an_old_real_run_is_stale(self):
        self.assertEqual(self.v([wf("ok", 40)]), "stale")

    def test_phantoms_alone_are_a_phantom_even_with_an_old_real_run(self):
        self.assertEqual(self.v([wf("phantom")]), "phantom")
        self.assertEqual(self.v([wf("phantom", 3)]), "phantom")

    def test_one_real_workflow_beside_a_phantom_verifies_and_says_so(self):
        verdict, why = coverage.verdict_of([wf("ok", 1), wf("phantom", name="qa")], [], 14)
        self.assertEqual(verdict, "verified")
        self.assertIn("refusée", why)

    def test_a_status_posted_by_another_runner_verifies(self):
        self.assertEqual(self.v([wf("phantom")], [{"context": "hub-ci/local", "state": "success", "age": 2}]), "verified")
        self.assertEqual(self.v([], [{"context": "hub-ci/local", "state": "pending", "age": 2}]), "stale")


class Cells(unittest.TestCase):
    def test_the_best_state_of_a_kind_wins(self):
        cells = coverage.kind_cells([wf("phantom", kinds=["test", "lint"]), wf("ok", 1, kinds=["test"]),
                                     wf("never", kinds=["build"])], {"file": ""}, 14)
        self.assertEqual((cells["test"], cells["lint"], cells["build"], cells["security"]),
                         ("runs", "phantom", "declared", "none"))

    def test_an_audit_of_dependencies_is_not_a_secret_scan(self):
        audit = coverage.kind_cells([wf("ok", 1, kinds=coverage.kinds_of("audit.yml", "run: pnpm audit", TABLE))],
                                    {"file": ""}, 14)
        self.assertEqual((audit["security"], audit["secrets"]), ("runs", "none"))
        scan = coverage.kind_cells([wf("ok", 1, kinds=coverage.kinds_of("scan.yml", "uses: x/gitleaks-action", TABLE))],
                                   {"file": ""}, 14)
        self.assertEqual((scan["security"], scan["secrets"]), ("runs", "runs"))

    def test_a_kind_this_version_does_not_know_is_skipped(self):
        self.assertNotIn("later", coverage.kind_cells([wf("ok", 1, kinds=["later"])], {"file": ""}, 14))

    def test_dependency_updates(self):
        self.assertEqual(coverage.kind_cells([], {"file": ".github/dependabot.yml", "ran": False}, 14)["deps"], "declared")
        self.assertEqual(coverage.kind_cells([], {"file": ".github/dependabot.yml", "ran": True}, 14)["deps"], "runs")


class Scope(unittest.TestCase):
    def test_forks_old_and_ignored_repositories_are_left_out(self):
        cov = {**coverage.DEFAULTS, "ignore": ["me/scratch-*"]}
        self.assertTrue(coverage.wanted("me/app", False, ago(1), cov))
        self.assertFalse(coverage.wanted("me/app", True, ago(1), cov))
        self.assertFalse(coverage.wanted("me/app", False, ago(90), cov))
        self.assertFalse(coverage.wanted("me/scratch-1", False, ago(1), cov))


if __name__ == "__main__":
    unittest.main()
