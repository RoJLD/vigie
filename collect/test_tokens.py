"""The rules of tokens.py, on invented secrets, workflows and logs: no network."""

import datetime as dt
import json
import unittest
from unittest import mock

import tokens

NOW = dt.datetime(2030, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
ST = {**tokens.DEFAULTS, "accesses": "list.json"}
FLOW = """name: Review
on: workflow_dispatch
jobs:
  sort:
    runs-on: ubuntu-latest
    steps:
      - name: Sort
        run: echo
  read:
    name: ${{ matrix.case.name }}
    steps:
      - env:
          KEY: ${{ secrets.MODEL_TOKEN }}
        run: ./read.sh
"""
SET = "2030-01-05T10:00:00Z"


def tried(at="2030-01-06T10:00:00Z", refused=False, conclusion="success"):
    return {"at": at, "workflow": "Review", "url": "https://example.org/1", "refused": refused, "conclusion": conclusion}


class Uses(unittest.TestCase):
    def test_a_name_is_whole(self):
        self.assertTrue(tokens.uses("${{ secrets.MODEL_TOKEN }}", "MODEL_TOKEN"))
        self.assertTrue(tokens.uses("${{ secrets['MODEL_TOKEN'] }}", "MODEL_TOKEN"))
        self.assertFalse(tokens.uses("${{ secrets.MODEL_TOKEN_OLD }}", "MODEL_TOKEN"))

    def test_only_the_jobs_that_name_it_count(self):
        everywhere, with_it, without = tokens.jobs_using(FLOW, "MODEL_TOKEN")
        self.assertEqual((everywhere, with_it, without), (False, ["${{ matrix.case.name }}"], ["sort"]))
        self.assertFalse(tokens.may_have_used("sort", everywhere, with_it, without))
        self.assertTrue(tokens.may_have_used("a name computed at run time", everywhere, with_it, without))

    def test_named_above_the_jobs_every_job_sees_it(self):
        text = "env:\n  KEY: ${{ secrets.MODEL_TOKEN }}\njobs:\n  sort:\n    steps: []\n"
        self.assertTrue(tokens.may_have_used("sort", *tokens.jobs_using(text, "MODEL_TOKEN")))


class Refused(unittest.TestCase):
    def test_what_a_provider_answers(self):
        for line in ("Failed to authenticate. API Error: 401 Invalid bearer token", "remote: Bad credentials",
                     "HTTP 401: Unauthorized", "git@host: Permission denied (publickey)."):
            self.assertTrue(tokens.refused("ok\n" + line), line)

    def test_a_script_printed_by_the_code_host_or_a_plain_number_is_not_one(self):
        self.assertFalse(tokens.refused('\x1b[36;1mgrep -q "Bad credentials" out.txt\x1b[0m'))
        self.assertFalse(tokens.refused("401 tests passed\npersist-credentials: false"))


class Judge(unittest.TestCase):
    def state(self, t, days=None, used=True, read=True):
        return tokens.judge(SET, t, days, 14, used, read)[0]

    def test_a_green_run_that_swallowed_a_refusal_is_refused(self):
        self.assertEqual(self.state(tried(refused=True)), "refused")

    def test_a_try_older_than_the_deposit_says_nothing(self):
        self.assertEqual(self.state(tried(at="2030-01-04T10:00:00Z", refused=True)), "untried")
        self.assertEqual(self.state(None), "untried")

    def test_the_end_then_the_failure(self):
        self.assertEqual(self.state(tried(), -1), "expired")
        self.assertEqual(self.state(tried(), 14), "soon")
        self.assertEqual(self.state(tried(conclusion="failure"), 15), "failed")
        self.assertEqual(self.state(tried(), 15), "ok")

    def test_what_was_not_read_is_never_fine(self):
        self.assertEqual(self.state(tried(refused=None)), "unknown")
        self.assertEqual(self.state(tried(), read=False), "unknown")


class Accesses(unittest.TestCase):
    def one(self, **more):
        return {"id": "model-ci", "service": "model", "machine": "cloud", "purpose": "free text", "ends": "2030-01-20", **more}

    def test_cut_down_and_sorted(self):
        rows, wrong = tokens.accesses_of({"v": 1, "accesses": [
            self.one(id="b", ends="never"), self.one(), self.one(id="c", ends="2030-01-01", renews=True),
            self.one(id="d", ends="2030-03-01", renew="https://example.org/t?key=x")]}, NOW.date(), 14)
        self.assertEqual((wrong, [(r["id"], r["state"]) for r in rows]),
                         ("", [("c", "expired"), ("model-ci", "soon"), ("b", "endless"), ("d", "ok")]))
        self.assertNotIn("free text", json.dumps(rows))
        self.assertEqual(rows[3]["renew"], "")

    def test_a_name_out_of_shape_is_refused_and_not_repeated(self):
        rows, wrong = tokens.accesses_of({"v": 1, "accesses": [self.one(id="Ab_VALUE")]}, NOW.date(), 14)
        self.assertEqual(rows, [])
        self.assertNotIn("VALUE", wrong)


class Reading(unittest.TestCase):
    def secret(self, **more):
        return {"repo": "me/app", "url": "u", "environment": "review", "name": "MODEL_TOKEN", "set_at": SET, "try": tried(),
                "used": True, "read": True, **more}

    def test_a_link_gives_the_end(self):
        accesses, _ = tokens.accesses_of({"v": 1, "accesses": [Accesses().one()]}, NOW.date(), 14)
        link = {"repo": "Me/app", "environment": "review", "secret": "MODEL_TOKEN", "access": "model-ci"}
        doc = tokens.reading([self.secret(), self.secret(environment="")], accesses, [], [], {**ST, "links": [link]}, NOW)
        self.assertEqual([(r["environment"], r["state"], r["days"]) for r in doc["secrets"]], [("review", "soon", 10), ("", "ok", None)])
        self.assertEqual((doc["accesses"][0]["deposits"], doc["counts"]["soon"]), (1, 1))
        doc = tokens.reading([self.secret()], accesses, [], [], {**ST, "links": [{**link, "access": "gone"}]}, NOW)
        self.assertIn("absent de la liste", doc["errors"][0])


class Repo(unittest.TestCase):
    INFO = {"nameWithOwner": "me/app", "url": "u", "defaultBranchRef": {"name": "main"}}

    def read(self, answers):
        def gh(path, host="", raw=False):
            hit = next((v for k, v in answers.items() if k in path), None)
            return (1, "") if hit is None else (0, hit if isinstance(hit, str) else json.dumps(hit))
        with mock.patch.object(tokens, "gh", gh):
            return tokens.github_repo(self.INFO, ST, "")

    def test_from_the_secret_to_the_log_of_its_job(self):
        run = {"id": 1, "name": "Review", "html_url": "https://example.org/1"}
        job = {"id": 8, "name": "case one", "conclusion": "success", "started_at": "2030-01-06T10:00:00Z", "steps": [{}]}
        found, unread = self.read({
            "environments/review/secrets": {"secrets": [{"name": "MODEL_TOKEN", "created_at": SET, "updated_at": SET}]},
            "me/app/environments?": {"environments": [{"name": "review"}]}, "me/app/actions/secrets": {"secrets": []},
            "contents/.github/workflows/review.yml": FLOW,
            "contents/.github/workflows?": [{"type": "file", "name": "review.yml", "path": ".github/workflows/review.yml"}],
            "workflows/review.yml/runs": {"workflow_runs": [{**run, "id": 2}, run]},
            "runs/2/jobs": {"jobs": [{**job, "id": 9, "conclusion": "skipped"}]},
            "runs/1/jobs": {"jobs": [{**job, "id": 7, "name": "sort"}, job]},
            "jobs/8/logs": "API Error: 401 Invalid bearer token", "jobs/7/logs": "fine"})
        self.assertEqual((unread, len(found), found[0]["try"]["refused"], found[0]["try"]["conclusion"]), ([], 1, True, "success"))
        self.assertEqual(tokens.reading(found, [], [], [], ST, NOW)["secrets"][0]["state"], "refused")

    def test_a_list_that_is_refused_is_said(self):
        found, unread = self.read({})
        self.assertEqual((found, len(unread)), ([], 2))


if __name__ == "__main__":
    unittest.main()
