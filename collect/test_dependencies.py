"""The rules of dependencies.py, on invented projects: no git, no code host, no command is run."""

import datetime as dt
import unittest

import dependencies as dp

NOW = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
AT = "2026-01-10T12:00+00:00"
RES = {"range": "v1..main", "files": 40, "contracts": {"cli": {}, "other": {}},
       "consumers": [{"name": "quiet", "reads": 0, "changed": [], "removed": []},
                     {"name": "safe", "reads": 5, "changed": [], "removed": []},
                     {"name": "touched", "reads": 2, "changed": ["status"], "removed": []},
                     {"name": "broken", "reads": 9, "changed": [], "removed": ["old"]},
                     {"name": "away", "missing": True}]}


def states(links):
    return {(x["from"], x["to"]): x["state"] for x in links}


class Sources(unittest.TestCase):
    def test_a_project_waits_only_where_a_command_it_calls_changes(self):
        got = dp.from_impact("Engine", RES, AT)
        self.assertEqual(states(got), {("engine", "safe"): "free", ("engine", "touched"): "waits",
                                       ("engine", "broken"): "waits"})
        self.assertEqual([x["weight"] for x in got], [5, 2, 9])
        self.assertIn("retirées : old", got[2]["detail"])

    def test_a_late_copy_drifts_and_holds_nobody(self):
        pin = {"provider": "me/kit", "name": "kit", "file": "kit.json"}
        got = dp.from_pins(pin, {"me/old": "0.9.0", "me/new": "0.10.0", "me/kit": "0.10.0"}, "0.10.0", AT)
        self.assertEqual(states(got), {("kit", "new"): "free", ("kit", "old"): "drift"})
        self.assertEqual(states(dp.from_pins(pin, {"me/old": "0.9.0"}, "", AT)), {("kit", "old"): "unknown"})

    def test_a_map_is_read_from_the_provider_to_who_depends(self):
        doc = {"generated": "2026-01-09T00:00:00Z", "nodes": [{"id": "app:hub/a", "label": "A"}],
               "links": [{"source": "app:hub/a", "target": "app:hub/bus", "type": "uses", "state": "today", "label": "x"},
                         {"source": "app:hub/a", "target": "app:hub/b", "type": "bus", "state": "today", "label": "2 topics"},
                         {"source": "app:hub/a", "target": "app:hub/c", "type": "bus", "state": "target", "label": "later"},
                         {"source": "part:hub/page", "target": "app:hub/a", "type": "catalogue", "state": "today"}]}
        got = dp.from_map(doc, ["uses", "bus"], "today", AT)
        self.assertEqual(states(got), {("bus", "a"): "together", ("a", "b"): "free"})
        self.assertEqual((got[0]["kind"], got[1]["kind"], got[0]["at"]), ("live", "contract", "2026-01-09T00:00:00Z"))

    def test_a_private_repository_and_its_public_copy_move_together(self):
        doc = {"projects": [{"name": "app", "repos": ["app", "app-app"]}, {"name": "solo", "repos": ["solo"]},
                            {"name": "odd", "repos": ["other-app"]}]}
        self.assertEqual(states(dp.from_registry(doc, "-app", AT)), {("app", "app-app"): "together"})
        self.assertEqual(dp.from_registry(doc, "", AT), [])

    def test_a_declared_link_needs_both_ends(self):
        got = dp.from_declared([{"from": "a", "to": "b", "why": "à bouger ensemble"}, {"from": "c", "to": "d"},
                                {"from": "x"}, "noise"], AT)
        self.assertEqual(states(got), {("a", "b"): "together", ("c", "d"): "unknown"})


class Assemble(unittest.TestCase):
    def test_a_measured_link_replaces_the_declared_one_and_names_are_one_node(self):
        links = dp.from_pins({"provider": "me/kit", "name": "kit", "file": "kit.json"}, {"Me/App": "1"}, "2", AT) + \
            dp.from_declared([{"from": "kit", "to": "app", "why": "copy"}, {"from": "kit", "to": "other"}], AT)
        doc = dp.assemble(links, ["me/app", "me/lonely"], NOW)
        self.assertEqual([(x["from"], x["to"], x["kind"]) for x in doc["links"]],
                         [("kit", "app", "pin"), ("kit", "other", "declared")])
        nodes = {n["id"]: n for n in doc["nodes"]}
        self.assertEqual((nodes["kit"]["feeds"], nodes["app"]["held"], nodes["lonely"]["held"]), (2, "drift", "none"))
        self.assertEqual((doc["counts"]["alone"], doc["counts"]["drift"], doc["counts"]["nodes"]), (1, 1, 4))
        self.assertNotIn("names", doc["links"][0])

    def test_what_holds_a_project_is_its_worst_link(self):
        links = dp.from_impact("engine", RES, AT) + dp.from_pins(
            {"provider": "kit", "file": "kit.json"}, {"touched": "1", "safe": "1"}, "2", AT)
        held = {n["id"]: n["held"] for n in dp.assemble(links, [], NOW)["nodes"]}
        self.assertEqual((held["touched"], held["safe"], held["engine"]), ("waits", "drift", "none"))

    def test_another_name_of_a_project_is_the_same_node(self):
        dp.ALIASES["nick"] = "app"
        try:
            self.assertEqual((dp.key("hub:nick"), dp.key("me/App")), ("app", "app"))
        finally:
            dp.ALIASES.clear()

    def test_a_pin_is_read_only_in_the_repositories_of_its_own_host(self):
        repos = [("me/a", "Hub"), ("me/b", "Other"), ("corp/c", "Inside"), ("me/d", "Local")]
        sources = [{"name": "Hub", "type": "github"}, {"name": "Other", "type": "forgejo"},
                   {"name": "Inside", "type": "github", "host": "ghe.example.org"}, {"name": "Local", "type": "git"}]
        self.assertEqual(dp.readable(repos, sources, ""), ["me/a"])
        self.assertEqual(dp.readable(repos, sources, "ghe.example.org"), ["corp/c"])

    def test_small_things(self):
        self.assertEqual((dp.key("Me/App"), dp.key("app:hub/App"), dp.key(" app ")), ("app", "app", "app"))
        self.assertLess(dp.version("v0.9.0"), dp.version("0.10.0"))
        self.assertEqual((dp.dig({"a": {"b": 3}}, "a.b"), dp.dig({"a": 1}, "a.b")), (3, None))


if __name__ == "__main__":
    unittest.main()
