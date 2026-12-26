"""python -m unittest test_runner_load   (no network: the rules only)"""

import unittest

import runner_load as rl

DAYS = ["2026-01-01", "2026-01-02"]


def api_job(wait=10, took=120, labels=("ubuntu-latest",), group="GitHub Actions", runner="GitHub Actions 7",
            steps=True, name="test", day="2026-01-02"):
    start = 3600
    stamp = lambda s: f"{day}T{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}Z"
    return {"name": name, "created_at": stamp(start - wait), "started_at": stamp(start),
            "completed_at": stamp(start + took) if took is not None else None, "conclusion": "success",
            "runner_name": runner, "runner_group_name": group, "labels": list(labels),
            "steps": [{"name": "run"}] if steps else []}


def a_job(wait=10.0, took=120.0, pool="hébergé · ubuntu-latest", repo="me/app", name="test", day="2026-01-02",
          weight=0.0):
    return {"name": name, "pool": pool, "kind": "hosted", "day": day, "wait": wait, "took": took, "state": "success",
            "repo": repo, "weight": weight}


class Pools(unittest.TestCase):
    def test_a_hosted_runner_is_pooled_by_its_label(self):
        self.assertEqual(rl.pool_of(api_job()), ("hébergé · ubuntu-latest", "hosted"))
        self.assertEqual(rl.pool_of(api_job(labels=("windows-latest",)))[0], "hébergé · windows-latest")

    def test_a_self_hosted_runner_stands_alone(self):
        self.assertEqual(rl.pool_of(api_job(labels=("self-hosted", "linux"), group="Default", runner="my-runner")),
                         ("my-runner", "self"))


class Shape(unittest.TestCase):
    def test_timings(self):
        j = rl.shape(api_job(wait=30, took=90))
        self.assertEqual((j["wait"], j["took"], j["day"]), (30.0, 90.0, "2026-01-02"))

    def test_a_job_that_ran_no_step_was_on_no_runner(self):
        self.assertIsNone(rl.shape(api_job(steps=False)))

    def test_a_job_still_running_has_no_duration_yet(self):
        j = rl.shape(api_job(took=None))
        self.assertEqual((j["took"], j["state"]), (None, "running"))


class Bill(unittest.TestCase):
    W = rl.DEFAULTS["weights"]

    def test_a_public_repository_and_a_self_hosted_runner_cost_nothing(self):
        self.assertEqual(rl.weight_of("hébergé · windows-latest", False, self.W), 0.0)
        self.assertEqual(rl.weight_of("my-runner", True, self.W), 0.0)

    def test_a_private_repository_pays_by_system(self):
        self.assertEqual(rl.weight_of("hébergé · ubuntu-latest", True, self.W), 1)
        self.assertEqual(rl.weight_of("hébergé · windows-latest", True, self.W), 2)
        self.assertEqual(rl.weight_of("hébergé · macos-14", True, self.W), 10)


class Figures(unittest.TestCase):
    def test_minutes_waits_and_days(self):
        s = rl.summarise([a_job(wait=10, took=120), a_job(wait=30, took=60, day="2026-01-01"),
                          a_job(wait=20, took=None)], DAYS, 120)
        self.assertEqual((s["jobs"], s["running"], s["minutes"], s["wait_median"]), (3, 1, 3.0, 20))
        self.assertEqual(s["per_day"], [1.0, 2.0])
        self.assertFalse(s["short"])

    def test_a_pool_short_of_runners(self):
        jobs = [a_job(wait=5)] * 5 + [a_job(wait=600)] * 5
        self.assertTrue(rl.summarise(jobs, DAYS, 120)["short"])
        self.assertFalse(rl.summarise([], DAYS, 120)["short"])

    def test_the_bill_counts_weighted_minutes(self):
        self.assertEqual(rl.summarise([a_job(took=600, weight=2)], DAYS, 120)["billed"], 20.0)

    def test_the_heaviest_jobs_come_first(self):
        rows = rl.heaviest([a_job(took=60, name="lint"), a_job(took=3000, name="windows"),
                            a_job(took=3600, name="windows"), a_job(took=None, name="running")])
        self.assertEqual([r["job"] for r in rows], ["windows", "lint"])
        self.assertEqual((rows[0]["runs"], rows[0]["minutes"], rows[0]["median"], rows[0]["longest"]),
                         (2, 110.0, 55.0, 60.0))


if __name__ == "__main__":
    unittest.main()
