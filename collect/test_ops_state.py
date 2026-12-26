"""python -m unittest test_ops_state   (no command run: the rules only)"""

import datetime as dt
import unittest

import ops_state as ops


def ago(days):
    return (ops.NOW - dt.timedelta(days=days)).isoformat()


def day(days):
    return (ops.NOW - dt.timedelta(days=days)).date().isoformat()


SCHEDULES = """alerts-pass (brain): brain alerts --all --notify, every 15m and at logon: installed 2026-11-16T14:39:05+00:00
  hidden, enabled, last run 2026-12-25T20:15:01.0000000Z (result 267009)
  value: projects.yaml: brain.schedules.alerts-pass; change: brain schedule set alerts-pass
night-queue (brain): brain night run --apply, daily at 01:00: not for this machine
  hidden, disabled
digest-weekly (brain): brain digest --all --write, mon at 09:30: not installed here
alerts pass: alerts-pass every 15m, last 9 min ago; nothing sent: $BRAIN_NTFY_TOPIC not set (brain notify setup ntfy)
"""


class Engine(unittest.TestCase):
    def test_installed_is_the_last_tag(self):
        got = ops.engine_lines({"installed": "0.12.1", "latest": "0.12.1"}, [])
        self.assertEqual([x["state"] for x in got], ["ok"])

    def test_a_newer_tag_exists(self):
        self.assertEqual(ops.engine_lines({"installed": "0.12.1", "latest": "v0.13.0"}, [])[0]["state"], "late")

    def test_a_pin_ahead_of_what_is_installed(self):
        got = ops.engine_lines({"installed": "0.12.1", "latest": "0.13.0"}, [{"name": "p", "repo": "r", "pinned": "v0.13.0"}])
        self.assertEqual(got[1]["state"], "late")

    def test_no_answer_is_unread_not_fine(self):
        self.assertEqual(ops.engine_lines(None, [])[0]["state"], "unknown")


class Checkout(unittest.TestCase):
    def line(self, **kw):
        base = {"name": "app", "branch": "main", "default": "origin/main", "behind": 0, "oldest": "", "dirty": 0,
                "fetched_hours": 1.0, "stale_hours": 24}
        return ops.checkout_line(**{**base, **kw})

    def test_up_to_date(self):
        self.assertEqual(self.line()["state"], "ok")

    def test_merged_and_not_pulled(self):
        got = self.line(behind=86, oldest=ago(2))
        self.assertEqual(got["state"], "late")
        self.assertIn("86 commit(s)", got["why"])

    def test_on_another_branch_it_cannot_say(self):
        self.assertEqual(self.line(branch="feat/x")["state"], "unknown")

    def test_a_checkout_not_fetched_lately_cannot_say_how_late_it_is(self):
        self.assertEqual(self.line(fetched_hours=80.0)["state"], "unknown")
        self.assertEqual(self.line(fetched_hours=None)["state"], "unknown")


class Schedules(unittest.TestCase):
    def setUp(self):
        self.lines, self.alerts_pass = ops.schedule_lines(SCHEDULES)

    def test_each_declared_schedule_has_a_line(self):
        self.assertEqual([(x["name"], x["state"]) for x in self.lines],
                         [("alerts-pass", "ok"), ("night-queue", "unknown"), ("digest-weekly", "gap")])

    def test_the_last_run_is_read(self):
        self.assertIn("last_run_days", self.lines[0])

    def test_a_pass_that_sends_nothing_is_a_gap(self):
        self.assertEqual(self.alerts_pass["state"], "gap")
        self.assertEqual(ops.schedule_lines("alerts pass: alerts-pass every 15m, last 2 min ago")[1]["state"], "ok")

    def test_no_secret_name_or_command_to_run_in_the_reason(self):
        self.assertNotIn("NTFY", self.alerts_pass["why"])


class Backups(unittest.TestCase):
    def test_a_spool_with_no_remote(self):
        got = ops.spool_lines("spool: C:/x\nremote: none (the files wait here)\nstores: ledger, usage; keep 3\nlast push: never\n")
        self.assertEqual(got[0]["state"], "gap")

    def test_a_spool_pushed(self):
        got = ops.spool_lines("spool: C:/x\nremote: D:/copies\nstores: ledger\nlast push: 2026-12-24T07:00Z\n")
        self.assertEqual(got[0]["state"], "ok")
        self.assertEqual(ops.spool_lines("spool: C:/x\nremote: D:/copies\nlast push: never\n")[0]["state"], "gap")

    def test_the_vault_s_verdict_and_warnings(self):
        got = ops.vault_lines("vault FAIL (3 recipient(s)): canary a: never sealed (brain vault canary)\n"
                              "vault warning: recovery: never drilled (brain vault drill recovery)\n")
        self.assertEqual([x["state"] for x in got], ["gap", "late"])
        self.assertNotIn("brain vault", got[0]["why"] + got[1]["why"])
        self.assertEqual(ops.vault_lines("")[0]["state"], "unknown")

    def test_app_backups(self):
        self.assertEqual(ops.backup_lines(None, 2)[0]["state"], "unknown")
        got = ops.backup_lines({"plantes": day(0), "maison": day(5), "radar": ""}, 2)
        self.assertEqual({x["name"]: x["state"] for x in got},
                         {"Sauvegarde de maison": "late", "Sauvegarde de plantes": "ok", "Sauvegarde de radar": "gap"})

    def test_drills(self):
        kinds = {"restore-drill": "Restauration", "rollback-drill": "Retour arrière", "fire-drill": "Incident"}
        got = ops.drill_lines([f"{day(10)}-restore-drill", f"{day(200)}-rollback-drill", f"{day(300)}-rollback-drill",
                               "notes"], kinds, 90)
        self.assertEqual([x["state"] for x in got], ["ok", "late", "gap"])


class Alerts(unittest.TestCase):
    DOC = {"projects": [
        {"project": "a", "counts": {"error": 1, "warn": 2}, "alerts": [
            {"level": "error", "subject": "hook", "message": "killed", "since": ago(1)},
            {"level": "warn", "subject": "disk", "message": "83 %", "since": ago(9)}]},
        {"project": "b", "counts": {"error": 1}, "alerts": [
            {"level": "error", "subject": "hook", "message": "killed", "since": ago(1)}]},
        {"project": "c", "counts": {}, "alerts": []}]}

    def test_a_line_per_project_with_open_alerts(self):
        lines, _ = ops.alert_lines(self.DOC, 10)
        self.assertEqual([(x["name"], x["state"]) for x in lines], [("a", "gap"), ("b", "gap")])

    def test_a_machine_alert_repeated_under_every_project_is_shown_once(self):
        _, worst = ops.alert_lines(self.DOC, 10)
        self.assertEqual([(a["subject"], a["projects"]) for a in worst], [("hook", 2), ("disk", 1)])

    def test_nothing_open(self):
        self.assertEqual(ops.alert_lines({"projects": []}, 10)[0][0]["state"], "ok")
        self.assertEqual(ops.alert_lines(None, 10)[0][0]["state"], "unknown")


def node(name, ready=True, unschedulable=False):
    return {"metadata": {"name": name}, "spec": {"unschedulable": unschedulable},
            "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "Unknown"}]}}


def app(name, sync="Synced", health="Healthy", rev=""):
    return {"metadata": {"name": name}, "status": {"sync": {"status": sync, "revision": rev}, "health": {"status": health}}}


class Cluster(unittest.TestCase):
    TOP = ("NAME CPU(cores) CPU(%) MEMORY(bytes) MEMORY(%)\n"
           "a 41m 0% 1859Mi 7%\nb 969m 7% 16587Mi 82%\nc <unknown> <unknown> <unknown> <unknown>\n")

    def test_nodes(self):
        lines, records = ops.node_lines({"items": [node("a"), node("b"), node("c", ready=False, unschedulable=True)]},
                                        self.TOP, 70, "k")
        self.assertEqual([(x["name"], x["state"]) for x in lines], [("Nœud c", "gap"), ("Nœuds de k", "late")])
        self.assertIn("chargé(s) : b", lines[-1]["why"])
        self.assertIn("à moins de 10 % de processeur (a, b)", lines[-1]["why"])
        self.assertEqual(records[2], {"name": "c", "ready": False, "schedulable": False, "cpu_pct": None, "mem_pct": None})

    def test_a_cluster_that_does_not_answer_is_unread(self):
        self.assertEqual(ops.node_lines(None, "", 70, "k")[0][0]["state"], "unknown")
        self.assertEqual(ops.argo_lines(None, {}, "k")[0]["state"], "unknown")
        self.assertEqual(ops.velero_lines(None, None, "k")[0]["state"], "unknown")
        self.assertEqual(ops.policy_lines(None, "k"), [])

    def test_applications_out_of_sync_and_unhealthy(self):
        rev = "a" * 40
        got = ops.argo_lines({"items": [app("x"), app("y", sync="OutOfSync", rev=rev), app("z", health="Degraded")]},
                             {rev: 12}, "k")
        self.assertEqual([x["state"] for x in got], ["gap", "late"])
        self.assertIn("z (Degraded)", got[0]["why"])
        self.assertIn("12 commit(s) d'avance", got[1]["why"])
        self.assertEqual(ops.argo_lines({"items": [app("x")]}, {}, "k")[0]["state"], "ok")

    def test_backup_schedules(self):
        def sched(name, cron, paused=False):
            return {"metadata": {"name": name}, "spec": {"schedule": cron, "paused": paused}}

        def backup(s, days, phase="Completed"):
            return {"metadata": {"creationTimestamp": ago(days), "labels": {"velero.io/schedule-name": s}},
                    "status": {"phase": phase}}
        got = ops.velero_lines(
            {"items": [sched("daily", "0 3 * * *"), sched("weekly", "0 2 * * 0"), sched("old", "0 3 * * *"),
                       sched("failed", "0 3 * * *"), sched("none", "0 3 * * *"), sched("paused", "0 3 * * *", True)]},
            {"items": [backup("daily", 5), backup("daily", 0.7), backup("weekly", 6), backup("old", 4),
                       backup("failed", 0.5, "PartiallyFailed")]}, "k")
        self.assertEqual([x["state"] for x in got], ["ok", "ok", "late", "gap", "gap", "gap"])

    def test_policy_reports(self):
        got = ops.policy_lines({"items": [{"summary": {"fail": 2}}, {"summary": {"fail": 0}}, {"summary": {"fail": 1}}]}, "k")
        self.assertEqual((got[0]["state"], got[0]["count"]), ("late", 3))
        self.assertEqual(ops.policy_lines({"items": []}, "k")[0]["state"], "ok")


if __name__ == "__main__":
    unittest.main()
