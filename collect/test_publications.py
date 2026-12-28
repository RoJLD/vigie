"""python -m unittest test_publications   (no network: the rules only)"""

import json
import unittest
from pathlib import Path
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

    def test_one_set_up_is_read_by_its_reader_and_one_without_a_reader_says_so(self):
        a_project = {"codehost": "gitlab", "source": "", "repo": "team/project", "versions": []}
        with mock.patch.dict(pub.READERS, {"gitlab": lambda src, settings: ([dict(a_project)], "")}, clear=True):
            code, sources = self.reading(set_up=True)
        self.assertEqual(code, 0)
        by = {s["type"]: s for s in sources}
        self.assertEqual((by["gitlab"]["count"], by["gitlab"]["error"]), (1, ""))
        self.assertEqual((by["forgejo"]["count"], by["forgejo"]["error"]), (0, pub.NOT_YET))
        self.assertFalse(any("off" in s for s in sources))


def answers(table):
    """A code host made of invented answers: get(path) -> the answer of the longest key the path holds, else 404.
    A list is its first page: any page after it is empty, unless the key itself names a page."""
    asked = []

    def get(path):
        asked.append(path)
        for part in sorted(table, key=len, reverse=True):
            if path == part[:-1] if part.endswith("$") else part in path:      # « …$ »: the whole path, nothing after
                got = table[part]
                if isinstance(got, list) and "page=" not in part and "&page=" in path and not path.endswith("&page=1"):
                    return [], ""
                return (None, got) if isinstance(got, str) else (got, "")
        return None, "HTTP 404"
    return get, asked


class GitLab(unittest.TestCase):
    PROJECT = {"id": 7, "path_with_namespace": "team/project", "web_url": "https://git.example.org/team/project",
               "visibility": "internal", "archived": False, "default_branch": "main",
               "forked_from_project": {"path_with_namespace": "upstream/project"},
               "last_activity_at": pub.NOW.isoformat()}
    TAGS = [{"name": "v1.1.0", "message": "Version 1.1.0", "target": "tag-object", "created_at": "2026-01-10T10:00:00Z",
             "commit": {"id": "bbb", "committed_date": "2026-01-10T09:00:00Z"}},
            {"name": "v1.0.0", "message": "", "target": "aaa", "created_at": None,
             "commit": {"id": "aaa", "committed_date": "2026-01-01T09:00:00Z"}}]
    HOST = {
        "/projects?": [PROJECT],
        "/repository/tags?": TAGS,
        "/tags/v1.1.0/signature": {"signature_type": "X509", "verification_status": "verified"},
        "/releases": [{"tag_name": "v1.1.0", "released_at": "2026-01-10T10:05:00Z", "upcoming_release": False,
                       "_links": {"self": "https://git.example.org/team/project/-/releases/v1.1.0"},
                       "description": "words nobody asked for",
                       "assets": {"links": [{"name": "project-1.1.0.zip", "url": "https://git.example.org/f"}]}}],
        "/commits/bbb/merge_requests": [{"iid": 4, "state": "merged", "merge_commit_sha": "bbb",
                                         "merged_at": "2026-01-10T08:59:00Z", "target_branch": "main"}],
        "/commits/aaa/merge_requests": [],
        "/commits/bbb/statuses": [{"name": "test", "status": "success", "finished_at": "2026-01-10T09:30:00Z"},
                                  {"name": "deploy", "status": "running", "finished_at": None},
                                  {"name": "lint", "status": "failed", "finished_at": "2026-01-10T09:10:00Z"}],
        "/commits/aaa/statuses": [],
        "/packages": [{"name": "project", "package_type": "npm", "version": "1.0.0", "created_at": "2026-01-01T10:00:00Z"},
                      {"name": "project", "package_type": "npm", "version": "1.1.0", "created_at": "2026-01-10T10:00:00Z"}],
        "/deployments": [{"environment": {"name": "production"}, "ref": "v1.1.0", "sha": "bbb", "status": "success",
                          "created_at": "2026-01-10T10:06:00Z"}],
    }

    def read(self, table=None, settings=None):
        get, asked = answers({**self.HOST, **(table or {})})
        rows, err = pub.gitlab({"name": "Other", "type": "gitlab"}, {**pub.DEFAULTS, **(settings or {})}, get)
        return rows, err, asked

    def test_a_project_in_the_one_shape_of_every_code_host(self):
        rows, err, _ = self.read()
        self.assertEqual(err, "")
        row = rows[0]
        self.assertEqual({k: row[k] for k in ("codehost", "repo", "url", "visibility", "archived", "fork", "parent", "default")},
                         {"codehost": "gitlab", "repo": "team/project", "url": "https://git.example.org/team/project",
                          "visibility": "internal", "archived": False, "fork": True, "parent": "upstream/project",
                          "default": "main"})
        self.assertEqual([k for k in row if k.endswith("_unread")], [])
        new, old = row["versions"]
        self.assertEqual(new, {
            "tag": "v1.1.0", "commit": "bbb", "date": "2026-01-10T10:00:00Z", "annotated": True,
            "previous": {"tag": "v1.0.0", "commit": "aaa"}, "signature": "verified",
            "release": {"draft": False, "upcoming": False, "published_at": "2026-01-10T10:05:00Z",
                        "url": "https://git.example.org/team/project/-/releases/v1.1.0",
                        "assets": [{"name": "project-1.1.0.zip"}]},
            "pull": {"number": 4, "merged_at": "2026-01-10T08:59:00Z", "base": "main"},
            "checks": [{"name": "deploy", "kind": "status", "conclusion": None, "completed_at": None},
                       {"name": "lint", "kind": "status", "conclusion": "failure", "completed_at": "2026-01-10T09:10:00Z"},
                       {"name": "test", "kind": "status", "conclusion": "success", "completed_at": "2026-01-10T09:30:00Z"}]})
        self.assertEqual((old["signature"], old["release"], old["pull"], old["checks"], old["previous"], old["date"]),
                         ("light", None, None, [], None, "2026-01-01T09:00:00Z"))
        self.assertEqual(row["packages"], [{"name": "project", "type": "npm", "visibility": "internal",
                                            "updated_at": "2026-01-10T10:00:00Z",
                                            "versions": [{"version": "1.1.0", "published_at": "2026-01-10T10:00:00Z"},
                                                         {"version": "1.0.0", "published_at": "2026-01-01T10:00:00Z"}]}])
        self.assertEqual(row["deployments"], [{"environment": "production", "ref": "v1.1.0", "commit": "bbb",
                                               "at": "2026-01-10T10:06:00Z", "state": "success"}])

    def test_an_annotated_tag_is_one_that_points_at_a_tag_object_whatever_its_message(self):
        got = pub.gitlab_tags([{"name": "v1.0.0", "message": "", "target": "tag-object", "created_at": "2026-01-01T09:00:00Z",
                                "commit": {"id": "aaa"}},
                               {"name": "v0.9.0", "message": "words", "target": "zzz", "created_at": None,
                                "commit": {"id": "zzz", "committed_date": "2025-12-01T09:00:00Z"}}])
        self.assertEqual([(t["name"], t["annotated"]) for t in got], [("v1.0.0", True), ("v0.9.0", False)])

    def test_tags_left_out_are_said(self):
        rows, _, _ = self.read({"/repository/tags?": self.TAGS[:1] + [{"name": "v1.0.0", "commit": {}}]})
        self.assertTrue(rows[0]["tags_unread"])
        self.assertTrue(rows[0]["versions"][0]["previous_unread"])

    def test_a_merge_date_not_given_is_not_null(self):
        got, _ = pub.gitlab_pull([{"iid": 4, "state": "merged", "merge_commit_sha": "bbb", "target_branch": "main"}], "bbb")
        self.assertNotIn("merged_at", got)
        self.assertTrue(got["merged_at_unread"])

    def test_an_answer_that_is_no_list_is_no_answer(self):
        get, _ = answers({"/x": {"message": "401 Unauthorized"}})
        rows, whole, err = pub.paged(get, "/x", 3)
        self.assertEqual((rows, whole), (None, False))
        self.assertTrue(err)

    def test_an_annotated_tag_without_a_signature_is_unsigned_and_a_failed_call_is_unread(self):
        rows, _, _ = self.read({"/tags/v1.1.0/signature": "HTTP 404"})
        self.assertEqual(rows[0]["versions"][0]["signature"], "unsigned")
        rows, _, _ = self.read({"/tags/v1.1.0/signature": "HTTP 500"})
        self.assertNotIn("signature", rows[0]["versions"][0])
        self.assertIn("HTTP 500", rows[0]["versions"][0]["signature_unread"])

    def test_every_call_of_a_project_failed_leaves_no_made_up_answer(self):
        failed = {k: "HTTP 500" for k in self.HOST if k != "/projects?" and k != "/repository/tags?"}
        rows, err, _ = self.read(failed)
        self.assertEqual(err, "")
        row, v = rows[0], rows[0]["versions"][0]
        for field in ("signature", "release", "pull", "checks"):
            self.assertNotIn(field, v)
            self.assertIn("HTTP 500", v[field + "_unread"])
        for field in ("packages", "deployments"):
            self.assertNotIn(field, row)
            self.assertIn("HTTP 500", row[field + "_unread"])

    def test_tags_that_do_not_come_are_not_no_version(self):
        rows, _, _ = self.read({"/repository/tags?": "HTTP 500"})
        self.assertNotIn("versions", rows[0])
        self.assertIn("HTTP 500", rows[0]["versions_unread"])

    def test_a_code_host_that_does_not_answer_is_an_error_of_the_source(self):
        rows, err, _ = self.read({"/projects?": "URLError: no route"})
        self.assertEqual(rows, [])
        self.assertIn("no route", err)

    def test_a_merge_without_a_merge_commit_and_a_request_that_only_holds_the_commit(self):
        fast = [{"iid": 5, "state": "merged", "merge_commit_sha": None, "squash_commit_sha": None, "sha": "bbb",
                 "merged_at": "x", "target_branch": "main"}]
        self.assertEqual(pub.gitlab_pull(fast, "bbb")[0]["number"], 5)
        squashed = [{"iid": 6, "state": "merged", "merge_commit_sha": None, "squash_commit_sha": "bbb", "sha": "head"}]
        self.assertEqual(pub.gitlab_pull(squashed, "bbb")[0]["number"], 6)
        holds = [{"iid": 8, "state": "merged", "merge_commit_sha": "other", "sha": "bbb"},
                 {"iid": 9, "state": "opened", "merge_commit_sha": None, "sha": "bbb"}]
        self.assertEqual(pub.gitlab_pull(holds, "bbb"), (None, ""))

    def test_a_state_this_collector_does_not_know_is_not_guessed(self):
        got, _ = pub.gitlab_checks([{"name": "odd", "status": "something-new"}])
        self.assertNotIn("conclusion", got[0])
        self.assertTrue(got[0]["conclusion_unread"])

    def test_long_lists_are_paged_or_said_unread(self):
        many = [{"name": f"n{i}", "status": "success"} for i in range(pub.PAGE)]
        self.assertIsNone(pub.gitlab_checks(many)[0])
        pages = {"&page=1": [{"name": f"p{i}", "package_type": "npm"} for i in range(pub.PAGE)]}
        get, _ = answers(pages)
        rows, whole, _ = pub.paged(get, "/x", 1)
        self.assertEqual((len(rows), whole), (pub.PAGE, False))
        self.assertIsNone(pub.gitlab_packages(rows, whole, "private")[0])
        get, asked = answers({"&page=1": [{"n": i} for i in range(pub.PAGE)], "&page=2": [{"n": "last"}]})
        rows, whole, _ = pub.paged(get, "/x?y=1", 5)
        self.assertEqual((len(rows), whole, asked), (pub.PAGE + 1, True, ["/x?y=1&per_page=100&page=1", "/x?y=1&per_page=100&page=2"]))


class OneSourceInTrouble(unittest.TestCase):
    def test_it_keeps_its_own_previous_repositories_and_holds_back_nobody(self):
        previous = {"at": "2026-01-09T10:00+00:00", "sources": [{"name": "Other"}],
                    "repos": [{"source": "Other", "repo": "team/project", "versions": [{"tag": "v1.0.0"}]},
                              {"source": "Hub", "repo": "me/app", "versions": []}]}
        fresh = [{"source": "Hub", "repo": "me/app", "versions": [{"tag": "v2.0.0"}]}]
        sources = [{"name": "Hub", "type": "github", "count": 1, "error": ""},
                   {"name": "Other", "type": "gitlab", "count": 0, "error": "non joint (HTTP 401)"}]
        repos, cut = pub.keep_previous(fresh, sources, previous)
        self.assertEqual([(r["source"], r["versions"]) for r in repos],
                         [("Hub", [{"tag": "v2.0.0"}]), ("Other", [{"tag": "v1.0.0"}])])
        self.assertEqual([s["name"] for s in cut], ["Other"])
        self.assertEqual((sources[1]["count"], sources[1]["kept_from"]), (1, "2026-01-09T10:00+00:00"))
        self.assertNotIn("kept_from", sources[0])

    def test_kept_twice_it_still_says_the_day_it_was_read(self):
        previous = {"at": "2026-01-10T10:00+00:00", "sources": [{"name": "Other", "kept_from": "2026-01-09T10:00+00:00"}],
                    "repos": [{"source": "Other", "repo": "team/project"}]}
        sources = [{"name": "Other", "type": "gitlab", "count": 0, "error": "non joint"}]
        pub.keep_previous([], sources, previous)
        self.assertEqual(sources[0]["kept_from"], "2026-01-09T10:00+00:00")

    def test_with_nothing_before_what_was_read_is_written_and_no_reader_yet_is_no_trouble(self):
        sources = [{"name": "Other", "type": "gitlab", "count": 1, "error": "liste des projets non lue en entier"},
                   {"name": "Odd", "type": "elsewhere", "count": 0, "error": pub.NOT_YET}]
        repos, cut = pub.keep_previous([{"source": "Other", "repo": "team/project"}], sources, None)
        self.assertEqual((len(repos), [s["name"] for s in cut]), (1, ["Other"]))

    def test_a_value_that_cannot_be_sent_is_an_error_and_nothing_set_is_off(self):
        example = json.loads((Path(pub.__file__).parent / "config.example.json").read_text(encoding="utf-8"))
        src = next(s for s in example["sources"] if s["type"] == "gitlab")
        for held, state in (("", "off"), ("   ", "off"), ("a\tb", "unreadable"), ("abc", "on")):
            with mock.patch.dict("os.environ", {src["token_env"]: held}):
                self.assertEqual(pub.token_state(src), state)


class Asking(unittest.TestCase):
    """What really leaves for a code host, with the network replaced."""

    def test_a_read_and_nothing_else_with_the_proof_in_a_header_no_redirect_carries(self):
        seen = []

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"[]"

        def urlopen(req, timeout=None):
            seen.append(req)
            return Answer()
        with mock.patch("urllib.request.urlopen", urlopen):
            got, why = pub.getter("https://git.example.org/api/v4", "abc", "X-Proof")("/projects?per_page=100&page=1")
        req = seen[0]
        self.assertEqual((got, why), ([], ""))
        self.assertEqual((req.get_method(), req.data), ("GET", None))
        self.assertNotIn("abc", req.full_url)
        self.assertEqual(req.unredirected_hdrs.get("X-proof"), "abc")
        self.assertNotIn("X-proof", req.headers)

    def test_a_broken_answer_is_a_reason_not_a_crash(self):
        import http.client

        def rest(url, token, header, raw=False):
            raise http.client.IncompleteRead(b"")
        with mock.patch.object(pub, "rest", rest):
            got, why = pub.getter("https://git.example.org/api", "abc", "X-Proof")("/x")
        self.assertIsNone(got)
        self.assertIn("IncompleteRead", why)


class WhatWasSentStaysOut(unittest.TestCase):
    """A reason goes into the reading: it must never quote what the collector sent to prove who it is."""
    SENT = "what-was-sent-0123456789"

    def why(self, error):
        def rest(url, token, header, raw=False):
            raise error
        with mock.patch.object(pub, "rest", rest):
            return pub.getter("https://git.example.org/api", self.SENT, "X-Test", "word ")("/x")

    def test_an_error_that_quotes_the_header_gives_its_kind_alone(self):
        self.assertEqual(self.why(ValueError(f"Invalid header value b'word {self.SENT}'")), (None, "ValueError"))

    def test_any_other_reason_has_it_taken_out(self):
        got, why = self.why(OSError(f"could not send {self.SENT} to the host"))
        self.assertIsNone(got)
        self.assertNotIn(self.SENT, why)
        self.assertIn("could not send", why)

    def test_a_value_no_header_can_carry_is_no_value(self):
        example = json.loads((Path(pub.__file__).parent / "config.example.json").read_text(encoding="utf-8"))
        src = next(s for s in example["sources"] if s["type"] == "gitlab")
        for held, kept in (("  abc \n", "abc"), ("a\nb", ""), ("", "")):
            with mock.patch.dict("os.environ", {src["token_env"]: held}):
                self.assertEqual(pub.token_of(src), kept)


class Forgejo(unittest.TestCase):
    SRC = {"name": "Other", "type": "forgejo", "url": "https://git.example.org", "repos": ["team/project"]}
    HOST = {
        "/repos/team/project$": {"full_name": "team/project", "html_url": "https://git.example.org/team/project",
                                "private": True, "internal": False, "archived": False, "fork": False, "parent": None,
                                "default_branch": "main"},
        # listed by name here, on purpose: the reader must not rely on the order
        "/repos/team/project/tags": [
            {"name": "v1.0.0", "id": "aaa", "commit": {"sha": "aaa", "created": "2026-01-01T09:00:00Z"}},
            {"name": "v1.1.0", "id": "tag-object", "commit": {"sha": "bbb", "created": "2026-01-10T09:00:00Z"}}],
        "/git/tags/tag-object": {"verification": {"verified": False, "reason": "gpg.error.not_signed_commit", "signature": ""}},
        "/repos/team/project/releases": [{"tag_name": "v1.1.0", "draft": False, "prerelease": True,
                                          "published_at": "2026-01-10T10:05:00Z",
                                          "html_url": "https://git.example.org/team/project/releases/tag/v1.1.0",
                                          "assets": [{"name": "project-1.1.0.zip", "size": 2048}]}],
        "/commits/bbb/pull": {"number": 3, "merged": True, "merged_at": "2026-01-10T08:59:00Z",
                              "merge_commit_sha": "bbb", "base": {"ref": "main"}},
        "/commits/bbb/status": {"total_count": 2, "statuses": [
            {"context": "ci / test", "status": "success", "updated_at": "2026-01-10T09:30:00Z"},
            {"context": "ci / lint", "status": "pending", "updated_at": "2026-01-10T09:10:00Z"}]},
        "/commits/aaa/status": {"total_count": 0, "statuses": []},
        "/packages/team": [{"name": "project", "type": "container", "version": "1.1.0",
                            "created_at": "2026-01-10T10:00:00Z", "repository": {"full_name": "team/project"}},
                           {"name": "loose", "type": "generic", "version": "1", "created_at": "2026-01-01T10:00:00Z",
                            "repository": None}],
    }

    def read(self, table=None, settings=None):
        get, asked = answers({**self.HOST, **(table or {})})
        rows, err = pub.forgejo(self.SRC, {**pub.DEFAULTS, **(settings or {})}, get)
        return rows, err, asked

    def test_a_repository_in_the_one_shape_of_every_code_host(self):
        rows, err, _ = self.read()
        self.assertEqual(err, "")
        row = rows[0]
        self.assertEqual({k: row[k] for k in ("codehost", "repo", "visibility", "archived", "fork", "parent", "default")},
                         {"codehost": "forgejo", "repo": "team/project", "visibility": "private", "archived": False,
                          "fork": False, "parent": None, "default": "main"})
        new, old = row["versions"]                               # newest first, whatever the order of the list
        self.assertEqual(new, {
            "tag": "v1.1.0", "commit": "bbb", "date": "2026-01-10T09:00:00Z", "annotated": True,
            # the verification given is not made on the tag's own text: not the tag's, so unknown
            "previous": {"tag": "v1.0.0", "commit": "aaa"}, "signature": "unknown",
            "release": {"draft": False, "prerelease": True, "published_at": "2026-01-10T10:05:00Z",
                        "url": "https://git.example.org/team/project/releases/tag/v1.1.0",
                        "assets": [{"name": "project-1.1.0.zip", "size": 2048}]},
            "pull": {"number": 3, "merged_at": "2026-01-10T08:59:00Z", "base": "main"},
            "checks": [{"name": "ci / lint", "kind": "status", "conclusion": None, "completed_at": None},
                       {"name": "ci / test", "kind": "status", "conclusion": "success",
                        "completed_at": "2026-01-10T09:30:00Z"}]})
        # no pull request known of the older commit: the code host answers 404, and that is an answer
        self.assertEqual((old["signature"], old["release"], old["pull"], old["checks"], old["previous"]),
                         ("light", None, None, [], None))
        self.assertEqual(row["packages"], [{"name": "project", "type": "container", "visibility": "private",
                                            "updated_at": "2026-01-10T10:00:00Z",
                                            "versions": [{"version": "1.1.0", "published_at": "2026-01-10T10:00:00Z"}]}])
        # this code host keeps no list of deployments: said, never an empty list
        self.assertNotIn("deployments", row)
        self.assertTrue(row["deployments_unread"])

    def test_every_call_of_a_repository_failed_leaves_no_made_up_answer(self):
        failed = {k: "HTTP 500" for k in self.HOST if k not in ("/repos/team/project$", "/repos/team/project/tags")}
        failed["/commits/aaa/pull"] = "HTTP 500"
        rows, err, _ = self.read(failed)
        self.assertEqual(err, "")
        row, v = rows[0], rows[0]["versions"][0]
        for field in ("signature", "release", "pull", "checks"):
            self.assertNotIn(field, v)
            self.assertIn("HTTP 500", v[field + "_unread"])
        self.assertNotIn("packages", row)
        self.assertIn("HTTP 500", row["packages_unread"])

    def test_a_token_that_may_not_list_packages_is_said_with_the_right_to_add(self):
        rows, _, _ = self.read({"/packages/team": "HTTP 403"})
        self.assertIn("read:package", rows[0]["packages_unread"])

    def test_a_repository_that_does_not_answer_is_an_error_when_none_does(self):
        rows, err, _ = self.read({"/repos/team/project$": "HTTP 404"})
        self.assertEqual(rows, [])
        self.assertIn("HTTP 404", err)

    def test_one_of_two_that_does_not_answer_is_said_on_its_row(self):
        get, _ = answers(self.HOST)
        rows, err = pub.forgejo({**self.SRC, "repos": ["team/project", "team/gone"]}, pub.DEFAULTS, get)
        self.assertEqual(err, "")
        self.assertEqual([("repo_unread" in r, "versions" in r) for r in rows], [(False, True), (True, False)])

    def test_a_signature_the_code_host_cannot_check_and_one_it_does_not_speak_of(self):
        tag = {"oid": "tag-object", "annotated": True}
        on_the_tag = "object bbb\ntype commit\ntag v1.1.0\n"
        self.assertEqual(pub.forgejo_signature(tag, {"verification": {"verified": True, "payload": on_the_tag}}, ""),
                         ("verified", ""))
        self.assertEqual(pub.forgejo_signature(tag, {"verification": {"verified": False, "payload": on_the_tag,
                                                                     "reason": "gpg.error.no_gpg_keys_found"}}, ""),
                         ("signed", ""))
        self.assertEqual(pub.forgejo_signature(tag, {}, ""), ("unknown", ""))

    def test_the_verification_of_the_commit_is_not_the_tag_s(self):
        # an unsigned annotated tag on a verified commit: the code host answers with the commit's verification
        of_the_commit = {"verification": {"verified": True, "payload": "tree abc\nparent def\n"}}
        self.assertEqual(pub.forgejo_signature({"oid": "tag-object", "annotated": True}, of_the_commit, ""),
                         ("unknown", ""))

    def test_a_tag_given_without_its_id_has_its_signature_unread(self):
        tags = [{"name": "v1.0.0", "commit": {"sha": "aaa", "created": "2026-01-01T09:00:00Z"}}]
        rows, _, _ = self.read({"/repos/team/project/tags": tags})
        v = rows[0]["versions"][0]
        self.assertNotIn("signature", v)
        self.assertNotIn("annotated", v)
        self.assertTrue(v["signature_unread"])

    def test_a_small_page_is_not_the_end_of_a_list(self):
        # an administrator set the pages to one row: the second tag is on the second page
        one, two = self.HOST["/repos/team/project/tags"]
        tags = "/repos/team/project/tags?limit=50&page="
        rows, _, asked = self.read({tags + "1": [one], tags + "2": [two], tags + "3": []})
        self.assertEqual([v["tag"] for v in rows[0]["versions"]], ["v1.1.0", "v1.0.0"])
        self.assertEqual(sum("/tags?" in a for a in asked), 3)

    def test_more_tags_than_are_read_give_no_version_rather_than_maybe_the_wrong_ones(self):
        full = [{"name": f"v0.{i}.0", "id": f"c{i}", "commit": {"sha": f"c{i}", "created": "2026-01-01T09:00:00Z"}}
                for i in range(pub.FJ_PAGE)]
        rows, _, _ = self.read({f"/repos/team/project/tags?limit=50&page={n}": full
                                for n in range(1, pub.TAG_PAGES + 1)})
        self.assertNotIn("versions", rows[0])
        self.assertTrue(rows[0]["versions_unread"])

    def test_tags_left_out_are_said_and_the_one_before_is_then_unread(self):
        tags = self.HOST["/repos/team/project/tags"][1:] + [{"name": "v0.9.0", "id": "x", "commit": {"sha": "x"}}]
        rows, _, _ = self.read({"/repos/team/project/tags": tags})
        self.assertTrue(rows[0]["tags_unread"])
        self.assertNotIn("previous", rows[0]["versions"][0])
        self.assertTrue(rows[0]["versions"][0]["previous_unread"])

    def test_dates_of_two_time_zones_order_by_the_moment(self):
        got = pub.by_date([{"date": "2026-01-10T09:00:00Z"}, {"date": "2026-01-10T10:30:00+02:00"},
                           {"date": "2026-01-10T09:30:00+00:00"}])
        self.assertEqual([t["date"] for t in got],
                         ["2026-01-10T09:30:00+00:00", "2026-01-10T09:00:00Z", "2026-01-10T10:30:00+02:00"])

    def test_a_name_with_a_space_is_asked_as_a_path_can_carry_it(self):
        get, asked = answers({})
        pub.forgejo({**self.SRC, "repos": ["team/my project"]}, pub.DEFAULTS, get)
        self.assertIn("/repos/team/my%20project", asked)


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
