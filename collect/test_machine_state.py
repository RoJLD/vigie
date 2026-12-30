"""The rules of machine_state.py, on invented samples and processes: no command is run."""

import datetime as dt
import json
import unittest

import machine_state as ms

NOW = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
T = NOW.timestamp()
ST = {**ms.DEFAULTS, "samples": "x-{date}.jsonl"}


def sample(minutes_ago, cpu, mem, owners=(), count=100):
    at = (NOW - dt.timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")
    return json.dumps({"at": at, "cpu": {"pct": cpu}, "memory": {"committed_pct": mem, "available_mb": 2000},
                       "processes": {"count": count, "owners": list(owners)}})


def proc(ppid, minutes_ago, cmd="", cpu=0.0, mb=10):
    return {"ppid": ppid, "start": T - minutes_ago * 60, "cpu": cpu, "ram": mb * 2**20, "cmd": cmd}


class Samples(unittest.TestCase):
    def test_the_window_in_order_and_a_line_cut_short_skipped(self):
        lines = [sample(5, 50, 60), sample(26 * 60, 99, 99), '{"at": "2026-01', "", sample(65, 90, 95)]
        got = ms.samples_of(lines, NOW - dt.timedelta(hours=24))
        self.assertEqual([s["cpu"] for s in got], [90, 50])

    def test_the_history_by_hour_and_the_share_of_busy_time(self):
        got = ms.samples_of([sample(65, 90, 95, count=300), sample(10, 40, 60), sample(5, 60, 70)], NOW - dt.timedelta(hours=24))
        h = ms.history_of(got, NOW, ST)
        self.assertEqual(len(h["hours"]), 24)
        self.assertEqual((h["hours"][-1]["cpu"], h["hours"][-1]["mem"], h["hours"][-2]["cpu"], h["hours"][0]["cpu"]), (50, 70, 90, None))
        self.assertEqual((h["mem_max"], h["processes_max"], h["cpu_high_pct"], h["mem_high_pct"]), (95, 300, 33, 33))
        self.assertIsNone(ms.history_of([], NOW, ST))

    def test_families_are_put_together_without_any_session_id(self):
        owners = [{"kind": "session", "session": "secret-1", "count": 3, "cpu_pct": 1.0, "rss_mb": 300},
                  {"kind": "session", "session": "secret-2", "count": 2, "cpu_pct": 0.5, "rss_mb": 200},
                  {"kind": "other", "name": "chrome.exe", "count": 9, "cpu_pct": 4.0, "rss_mb": 900}]
        got = ms.families_of(owners, 8)
        self.assertEqual([(f["name"], f["count"], f["ram_mb"]) for f in got], [("chrome.exe", 9, 900), ("Sessions d'agents", 5, 500)])
        self.assertNotIn("secret", json.dumps(got))
        self.assertEqual(len(ms.families_of(owners, 1)), 1)

    def test_an_old_sample_does_not_speak_for_now(self):
        old = ms.samples_of([sample(40, 50, 60)], NOW - dt.timedelta(hours=24))
        self.assertIsNone(ms.now_of(old, NOW, ST))
        self.assertIn("trop vieux", ms.reading(old, [], ST, NOW)["errors"][0])


class Runs(unittest.TestCase):
    def states(self, first, second, **kw):
        return {r["pid"]: r["state"] for r in ms.runs_of(first, second, T, ST, **kw)}

    def test_working_stuck_and_alone(self):
        table = {1: proc(0, 900, "shell"), 10: proc(1, 5, "python -m unittest"), 20: proc(1, 300, "python -m pytest"),
                 30: proc(999, 300, "node --test a.mjs")}
        later = {p: dict(r) for p, r in table.items()}
        self.assertEqual(self.states(table, later), {30: "alone", 20: "stuck", 10: "working"})
        later[20]["cpu"] = 2.0
        self.assertEqual(self.states(table, later)[20], "working")

    def test_the_processor_used_by_a_child_counts_for_its_run(self):
        table = {1: proc(0, 900), 20: proc(1, 300, "python -m pytest"), 21: proc(20, 200, "worker")}
        later = {**table, 21: proc(20, 200, "worker", cpu=1.0)}
        got = ms.runs_of(table, later, T, ST)
        self.assertEqual([(r["pid"], r["state"], r["processes"], r["ram_mb"]) for r in got], [(20, "working", 2, 20)])

    def test_a_freed_id_given_to_a_younger_program_is_no_parent(self):
        table = {7: proc(0, 10, "another program"), 30: proc(7, 300, "python -m pytest")}
        self.assertEqual(self.states(table, table), {30: "alone"})

    def test_a_run_inside_another_is_part_of_it(self):
        table = {1: proc(0, 900), 20: proc(1, 5, "python -m pytest"), 21: proc(20, 4, "node --test a.mjs"),
                 22: proc(21, 4, "browser --headless=new")}
        self.assertEqual(self.states(table, table), {20: "working"})

    def test_a_browser_without_a_window_is_said_only_once_it_is_alone(self):
        table = {1: proc(0, 900, "an app"), 40: proc(1, 300, "browser --headless=new"), 41: proc(999, 300, "browser --headless=new"),
                 42: proc(41, 300, "browser --headless=new --type=renderer")}
        got = ms.runs_of(table, table, T, ST)
        self.assertEqual([(r["pid"], r["state"], r["processes"]) for r in got], [(41, "alone", 2)])

    def test_a_shell_that_holds_the_words_is_not_the_run(self):
        words = ' -c "sleep 900; python -m pytest"'
        table = {1: proc(999, 300, '"C:\\Tools\\Git\\bin\\bash.exe"' + words), 2: proc(1, 300, "/bin/sh" + words),
                 3: proc(2, 5, "python -m pytest")}
        self.assertEqual(self.states(table, table), {3: "working"})

    def test_the_collector_does_not_find_itself(self):
        table = {1: proc(0, 900), 50: proc(1, 1, "python -m unittest"), 51: proc(50, 1, "powershell --headless")}
        self.assertEqual(self.states(table, table, own=50), {})

    def test_no_command_line_reaches_the_reading(self):
        table = {30: proc(999, 300, "python -m pytest /home/someone/private")}  # personal:allow, an invented name
        doc = ms.reading([], ms.runs_of(table, table, T, ST), ST, NOW, "laptop")
        self.assertNotIn("someone", json.dumps(doc))
        self.assertEqual(doc["counts"], {"alone": 1, "stuck": 0, "working": 0})


class Extensions(unittest.TestCase):
    ST = {**ST, "extensions": [{"label": "browser", "match": r"browser-mcp", "tool": "plugin_browser"}, {"label": "notes", "match": "notes-mcp", "tool": "notes"}]}
    TABLE = {1: proc(0, 900, "agent one"), 2: proc(0, 900, "agent two"), 10: proc(1, 800, "npx browser-mcp@latest"),
             11: proc(10, 799, "node /x/browser-mcp/cli.js", mb=50), 12: proc(11, 798, "helper", mb=5), 20: proc(2, 800, "npx browser-mcp@latest")}

    def test_a_copy_is_the_first_program_and_what_it_started_is_part_of_it(self):
        use = {"days": {"2026-01-09": {"plugin_browser_browser": 4}}, "complete": True}
        got = ms.extensions_of(self.TABLE, self.ST, use)
        self.assertEqual(got[0], {"name": "browser", "copies": 2, "processes": 4, "state": "used", "ram_mb": 75, "calls": 4, "last": "2026-01-09"})
        self.assertEqual((got[1]["copies"], got[1]["state"], got[1]["calls"]), (0, "unused", 0))

    def test_never_called_is_said_only_once_everything_was_read(self):
        states = [[e["state"] for e in ms.extensions_of(self.TABLE, self.ST, u)] for u in ({"days": {}, "complete": False}, None)]
        self.assertEqual(states, [["unknown"] * 2] * 2)


class Reads(unittest.TestCase):
    def test_what_was_not_read_is_said(self):
        doc = ms.reading([], None, {**ST, "samples": ""}, NOW)
        self.assertEqual(len(doc["errors"]), 2)
        self.assertIn("machine.samples", doc["errors"][0])
        self.assertIsNone(doc["runs"])

    def test_the_times_of_ps(self):
        self.assertEqual([ms.seconds_of(t) for t in ("01:02", "1:01:01", "2-00:00:01", "0:00.50")], [62, 3661, 172801, 0.5])

    def test_the_two_process_tables(self):
        got = ms.posix_table("  12   1    01:00  00:02  1024 python -m pytest a b\nnoise\n", 1000.0)
        self.assertEqual(got, {12: {"ppid": 1, "start": 940.0, "cpu": 2.0, "ram": 2**20, "cmd": "python -m pytest a b"}})
        got = ms.windows_table('[{"p":4,"u":0,"c":null,"r":null,"t":1.5,"s":10}]')
        self.assertEqual(got, {4: {"ppid": 0, "start": 10.0, "cpu": 1.5, "ram": 0, "cmd": ""}})
        self.assertEqual(ms.windows_table("not json"), {})


if __name__ == "__main__":
    unittest.main()
