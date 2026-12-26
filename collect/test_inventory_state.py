"""The rules of inventory_state.py, without a network, a cluster or a checkout."""
import datetime as dt
import unittest

import inventory_state as inv

S = {**inv.DEFAULTS, "cluster": {"on": "cluster"}}


def app(sync="Synced", health="Healthy", rev="abcdef0123456789"):
    return {"status": {"sync": {"status": sync, "revision": rev}, "health": {"status": health}}}


def unit(uid, on, **more):
    return {"id": uid, "name": uid, "on": on, "kind": "service", "deployer": "manual", "wanted": {"kind": "branch", "ref": "main"},
            "exposure": "local", "via": "none", **more}


class Checkout(unittest.TestCase):
    def test_no_folder_is_a_gap_and_a_folder_without_git_is_unknown(self):
        self.assertEqual(inv.checkout_running({}, None, None, None, 24)["state"], "gap")
        self.assertEqual(inv.checkout_running({}, "", None, None, 24)["state"], "unknown")

    def test_behind_is_late_and_level_is_ok(self):
        self.assertEqual(inv.checkout_running({"ref": "main"}, "main", 3, 1.0, 24)["state"], "late")
        self.assertEqual(inv.checkout_running({"ref": "main"}, "main", 0, 1.0, 24)["state"], "ok")

    def test_an_old_fetch_cannot_say_how_late(self):
        self.assertEqual(inv.checkout_running({}, "main", 0, 30.0, 24)["state"], "unknown")
        self.assertEqual(inv.checkout_running({}, "main", 0, None, 24)["state"], "unknown")

    def test_an_unknown_reference_is_unknown(self):
        self.assertEqual(inv.checkout_running({"ref": "release"}, "main", None, 1.0, 24)["state"], "unknown")


class Argo(unittest.TestCase):
    def test_states(self):
        self.assertEqual(inv.argo_running(None)["state"], "gap")
        self.assertEqual(inv.argo_running(app())["state"], "ok")
        self.assertEqual(inv.argo_running(app(sync="OutOfSync"))["state"], "late")
        self.assertEqual(inv.argo_running(app(health="Degraded"))["state"], "gap")
        self.assertEqual(inv.argo_running(app(sync="OutOfSync", health="Missing"))["state"], "gap")
        self.assertEqual(inv.argo_running(app(health="Progressing"))["state"], "unknown")

    def test_the_revision_is_shortened(self):
        self.assertEqual(inv.argo_running(app())["revision"], "abcdef0123")


class Foreign(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 26, 12, tzinfo=dt.timezone.utc)

    def reading(self, at):
        return {"at": at, "units": [{"id": "app:x@B", "running": {"state": "late", "why": "3 behind"}}]}

    def test_no_reading_is_unknown(self):
        self.assertEqual(inv.foreign_running(None, "app:x@B", 48, self.NOW)["state"], "unknown")

    def test_a_fresh_reading_speaks(self):
        r = inv.foreign_running(self.reading("2026-12-26T06:00:00+00:00"), "app:x@B", 48, self.NOW)
        self.assertEqual((r["state"], r["read_hours_ago"]), ("late", 6.0))

    def test_an_old_reading_is_unknown_and_keeps_its_last_word(self):
        r = inv.foreign_running(self.reading("2026-12-20T06:00:00+00:00"), "app:x@B", 48, self.NOW)
        self.assertEqual((r["state"], r["last"]), ("unknown", "late"))

    def test_a_unit_the_reading_does_not_name_is_unknown(self):
        self.assertEqual(inv.foreign_running(self.reading("2026-12-26T06:00:00+00:00"), "app:y@B", 48, self.NOW)["state"], "unknown")


class Build(unittest.TestCase):
    def doc(self, argo=None, foreign=None):
        units = [unit("app:a@A", "A", root="/x"), unit("app:b@B", "B"), unit("tool:c@A", "A"),
                 unit("service:web@cluster", "cluster", deployer="argocd", exposure="internet", via="tunnel"),
                 unit("service:gone@cluster", "cluster", deployer="argocd", exposure="unknown")]
        return inv.build({"schema": "x", "units": units, "unread": [{"what": "the NAS"}]}, S, "A", argo, foreign or {},
                         checkout=lambda root, ref, timeout: ("main", 2, 1.0))

    def test_each_unit_is_read_by_its_own_way(self):
        doc = self.doc(argo={"web": app(), "extra": app(sync="OutOfSync")})
        by = {u["id"]: u["running"]["state"] for u in doc["units"]}
        self.assertEqual(by, {"app:a@A": "late", "app:b@B": "unknown", "tool:c@A": "unknown",
                              "service:web@cluster": "ok", "service:gone@cluster": "gap"})
        self.assertEqual([u["name"] for u in doc["undeclared"]], ["extra"])
        self.assertEqual(doc["unread"], [{"what": "the NAS"}])

    def test_the_exposed_come_first(self):
        self.assertEqual(self.doc(argo={"web": app()})["units"][0]["id"], "service:web@cluster")

    def test_a_silent_cluster_is_unknown_and_names_nothing_undeclared(self):
        doc = self.doc(argo=None)
        self.assertEqual({u["id"]: u["running"]["state"] for u in doc["units"]}["service:web@cluster"], "unknown")
        self.assertEqual(doc["undeclared"], [])

    def test_counts(self):
        c = self.doc(argo={"web": app(health="Degraded")})["counts"]
        self.assertEqual((c["units"], c["exposed_not_ok"], c["by_exposure"]["internet"], c["by_machine"]["A"]), (5, 1, 1, 2))

    def test_no_root_is_carried_to_the_reading(self):
        self.assertTrue(all("root" not in u for u in self.doc()["units"]))


class ForeignFiles(unittest.TestCase):
    def test_a_machine_speaks_for_its_own_units_only(self):
        import json, tempfile
        from pathlib import Path
        folder = Path(tempfile.mkdtemp())
        (folder / "B.json").write_text(json.dumps({"schema": inv.SCHEMA, "machine": "B", "at": "2026-12-26T06:00:00+00:00",
                                                   "units": [{"id": "app:b@B", "on": "B"}, {"id": "app:a@A", "on": "A"}]}), encoding="utf-8")
        (folder / "A.json").write_text(json.dumps({"schema": inv.SCHEMA, "machine": "A", "units": []}), encoding="utf-8")
        (folder / "bad.json").write_text("{", encoding="utf-8")
        got = inv.read_foreign(str(folder), "A")
        self.assertEqual(list(got), ["B"])
        self.assertEqual([u["id"] for u in got["B"]["units"]], ["app:b@B"])


if __name__ == "__main__":
    unittest.main()
