"""python -m unittest test_publications   (no network: the rules only)"""

import unittest

import publications as pub


def tag(name, commit="c-", annotated=True):
    return {"name": name, "date": "2026-01-10T10:00:00Z", "commit": commit + name, "annotated": annotated,
            "oid": "o-" + name}


class Versions(unittest.TestCase):
    def test_the_last_version_tags_each_with_the_one_before(self):
        got = pub.version_tags([tag("v1.2.0"), tag("nightly"), tag("v1.1.0"), tag("v1.0.0")], r"^v?\d+\.\d+", 2)
        self.assertEqual([t["name"] for t in got], ["v1.2.0", "v1.1.0"])
        self.assertEqual(got[0]["previous"], {"tag": "v1.1.0", "commit": "c-v1.1.0"})
        # The one before the oldest tag kept is still named: it was read, only not kept.
        self.assertEqual(got[1]["previous"], {"tag": "v1.0.0", "commit": "c-v1.0.0"})

    def test_the_first_version_has_none_before(self):
        self.assertIsNone(pub.version_tags([tag("v0.1.0")], r"^v?\d+\.\d+", 5)[0]["previous"])
        self.assertEqual(pub.version_tags([tag("nightly")], r"^v?\d+\.\d+", 5), [])


class Visibility(unittest.TestCase):
    def test_one_spelling_for_every_code_host(self):
        self.assertEqual(pub.visibility_of("PUBLIC"), "public")
        self.assertEqual(pub.visibility_of("internal"), "internal")
        self.assertEqual(pub.visibility_of(None, private=True), "private")
        self.assertEqual(pub.visibility_of("", private=False), "public")

    def test_what_was_not_said_is_not_guessed(self):
        self.assertIsNone(pub.visibility_of(None))
        self.assertIsNone(pub.visibility_of("limited"))


class Releases(unittest.TestCase):
    LIST = [{"tag_name": "v1.2.0", "draft": False, "prerelease": True, "published_at": "2026-01-11T09:00:00Z",
             "html_url": "https://example.org/r/1", "body": "words nobody asked for",
             "assets": [{"name": "app.zip", "size": 10, "digest": "sha256:ab"},
                        {"name": "notes.txt", "size": 2, "digest": None}]}]

    def test_a_release_is_kept_without_its_text(self):
        got, why = pub.release_of("v1.2.0", self.LIST)
        self.assertEqual(why, "")
        self.assertEqual(got, {"draft": False, "prerelease": True, "published_at": "2026-01-11T09:00:00Z",
                               "url": "https://example.org/r/1",
                               "assets": [{"name": "app.zip", "size": 10, "digest": "sha256:ab"},
                                          {"name": "notes.txt", "size": 2}]})

    def test_no_release_is_an_answer_and_no_list_is_not(self):
        self.assertEqual(pub.release_of("v1.1.0", self.LIST), (None, ""))
        got, why = pub.release_of("v1.1.0", None)
        self.assertIsNone(got)
        self.assertTrue(why)

    def test_a_field_is_set_or_said_unread_never_both(self):
        self.assertEqual(pub.with_unread({}, "release", None, ""), {"release": None})
        self.assertEqual(pub.with_unread({}, "release", None, "no answer"), {"release_unread": "no answer"})
        self.assertEqual(pub.with_unread({}, "packages", [], ""), {"packages": []})


class Checks(unittest.TestCase):
    def test_check_runs_and_statuses_in_one_list_the_last_of_each_name(self):
        runs = {"check_runs": [
            {"name": "tests", "conclusion": "failure", "completed_at": "2026-01-10T10:00:00Z"},
            {"name": "tests", "conclusion": "success", "completed_at": "2026-01-10T11:00:00Z"},
            {"name": "build", "conclusion": None, "completed_at": None}]}
        statuses = {"statuses": [{"context": "ci/local", "state": "success", "updated_at": "2026-01-10T12:00:00Z"},
                                 {"context": "review", "state": "pending", "updated_at": "2026-01-10T12:30:00Z"}]}
        got, why = pub.checks_of(runs, statuses)
        self.assertEqual(why, "")
        self.assertEqual([(c["name"], c["kind"], c["conclusion"], c["completed_at"]) for c in got], [
            ("build", "check", None, None),
            ("ci/local", "status", "success", "2026-01-10T12:00:00Z"),
            ("review", "status", None, None),
            ("tests", "check", "success", "2026-01-10T11:00:00Z")])

    def test_no_check_is_an_answer_and_half_an_answer_is_not(self):
        self.assertEqual(pub.checks_of({"check_runs": []}, {"statuses": []}), ([], ""))
        for runs, statuses in ((None, {"statuses": []}), ({"check_runs": []}, None)):
            got, why = pub.checks_of(runs, statuses)
            self.assertIsNone(got)
            self.assertTrue(why)


class Pulls(unittest.TestCase):
    PULLS = [{"number": 7, "merged_at": "2026-01-10T09:00:00Z", "merge_commit_sha": "abc", "base": {"ref": "main"}},
             {"number": 8, "merged_at": None, "merge_commit_sha": "abc"},
             {"number": 9, "merged_at": "2026-01-09T09:00:00Z", "merge_commit_sha": "other"}]

    def test_the_pull_request_whose_merge_is_the_tagged_commit(self):
        self.assertEqual(pub.pull_of(self.PULLS, "abc"),
                         ({"number": 7, "merged_at": "2026-01-10T09:00:00Z", "base": "main"}, ""))

    def test_one_that_only_holds_the_commit_does_not_count(self):
        self.assertEqual(pub.pull_of(self.PULLS[1:], "abc"), (None, ""))
        got, why = pub.pull_of(None, "abc")
        self.assertIsNone(got)
        self.assertTrue(why)


class Deployments(unittest.TestCase):
    ROWS = [{"id": 1, "environment": "production", "ref": "v1.2.0", "sha": "abc", "created_at": "2026-01-12T08:00:00Z"},
            {"id": 2, "environment": "preview", "ref": "main", "sha": "def", "created_at": "2026-01-12T09:00:00Z"}]

    def test_a_state_not_given_is_said_so(self):
        got, why = pub.deployments_of(self.ROWS, lambda d: "success" if d["id"] == 1 else None)
        self.assertEqual(why, "")
        self.assertEqual(got[0], {"environment": "production", "ref": "v1.2.0", "commit": "abc",
                                  "at": "2026-01-12T08:00:00Z", "state": "success"})
        self.assertNotIn("state", got[1])
        self.assertTrue(got[1]["state_unread"])

    def test_none_is_an_answer_and_no_answer_is_not(self):
        self.assertEqual(pub.deployments_of([], lambda d: None), ([], ""))
        got, why = pub.deployments_of(None, lambda d: None)
        self.assertIsNone(got)
        self.assertTrue(why)


class Packages(unittest.TestCase):
    def test_packages_go_to_their_repository(self):
        got = pub.packages_by_repo([
            {"name": "app", "package_type": "container", "visibility": "public", "updated_at": "2026-01-12T08:00:00Z",
             "repository": {"full_name": "Me/App"},
             "versions": [{"name": "1.2.0", "created_at": "2026-01-12T08:00:00Z"}]},
            {"name": "loose", "package_type": "npm", "visibility": "private", "updated_at": None, "versions": None}])
        self.assertEqual(got["me/app"], [{"name": "app", "type": "container", "visibility": "public",
                                         "updated_at": "2026-01-12T08:00:00Z",
                                         "versions": [{"version": "1.2.0", "published_at": "2026-01-12T08:00:00Z"}]}])
        self.assertNotIn("versions", got[""][0])
        self.assertTrue(got[""][0]["versions_unread"])


class GitHubShapes(unittest.TestCase):
    def test_a_tag_gives_the_commit_it_points_at(self):
        node = {"refs": {"nodes": [
            {"name": "v1.1.0", "target": {"__typename": "Tag", "oid": "tag-object",
                                          "tagger": {"date": "2026-01-10T10:00:00Z"},
                                          "target": {"oid": "the-commit", "committedDate": "2026-01-09T10:00:00Z"}}},
            {"name": "v1.0.0", "target": {"__typename": "Commit", "oid": "light-commit",
                                          "committedDate": "2026-01-01T10:00:00Z"}},
            {"name": "odd", "target": {"__typename": "Tag", "oid": "t", "tagger": None, "target": {}}}]}}
        got = pub.tags_of(node)
        self.assertEqual([(t["name"], t["commit"], t["annotated"], t["oid"]) for t in got],
                         [("v1.1.0", "the-commit", True, "tag-object"), ("v1.0.0", "light-commit", False, "light-commit")])

    def test_the_settings_of_an_absent_key_are_the_defaults(self):
        self.assertEqual(pub.settings({}), pub.DEFAULTS)
        self.assertEqual(pub.settings({"publications": {"tags": 2}})["tags"], 2)


if __name__ == "__main__":
    unittest.main()
