"""python -m unittest test_publications   (no network: the rules only)"""

import unittest
from unittest import mock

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

    def test_a_state_not_read_is_said_so_and_no_state_yet_is_an_answer(self):
        got, why = pub.deployments_of(self.ROWS + [{"id": 3}],
                                      lambda d: {1: ("success", ""), 2: (None, "no answer"), 3: (None, "")}[d["id"]])
        self.assertEqual(why, "")
        self.assertEqual(got[0], {"environment": "production", "ref": "v1.2.0", "commit": "abc",
                                  "at": "2026-01-12T08:00:00Z", "state": "success"})
        self.assertNotIn("state", got[1])
        self.assertEqual(got[1]["state_unread"], "no answer")
        self.assertIsNone(got[2]["state"])
        self.assertNotIn("state_unread", got[2])

    def test_none_is_an_answer_and_no_answer_is_not(self):
        self.assertEqual(pub.deployments_of([], lambda d: (None, "")), ([], ""))
        got, why = pub.deployments_of(None, lambda d: (None, ""), "HTTP 403")
        self.assertIsNone(got)
        self.assertIn("HTTP 403", why)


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
        nodes = [
            {"name": "v1.1.0", "target": {"__typename": "Tag", "oid": "tag-object",
                                          "tagger": {"date": "2026-01-10T10:00:00Z"},
                                          "target": {"__typename": "Commit", "oid": "the-commit",
                                                     "committedDate": "2026-01-09T10:00:00Z"}}},
            {"name": "v1.0.0", "target": {"__typename": "Commit", "oid": "light-commit",
                                          "committedDate": "2026-01-01T10:00:00Z"}},
            # a tag on a tag, and a tag on a file: neither names a version of the code
            {"name": "v0.9.0", "target": {"__typename": "Tag", "oid": "t", "tagger": {"date": "2026-01-01T10:00:00Z"},
                                          "target": {"__typename": "Tag", "oid": "inner-tag"}}},
            {"name": "v0.8.0", "target": {"__typename": "Blob", "oid": "a-file"}}]
        got = pub.tags_of(nodes)
        self.assertEqual([(t["name"], t["commit"], t["annotated"], t["oid"], t["date"]) for t in got],
                         [("v1.1.0", "the-commit", True, "tag-object", "2026-01-10T10:00:00Z"),
                          ("v1.0.0", "light-commit", False, "light-commit", "2026-01-01T10:00:00Z")])

    def test_the_settings_of_an_absent_key_are_the_defaults(self):
        self.assertEqual(pub.settings({}), pub.DEFAULTS)
        self.assertEqual(pub.settings({"publications": {"tags": 2}})["tags"], 2)


def commit_tag(name, commit):
    return {"name": name, "target": {"__typename": "Commit", "oid": commit, "committedDate": "2026-01-10T10:00:00Z"}}


def a_repo(tags, more=False, archived=False):
    return {"nameWithOwner": "me/app", "url": "https://example.org/me/app", "visibility": "PRIVATE",
            "isArchived": archived, "isFork": False, "parent": None, "pushedAt": pub.NOW.isoformat(),
            "defaultBranchRef": {"name": "main"},
            "refs": {"pageInfo": {"hasNextPage": more, "endCursor": "c1"}, "nodes": tags}}


class Wiring(unittest.TestCase):
    """github_repo with `gh` replaced: what a call that fails leaves in the reading."""

    def read(self, repo, answers, settings=None):
        asked = []

        def gh(args, host=""):
            asked.append(" ".join(args))
            for part, answer in answers.items():
                if part in asked[-1]:
                    return answer
            return None, "HTTP 500"
        with mock.patch.object(pub, "gh", gh):
            row = pub.github_repo(repo, {**pub.DEFAULTS, **(settings or {})}, "", {}, "")
        return row, asked

    ALL = {"/releases": ([], ""), "/pulls": ([], ""), "/check-runs": ({"total_count": 0, "check_runs": []}, ""),
           "/status": ({"total_count": 0, "statuses": []}, ""), "/deployments?": ([], "")}

    def test_every_call_answered_leaves_nothing_unread(self):
        row, _ = self.read(a_repo([commit_tag("v1.1.0", "b"), commit_tag("v1.0.0", "a")]), self.ALL)
        self.assertEqual([k for k in row if k.endswith("_unread")], [])
        v = row["versions"][0]
        self.assertEqual([k for k in v if k.endswith("_unread")], [])
        self.assertEqual((v["release"], v["pull"], v["checks"], v["signature"]), (None, None, [], "light"))
        self.assertEqual(v["previous"], {"tag": "v1.0.0", "commit": "a"})
        self.assertIsNone(row["versions"][1]["previous"])
        self.assertEqual(row["deployments"], [])

    def test_every_call_failed_leaves_no_made_up_answer(self):
        tag = {"name": "v1.0.0", "target": {"__typename": "Tag", "oid": "t", "tagger": {"date": "2026-01-10T10:00:00Z"},
                                            "target": {"__typename": "Commit", "oid": "a", "committedDate": "x"}}}
        row, _ = self.read(a_repo([tag]), {})
        v = row["versions"][0]
        for field in ("signature", "release", "pull", "checks"):
            self.assertNotIn(field, v)
            self.assertIn("HTTP 500", v[field + "_unread"])
        self.assertNotIn("deployments", row)
        self.assertIn("HTTP 500", row["deployments_unread"])

    def test_no_version_tag_asks_nothing_of_the_versions(self):
        row, asked = self.read(a_repo([commit_tag("nightly", "a")]), self.ALL)
        self.assertEqual(row["versions"], [])
        self.assertEqual([a for a in asked if "deployments" not in a], [])

    def test_older_tags_not_read_are_never_the_first_version(self):
        # one page of tags, more behind it, and the next page does not come
        row, asked = self.read(a_repo([commit_tag("v1.1.0", "b")], more=True), self.ALL)
        self.assertTrue(any("graphql" in a for a in asked))
        self.assertNotIn("previous", row["versions"][0])
        self.assertTrue(row["versions"][0]["previous_unread"])
        self.assertTrue(row["older_versions_unread"])

    def test_older_tags_are_asked_until_the_versions_wanted_are_there(self):
        older = {"data": {"repository": {"refs": {"pageInfo": {"hasNextPage": True, "endCursor": "c2"},
                                                  "nodes": [commit_tag("v1.0.0", "a"), commit_tag("v0.9.0", "z")]}}}}
        row, asked = self.read(a_repo([commit_tag("v1.1.0", "b")], more=True), {**self.ALL, "graphql": (older, "")},
                               {"tags": 2})
        self.assertEqual(sum("graphql" in a for a in asked), 1)          # enough: the page after is not asked
        self.assertEqual([v["tag"] for v in row["versions"]], ["v1.1.0", "v1.0.0"])
        self.assertEqual(row["versions"][1]["previous"], {"tag": "v0.9.0", "commit": "z"})
        self.assertNotIn("older_versions_unread", row)

    def test_checks_only_of_the_last_tags_and_no_deployments_of_an_archived_repository(self):
        row, asked = self.read(a_repo([commit_tag("v1.1.0", "b"), commit_tag("v1.0.0", "a")], archived=True),
                               self.ALL, {"checks": 1})
        self.assertIn("checks", row["versions"][0])
        self.assertTrue(row["versions"][1]["checks_unread"])
        self.assertTrue(row["deployments_unread"])
        self.assertFalse(any("deployments" in a for a in asked))

    def test_a_deployment_without_a_status_yet_has_no_state_and_a_failed_call_is_unread(self):
        one = [{"id": 1, "environment": "production", "ref": "main", "sha": "a", "created_at": "x"}]
        row, _ = self.read(a_repo([]), {"/statuses": ([], ""), "/deployments?": (one, "")})
        self.assertIsNone(row["deployments"][0]["state"])
        row, _ = self.read(a_repo([]), {"/deployments?": (one, "")})
        self.assertNotIn("state", row["deployments"][0])
        self.assertIn("HTTP 500", row["deployments"][0]["state_unread"])


class Sources(unittest.TestCase):
    """The optional sources of the example configuration, as someone who copied it has them."""

    def reading(self, set_up):
        import json
        import sys
        import tempfile
        from pathlib import Path
        example = json.loads((Path(pub.__file__).parent / "config.example.json").read_text(encoding="utf-8"))
        optional = [s for s in example["sources"] if s["type"] in ("forgejo", "gitlab")]
        self.assertEqual(len(optional), 2)
        env = {s["token_env"]: "yes" if set_up else "" for s in optional}
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.json"
            cfg.write_text(json.dumps({"sources": optional}), encoding="utf-8")
            with mock.patch.object(sys, "argv", ["publications.py", "--config", str(cfg), "--out", d]), \
                    mock.patch.dict("os.environ", env), mock.patch("builtins.print"):
                code = pub.main()
            return code, json.loads((Path(d) / "publications.json").read_text(encoding="utf-8"))["sources"]

    def test_an_optional_source_nobody_set_up_is_off_without_an_error(self):
        code, sources = self.reading(set_up=False)
        self.assertEqual(code, 0)
        self.assertEqual([(s["count"], s["error"], bool(s.get("off"))) for s in sources], [(0, "", True)] * 2)

    def test_one_set_up_that_has_no_reader_yet_says_so(self):
        code, sources = self.reading(set_up=True)
        self.assertEqual(code, 0)
        for s in sources:
            self.assertNotIn("off", s)
            self.assertTrue(s["error"])


class Lists(unittest.TestCase):
    def test_a_release_beyond_the_part_read_is_unread_not_absent(self):
        self.assertEqual(pub.release_of("v1.0.0", [], whole=True), (None, ""))
        got, why = pub.release_of("v1.0.0", [], whole=False)
        self.assertIsNone(got)
        self.assertTrue(why)

    def test_releases_are_asked_until_the_tags_wanted_are_found_or_the_list_ends(self):
        pages = {1: [{"tag_name": f"n{i}"} for i in range(100)], 2: [{"tag_name": "v1.0.0"}]}
        asked = []

        def gh(args, host=""):
            asked.append(args[0])
            return pages[int(args[0].rsplit("=", 1)[1])], ""
        with mock.patch.object(pub, "gh", gh):
            found, whole, err = pub.releases_for("me/app", {"v1.0.0"}, "")
        self.assertEqual((len(found), whole, err, len(asked)), (101, True, "", 2))

    def test_a_cut_list_of_checks_is_unread(self):
        got, why = pub.checks_of({"total_count": 120, "check_runs": [{"name": "a"}]}, {"statuses": []})
        self.assertIsNone(got)
        self.assertTrue(why)

    def test_a_status_and_a_check_of_one_name_and_two_apps_checks_stay_apart(self):
        runs = {"check_runs": [
            {"name": "build", "app": {"slug": "one"}, "conclusion": "success", "completed_at": "2026-01-10T11:00:00Z"},
            {"name": "build", "app": {"slug": "two"}, "conclusion": "failure", "completed_at": "2026-01-10T10:00:00Z"}]}
        statuses = {"statuses": [{"context": "build", "state": "failure", "updated_at": "2026-01-10T12:00:00Z"}]}
        got, _ = pub.checks_of(runs, statuses)
        self.assertEqual([(c["name"], c["kind"], c.get("app"), c["conclusion"]) for c in got],
                         [("build", "check", "one", "success"), ("build", "check", "two", "failure"),
                          ("build", "status", None, "failure")])

    def test_a_product_s_own_tags_are_versions_and_follow_their_own_family(self):
        tags = [tag("kit-v1.2.0"), tag("v3.0.0"), tag("kit-v1.1.0"), tag("nightly-build")]
        got = pub.version_tags(tags, pub.DEFAULTS["tag_pattern"], 5)
        self.assertEqual([t["name"] for t in got], ["kit-v1.2.0", "v3.0.0", "kit-v1.1.0"])
        self.assertEqual(got[0]["previous"]["tag"], "kit-v1.1.0")
        self.assertIsNone(got[1]["previous"])

    def test_an_owner_the_code_host_does_not_know_is_said_and_what_was_read_stays(self):
        with mock.patch.object(pub, "gh", lambda args, host="": ({"data": {"repositoryOwner": None}}, "")):
            rows, err = pub.github({"owners": ["nobody"]}, pub.DEFAULTS)
        self.assertEqual(rows, [])
        self.assertIn("nobody", err)


if __name__ == "__main__":
    unittest.main()
