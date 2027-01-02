"""The rules of doors.py, without a network nor a cluster."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import doors

NOW = dt.datetime(2026, 1, 10, 12, tzinfo=dt.timezone.utc)
CONFIG = """tunnel: "0000"
metrics: 0.0.0.0:2000
ingress:
  - hostname: "docs.example.org"
    service: "http://docs.internal:80"
    originRequest:
      access:
        audTag:
        - one
      hostname: inner.example.org
  - hostname: Sign.Example.org   # the sign-in
    service: https://sign.internal
  - service: http_status:404
warp-routing:
  enabled: false
"""
INV = {"units": [{"id": "service:docs@cluster", "exposure": "internet"}, {"id": "service:sign@cluster", "exposure": "vpn"},
                 {"id": "app:notes@laptop", "exposure": "local"}, {"id": "app:bank@laptop", "exposure": "internet"},
                 {"id": "app:wiki@laptop", "exposure": "lan"}]}
DOCS = {"host": "docs.example.org", "unit": "service:docs@cluster"}


def settings(**more):
    return {**doors.DEFAULTS, "tunnel": {"namespace": "t", "configmap": "c"}, **more}


def built(rules=None, inv=INV, why=None, **more):
    return doors.build(settings(**more), inv, "laptop", tunnel=lambda t, timeout: (rules, why), now=NOW)


def rule(host, closed=False):
    return {"hostname": host, "closed": closed}


def states(doc):
    return {d["name"]: d["state"] for d in doc["doors"]}


class Ingress(unittest.TestCase):
    def test_the_names_and_the_closed_last_rule(self):
        self.assertEqual(doors.ingress_of(CONFIG), [rule("docs.example.org"), rule("sign.example.org"), rule(None, True)])

    def test_a_list_at_the_margin_and_other_ends_of_line(self):
        text = "ingress:\r\n- hostname: a.example.org\r\n  service: http://x\r\n- service: http://y\r\nmetrics: z\r\n"
        self.assertEqual(doors.ingress_of(text), [rule("a.example.org"), rule(None)])

    def test_what_is_not_understood_is_refused_never_skipped(self):
        for text in ("", "tunnel: x\n", "ingress: []\n", "ingress:\n", "ingress: [{hostname: a, service: b}]\n",
                     "ingress:\n  - {hostname: a.example.org, service: http://x}\n", "ingress:\n  - hostname: a.example.org\n",
                     "ingress:\n  -\n    hostname: a\n    service: b\n", "ingress:\n  - hostname: &x a\n    service: b\n",
                     "ingress:\n  - hostname: |\n      a\n    service: b\n", "ingress:\n  - hostname: \"a\\x2eb\"\n    service: b\n",
                     "ingress:\n  - service: b\n    hostname: a\n    hostname: c\n", "ingress:\n  - service: b\n    \"hostname\": a\n",
                     "ingress:\n  - service: b\ningress:\n  - service: c\n", "ingress:\n\t- service: b\n"):
            with self.subTest(text), self.assertRaises(doors.Unreadable):
                doors.ingress_of(text)


class Tunnel(unittest.TestCase):
    def read(self, code=0, out="", **t):
        with mock.patch.object(doors.inventory, "run", return_value=(code, out)) as run:
            return doors.read_tunnel({"namespace": "t", "configmap": "c", **t}, 5), run

    def test_it_only_gets_the_one_configmap(self):
        (rules, why), run = self.read(out=json.dumps({"data": {"config.yaml": CONFIG}}), context="home")
        self.assertEqual((len(rules), why), (3, None))
        self.assertEqual(run.call_args[0][0], ["kubectl", "--context", "home", "get", "configmap", "c", "-n", "t", "-o", "json",
                                               "--request-timeout=5s"])

    def test_every_failure_is_said(self):
        for code, out in ((1, ""), (0, "{"), (0, "[]"), (0, "{}"), (0, json.dumps({"data": {"config.yaml": "ingress: []"}}))):
            rules, why = self.read(code, out)[0]
            self.assertIsNone(rules)
            self.assertTrue(why)
        self.assertIsNone(doors.read_tunnel({}, 5)[0])


class Doors(unittest.TestCase):
    def test_expected_and_declared_is_ok_and_the_rest_is_a_gap(self):
        doc = built([rule("docs.example.org"), rule("sign.example.org"), rule("new.example.org"), rule("gone-unit.example.org"), rule(None, True)],
                    expected=[DOCS, {"host": "Sign.example.org", "unit": "service:sign@cluster"},
                              {"host": "gone-unit.example.org", "unit": "service:none@cluster"}])
        self.assertEqual(states(doc), {"docs.example.org": "ok", "sign.example.org": "gap", "new.example.org": "gap", "gone-unit.example.org": "gap"})
        self.assertEqual((doc["counts"]["gap"], doc["doors"][0]["state"], doc["doors"][-1]["state"]), (3, "gap", "ok"))

    def test_a_rule_for_every_name_is_a_gap_even_expected(self):
        doc = built([rule("*.example.org"), rule(None)], expected=[{"host": "*.example.org", "unit": "service:docs@cluster"}])
        self.assertEqual(states(doc), {"*.example.org": "gap", "*": "gap"})

    def test_an_expected_name_no_longer_published_or_without_a_unit_is_to_look_at(self):
        doc = built([rule("a.example.org"), rule(None, True)], expected=[DOCS, {"host": "a.example.org"}])
        self.assertEqual(states(doc), {"docs.example.org": "late", "a.example.org": "late"})

    def test_a_most_private_app_is_never_ok(self):
        bank = {"host": "bank.example.org", "unit": "app:bank@laptop"}
        self.assertEqual(states(built([rule("bank.example.org")], expected=[{**bank, "keeps": 3}])), {"bank.example.org": "gap"})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "apps.json"
            path.write_text('{"apps": {"bank": {"keeps": 3}}}', encoding="utf-8")
            # the owner's list cannot lower what the levels say
            self.assertEqual(states(built([rule("bank.example.org")], expected=[{**bank, "keeps": 1}], levels=str(path))), {"bank.example.org": "gap"})
        doc = built([rule("bank.example.org")], expected=[bank], levels="/nowhere.json")
        self.assertIn("Le niveau des apps", [u["what"] for u in doc["unread"]])

    def test_what_was_not_read_is_said_and_shows_no_door(self):
        doc = built(None, why="silent", expected=[DOCS], unread=[{"what": "The router", "why": "no reader"}])
        self.assertEqual((doc["doors"], doc["read"]), ([], []))
        self.assertEqual(doc["unread"], [{"what": "Le tunnel", "why": "silent"}, {"what": "The router", "why": "no reader"}])
        self.assertEqual(doors.build({**doors.DEFAULTS}, INV, "laptop", now=NOW)["unread"][0]["what"], "Le tunnel")

    def test_without_an_inventory_an_expected_name_is_unknown_and_another_still_a_gap(self):
        doc = built([rule("docs.example.org"), rule("new.example.org")], inv=None, expected=[DOCS])
        self.assertEqual(states(doc), {"docs.example.org": "unknown", "new.example.org": "gap"})


class Ports(unittest.TestCase):
    def read(self, ports, at="2026-01-10T11:00:00Z", **more):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ports.json"
            path.write_text(json.dumps({"schema": "hub.ports/v1", "at": at, "ports": ports, **more}), encoding="utf-8")
            return built([rule(None, True)], ports=str(path))

    def test_an_app_wider_than_declared_is_to_look_at(self):
        doc = self.read([{"port": 1, "bound": "all", "apps": ["notes"]}, {"port": 2, "bound": "local", "apps": ["notes"]},
                         {"port": 3, "bound": "lan", "apps": ["wiki"]}, {"port": 4, "bound": "lan", "apps": ["other"]},
                         {"port": 5, "bound": "all", "programs": ["system"]}, {"port": 6, "bound": "moon", "apps": ["notes"]}])
        self.assertEqual(states(doc), {"notes, port 1": "late", "other, port 4": "late", "notes, port 6": "unknown"})
        self.assertEqual(doc["read"], ["tunnel", "ports"])

    def test_an_old_undated_or_other_reading_is_unread(self):
        for more in ({"at": "2026-01-01T00:00:00Z"}, {"at": None}, {"schema": "hub.ports/v2"}):
            doc = self.read([{"port": 1, "bound": "all", "apps": ["notes"]}], **more)
            self.assertEqual((doc["doors"], doc["read"], doc["unread"][0]["what"]), ([], ["tunnel"], "Les ports de cette machine"))


if __name__ == "__main__":
    unittest.main()
