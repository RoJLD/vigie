"""python -m unittest test_release_train   (no network: the rules only)"""

import datetime as dt
import unittest

import release_train as rt

RT = {**rt.DEFAULTS}


def ago(days):
    return (rt.NOW - dt.timedelta(days=days)).isoformat()


def tags(*names, days=3):
    return [{"name": n, "date": ago(days + i), "annotated": True} for i, n in enumerate(names)]


def a_wagon(tag_list=None, ahead=0, oldest_days=None, cfg=None, settings=None, held=None, declared="",
            repo="me/engine"):
    row = {"source": "", "repo": repo, "url": "", "private": True, "default": "main"}
    return rt.wagon(row, tags("v1.2.0") if tag_list is None else tag_list, ahead,
                    ago(oldest_days) if oldest_days is not None else "", "signed", cfg or {}, {**RT, **(settings or {})},
                    held or {}, declared)


class Versions(unittest.TestCase):
    def test_tags_order_by_their_numbers(self):
        self.assertGreater(rt.version_key("v0.13.0"), rt.version_key("v0.12.1"))
        self.assertGreater(rt.version_key("0.10.0"), rt.version_key("v0.9.9"))

    def test_the_newest_version_tag_skips_other_tags(self):
        got = rt.last_version_tag(tags("nightly", "v1.2.0", "v1.1.0"), RT["tag_pattern"])
        self.assertEqual(got["name"], "v1.2.0")
        self.assertIsNone(rt.last_version_tag(tags("nightly"), RT["tag_pattern"]))

    def test_tags_newer_than_a_pin(self):
        self.assertEqual(rt.behind("v0.11.0", ["v0.12.1", "v0.12.0", "v0.11.0", "nightly"], RT["tag_pattern"]), 2)
        self.assertEqual(rt.behind("v0.12.1", ["v0.12.1", "v0.12.0"], RT["tag_pattern"]), 0)


class Signature(unittest.TestCase):
    def test_what_a_forge_says(self):
        self.assertEqual(rt.signature_of({"verified": True}, True), "verified")
        self.assertEqual(rt.signature_of({"verified": False, "reason": "unknown_key"}, True), "signed")
        self.assertEqual(rt.signature_of({"verified": False, "reason": "unsigned"}, True), "unsigned")
        self.assertEqual(rt.signature_of(None, True), "unknown")
        self.assertEqual(rt.signature_of({"verified": True}, False), "light")


class Train(unittest.TestCase):
    def test_a_repository_without_a_version_tag_is_not_in_the_train(self):
        self.assertIsNone(a_wagon(tag_list=tags("nightly")))

    def test_nothing_since_the_tag(self):
        self.assertEqual(a_wagon()["state"], "current")

    def test_commits_wait_for_the_next_release(self):
        w = a_wagon(ahead=4, oldest_days=2)
        self.assertEqual((w["state"], w["since"]), ("loaded", 2.0))

    def test_a_missing_tag_someone_owes_comes_first(self):
        cfg = {"holds": [{"match": "me/engine", "who": "Dana", "until_tag": "v1.3.0", "reason": "sign v1.3.0"}]}
        w = a_wagon(ahead=4, oldest_days=2, cfg=cfg, held={"me/engine": 5}, declared="1.3.0")
        self.assertEqual(w["state"], "gesture")
        self.assertIn("5 PR retenue(s)", w["why"])
        self.assertIn("annonce déjà 1.3.0", w["why"])

    def test_the_hold_lifts_once_its_tag_exists(self):
        cfg = {"holds": [{"match": "me/engine", "who": "Dana", "until_tag": "v1.2.0", "reason": "sign"}]}
        self.assertEqual(a_wagon(cfg=cfg)["state"], "current")

    def test_a_hold_on_one_pull_request_with_no_tag_is_not_a_release_matter(self):
        cfg = {"holds": [{"match": "me/engine#12", "who": "Dana", "reason": "an answer"}]}
        self.assertIsNone(a_wagon(tag_list=[], cfg=cfg))

    def test_a_version_announced_and_not_tagged_is_a_gesture(self):
        self.assertEqual(a_wagon(declared="1.3.0")["state"], "gesture")
        self.assertEqual(a_wagon(declared="1.2.0")["state"], "current")
        self.assertEqual(a_wagon(tag_list=[], declared="0.1.0")["state"], "gesture")

    def test_a_promised_rhythm_missed(self):
        late = {"cadence": [{"match": "me/*", "days": 7}]}
        self.assertEqual(a_wagon(tags("v1.2.0", days=10), ahead=3, oldest_days=9, settings=late)["state"], "overdue")
        self.assertEqual(a_wagon(tags("v1.2.0", days=3), ahead=3, oldest_days=2, settings=late)["state"], "loaded")
        # late with nothing to release is not late
        self.assertEqual(a_wagon(tags("v1.2.0", days=10), settings=late)["state"], "current")

    def test_an_old_tag_with_no_rhythm_declared_stopped_tagging(self):
        self.assertEqual(a_wagon(tags("v1.2.0", days=60), ahead=900, oldest_days=59)["state"], "lapsed")


class NextVersion(unittest.TestCase):
    def pull(self, number, merged, updated=None, title="t"):
        return {"number": number, "title": title, "merged_at": merged, "updated_at": updated or merged}

    def test_what_was_merged_after_the_tag_s_commit_newest_first(self):
        pulls = [self.pull(9, None, "2026-01-09"), self.pull(4, "2026-01-04", "2026-01-08"), self.pull(6, "2026-01-06", title="a\n b"),
                 self.pull(3, "2026-01-03"), self.pull(1, "2026-01-01")]
        self.assertEqual(rt.waiting_pulls(pulls, "2026-01-03", 100), {"waiting": [
            {"number": 6, "title": "a b"}, {"number": 4, "title": "t"}], "waiting_cut": False})

    def test_the_last_version_s_own_pull_request_is_not_in_the_next(self):
        pulls = [{**self.pull(7, "2026-01-03T00:00:01Z"), "merge_commit_sha": "abc"}]
        self.assertEqual(rt.waiting_pulls(pulls, "2026-01-03T00:00:00Z", 100, "abc")["waiting"], [])
        self.assertEqual(len(rt.waiting_pulls(pulls, "2026-01-03T00:00:00Z", 100, "def")["waiting"]), 1)

    def test_a_full_page_that_stops_before_the_tag_says_there_are_more(self):
        pulls = [self.pull(2, "2026-01-05"), self.pull(1, "2026-01-04")]
        self.assertTrue(rt.waiting_pulls(pulls, "2026-01-01", 2)["waiting_cut"])
        self.assertFalse(rt.waiting_pulls(pulls, "2026-01-04", 2)["waiting_cut"])

    def test_not_read_is_not_empty(self):
        self.assertIsNone(rt.waiting_pulls(None, "2026-01-01", 100)["waiting"])
        self.assertIsNone(a_wagon(ahead=2, oldest_days=1)["waiting"])


class Scope(unittest.TestCase):
    def test_forks_old_and_ignored_repositories_are_left_out(self):
        s = {**RT, "ignore": ["me/scratch-*"]}
        self.assertTrue(rt.wanted("me/app", False, ago(1), s))
        self.assertFalse(rt.wanted("me/app", True, ago(1), s))
        self.assertFalse(rt.wanted("me/app", False, ago(90), s))
        self.assertFalse(rt.wanted("me/scratch-1", False, ago(1), s))


if __name__ == "__main__":
    unittest.main()
