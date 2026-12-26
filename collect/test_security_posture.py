"""python -m unittest test_security_posture   (no network: the rules only)"""

import unittest

import security_posture as sp

D = sp.DEFAULTS


def facts(**kw):
    base = {"private": False, "default": "main", "secret_scanning": "enabled", "push_protection": "enabled",
            "ci_secret_scan": None, "secret_alerts": 0, "sensitive": [], "vulns": {}, "ecosystems": ["python"],
            "unlocked": [], "workflows": [{"file": "ci.yml", "unpinned": [], "faults": []}], "protected": True,
            "policy": "SECURITY.md"}
    return {**base, **kw}


def state(check, **kw):
    return sp.cells_of(facts(**kw))[check]["state"]


class Names(unittest.TestCase):
    def find(self, *paths):
        return sp.sensitive_files(list(paths), D["sensitive_names"], D["sensitive_allow"])

    def test_names_that_ask_for_a_look(self):
        self.assertEqual(self.find(".env", "deploy/id_rsa", "infra/prod.tfstate", "src/app.py"),
                         [".env", "deploy/id_rsa", "infra/prod.tfstate"])

    def test_examples_public_halves_and_sealed_files_are_left_alone(self):
        self.assertEqual(self.find(".env.example", ".env.prod.example", "keys/id_ed25519.pub", "vault/secrets.yaml.age",
                                   "ca/internal_ca_cert.pem", ".github/workflows/secrets.yml",
                                   "chart/templates/secrets.yaml", "web/node_modules/x/.npmrc"), [])


class Locks(unittest.TestCase):
    def test_a_manifest_without_a_lock(self):
        self.assertEqual(sp.unlocked(["package.json", "src/a.js"]), (["node"], ["node"]))
        self.assertEqual(sp.unlocked(["package.json", "pnpm-lock.yaml"]), ([], ["node"]))

    def test_a_lock_anywhere_in_the_repository_counts(self):
        self.assertEqual(sp.unlocked(["apps/a/package.json", "pnpm-lock.yaml"])[0], [])

    def test_python_locks_have_many_names(self):
        self.assertEqual(sp.unlocked(["pyproject.toml", "packages/x/locks/base.txt"])[0], [])
        self.assertEqual(sp.unlocked(["pyproject.toml", "requirements-lock.txt"])[0], [])
        self.assertEqual(sp.unlocked(["pyproject.toml"])[0], ["python"])

    def test_vendored_trees_do_not_count(self):
        self.assertEqual(sp.unlocked(["web/node_modules/x/package.json"]), ([], []))


class Workflows(unittest.TestCase):
    def test_an_action_named_by_a_tag_is_not_pinned(self):
        text = ("steps:\n  - uses: actions/checkout@v4\n"
                "  - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n"
                "  - uses: ./.github/actions/local\n  - uses: docker://alpine@sha256:abc\n  - uses: docker://alpine:3\n")
        self.assertEqual(sp.unpinned_actions(text), ["actions/checkout@v4", "docker://alpine:3"])

    def test_a_workflow_that_bounds_its_token(self):
        self.assertEqual(sp.workflow_faults("on: push\npermissions:\n  contents: read\njobs: {}\n"), [])
        self.assertEqual(sp.workflow_faults("on: push\njobs: {}\n"), ["sans bloc permissions"])

    def test_pull_request_target_is_named(self):
        self.assertIn("pull_request_target", sp.workflow_faults("on:\n  pull_request_target:\npermissions: {}\n"))
        self.assertIn("pull_request_target", sp.workflow_faults("on: [push, pull_request_target]\npermissions: {}\n"))


class Cells(unittest.TestCase):
    def test_everything_in_place(self):
        cells = sp.cells_of(facts())
        self.assertEqual({c["state"] for c in cells.values()}, {"ok"})
        self.assertEqual(sp.verdict_of(cells), ("sound", 0, 0))

    def test_an_open_alert_on_the_forge_is_an_alert_and_a_name_is_only_a_look(self):
        self.assertEqual(state("secrets", secret_alerts=2), "alert")
        self.assertEqual(state("secrets", sensitive=[".env"]), "look")

    def test_the_reason_shown_holds_a_count_and_no_path(self):
        why = sp.cells_of(facts(secret_alerts=2, sensitive=["deploy/prod.key"]))["secrets"]["why"]
        self.assertNotIn("prod.key", why)

    def test_a_scan_that_only_runs_in_ci_counts_and_a_phantom_one_does_not(self):
        self.assertEqual(state("secrets", secret_scanning=None, ci_secret_scan="runs"), "ok")
        self.assertEqual(state("secrets", secret_scanning=None, ci_secret_scan="phantom"), "gap")
        self.assertEqual(state("secrets", secret_scanning=None, ci_secret_scan=None), "unknown")

    def test_vulnerabilities(self):
        self.assertEqual(state("vulns", vulns={"high": 1}), "alert")
        self.assertEqual(state("vulns", vulns="disabled"), "gap")
        self.assertEqual(state("vulns", vulns="disabled", ecosystems=[]), "na")
        self.assertEqual(state("vulns", vulns=None), "unknown")

    def test_no_workflow_no_question(self):
        cells = sp.cells_of(facts(workflows=[]))
        self.assertEqual((cells["actions"]["state"], cells["perms"]["state"]), ("na", "na"))

    def test_branch_and_policy(self):
        self.assertEqual(state("branch", protected=False), "gap")
        self.assertEqual(state("branch", protected=None), "unknown")

    def test_a_rule_protects_only_by_what_it_forbids(self):
        self.assertEqual(sp.rules_missing([{"type": "pull_request"}, {"type": "non_fast_forward"}]), [])
        self.assertEqual(sp.rules_missing([{"type": "update"}, {"type": "non_fast_forward"}]), [])
        self.assertEqual(sp.rules_missing([{"type": "required_linear_history"}]),
                         ["une poussée directe", "une poussée forcée"])
        self.assertEqual(sp.rules_missing([{"type": "pull_request"}]), ["une poussée forcée"])
        cell = sp.cells_of(facts(protected=False, rules_open_to=["une poussée forcée"]))["branch"]
        self.assertEqual(cell["state"], "gap")
        self.assertIn("laissent passer une poussée forcée", cell["why"])
        self.assertEqual(state("policy", policy=""), "gap")
        self.assertEqual(state("policy", policy="", private=True), "na")

    def test_an_accepted_gap_stays_visible_and_an_alert_cannot_be_accepted(self):
        cells = sp.cells_of(facts(protected=False, vulns={"high": 1}))
        sp.accept(cells, "me/app", [{"match": "me/*", "check": "branch", "reason": "solo repo"},
                                    {"match": "me/*", "check": "vulns", "reason": "no"}])
        self.assertEqual((cells["branch"]["state"], cells["vulns"]["state"]), ("accepted", "alert"))
        self.assertEqual(sp.verdict_of(cells), ("alert", 1, 0))


class Matrix(unittest.TestCase):
    CONTROLS = {"branch": ["DRT-1"], "locks": ["FAB-1"]}

    def repo(self, name, **kw):
        return {"repo": name, "cells": sp.cells_of(facts(**kw))}

    def rows(self, repos, declared, views=None):
        return {r["control"]: r for r in sp.against_matrix(repos, self.CONTROLS, declared, views or {})}

    def test_declared_present_from_one_place_and_absent_elsewhere(self):
        got = self.rows([self.repo("me/a"), self.repo("me/b", protected=False)],
                        {"DRT-1": {"state": "present", "text": "t", "priority": 2, "level": 1}})
        self.assertEqual(got["DRT-1"]["reading"], "optimistic")
        self.assertEqual(got["DRT-1"]["measured"], {"present": 1, "partial": 0, "absent": 1, "unknown": 0})
        self.assertEqual(got["DRT-1"]["absent_in"], ["me/b"])

    def test_the_measure_confirms_or_fills_an_unknown(self):
        got = self.rows([self.repo("me/a")], {"DRT-1": {"state": "present"}, "FAB-1": {"state": "unknown"}})
        self.assertEqual((got["DRT-1"]["reading"], got["FAB-1"]["reading"]), ("agrees", "pessimistic"))
        got = self.rows([self.repo("me/a"), self.repo("me/b", protected=False)], {"DRT-1": {"state": "unknown"}})
        self.assertEqual(got["DRT-1"]["reading"], "now_measured")

    def test_only_a_secret_scanner_counts_as_a_secret_scan(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            rows = [{"repo": "Me/A", "kinds": {"security": "runs", "secrets": "none"}},
                    {"repo": "me/b", "kinds": {"security": "runs", "secrets": "runs"}},
                    {"repo": "me/old", "kinds": {"security": "runs"}}]
            (Path(d) / "coverage.json").write_text(json.dumps({"repos": rows}), encoding="utf-8")
            self.assertEqual(sp.ci_secret_scans(Path(d)), {"me/a": "none", "me/b": "runs"})

    def test_nothing_measured_confirms_nothing(self):
        for declared in ("present", "unknown", "absent"):
            got = self.rows([self.repo("me/a", protected=None)], {"DRT-1": {"state": declared}})
            self.assertEqual(got["DRT-1"]["reading"], "unread", declared)

    def test_a_check_that_does_not_apply_says_nothing_of_the_control(self):
        got = self.rows([self.repo("me/a", ecosystems=[])], {"FAB-1": {"state": "present"}})
        self.assertNotIn("FAB-1", got)

    def test_a_control_the_matrix_does_not_hold(self):
        self.assertEqual(self.rows([self.repo("me/a")], {})["DRT-1"]["reading"], "undeclared")

    def test_evidence_from_another_view_counts(self):
        got = self.rows([], {"FAB-9": {"state": "partial"}}, {"FAB-9": {"me/a": "present", "me/b": "absent"}})
        self.assertEqual(got["FAB-9"]["reading"], "optimistic")

    def test_the_worst_disagreement_comes_first(self):
        rows = sp.against_matrix([self.repo("me/a", protected=False)], self.CONTROLS,
                                 {"DRT-1": {"state": "present", "priority": 2}, "FAB-1": {"state": "present"}}, {})
        self.assertEqual([r["control"] for r in rows], ["DRT-1", "FAB-1"])


if __name__ == "__main__":
    unittest.main()


class NotReadIsNotClean(unittest.TestCase):
    """What could not be read is said unknown, never in place."""

    def test_an_alert_count_that_was_not_read(self):
        self.assertEqual(state("secrets", secret_alerts=None), "unknown")
        self.assertEqual(state("secrets", secret_alerts=None, secret_scanning="disabled"), "gap")

    def test_a_workflow_that_was_not_read(self):
        w = [{"file": "ci.yml", "unpinned": [], "faults": [], "unread": True}]
        self.assertEqual(state("actions", workflows=w), "unknown")
        self.assertEqual(state("perms", workflows=w), "unknown")
        w.append({"file": "b.yml", "unpinned": ["a/b@v1"], "faults": ["sans bloc permissions"]})
        self.assertEqual(state("actions", workflows=w), "gap")
        self.assertEqual(state("perms", workflows=w), "gap")

    def test_a_file_list_that_was_not_read(self):
        for check in ("locks", "actions", "perms"):
            self.assertEqual(state(check, tree_unread=True, workflows=[], ecosystems=[]), "unknown")

    def test_write_all_is_a_fault(self):
        self.assertIn("permissions write-all", sp.workflow_faults("on: push\npermissions: write-all\njobs: {}\n"))
        self.assertEqual(sp.workflow_faults("on: push\npermissions:\n  contents: read\n"), [])


class PartialReadings(unittest.TestCase):
    def test_sound_is_for_a_repository_read_in_full(self):
        self.assertEqual(sp.verdict_of(sp.cells_of(facts(protected=None)))[0], "unknown")
        self.assertEqual(sp.verdict_of(sp.cells_of(facts(protected=None, secret_alerts=1)))[0], "alert")

    def test_a_truncated_file_list_proves_nothing_clean(self):
        self.assertEqual(state("secrets", tree_truncated=True), "unknown")
        self.assertEqual(state("locks", tree_truncated=True), "unknown")
        self.assertEqual(state("secrets", tree_truncated=True, secret_alerts=2), "alert")
        self.assertEqual(state("locks", tree_truncated=True, unlocked=["python"]), "gap")
        self.assertEqual(state("secrets", tree_unread=True), "unknown")

    def test_quoted_write_all(self):
        self.assertIn("permissions write-all", sp.workflow_faults('permissions: "write-all"\n'))

    def test_single_quoted_write_all(self):
        self.assertIn("permissions write-all", sp.workflow_faults("permissions: 'write-all'\n"))

    def test_no_dependency_seen_in_a_partial_list_is_not_a_proof(self):
        self.assertEqual(state("vulns", vulns="disabled", ecosystems=[]), "na")
        self.assertEqual(state("vulns", vulns="disabled", ecosystems=[], tree_truncated=True), "unknown")
        self.assertEqual(state("vulns", vulns="disabled", ecosystems=[], tree_unread=True), "unknown")
