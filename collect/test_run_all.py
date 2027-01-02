"""The rules of run_all.py and schedule.py: which scripts a pass runs, one pass at a time, what a task runs."""

import datetime as dt
import json
import os
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import run_all
import schedule
import windowless


class Steps(unittest.TestCase):
    def names(self, mode, out):
        return [s[0] for s in run_all.steps_of(mode, Path(out), time.time())]

    def test_fast_leaves_the_slow_ones_and_full_runs_them(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn("security_posture.py", self.names("fast", d))
            self.assertEqual(self.names("full", d)[-4:], ["runner_load.py", "security_posture.py", "trends.py", "tower.py"])
            self.assertLess(self.names("full", d).index("tower.py"), self.names("full", d).index("sessions.py"))
            self.assertLess(self.names("full", d).index("tower.py"), self.names("full", d).index("departures.py"))

    def test_auto_reads_the_three_costly_ones_only_when_one_is_old_or_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.names("auto", d)[0], "coverage.py")            # missing: a whole pass
            self.assertIn("security_posture.py", self.names("auto", d))
            for name in run_all.SLOW_READINGS:
                (Path(d) / name).write_text("{}", encoding="utf-8")
            hourly = self.names("auto", d)                                      # fresh: the light pass
            self.assertEqual(hourly[0], "tower.py")
            # publications.json is missing here: alone, it starts no slow pass
            self.assertTrue({"coverage.py", "publications.py", "runner_load.py", "security_posture.py"}.isdisjoint(hourly))
            self.assertIn("publications.py", self.names("full", d))
            self.assertIn("inventory_state.py", hourly)
            self.assertIn("doors.py", hourly)
            old = time.time() - (run_all.SLOW_HOURS + 1) * 3600
            os.utime(Path(d) / "coverage.json", (old, old))
            again = self.names("auto", d)                                       # one is old: the three are read
            self.assertEqual((again[0], "runner_load.py" in again), ("coverage.py", True))
            self.assertIn("coverage.py", self.names("fast", d))


class Lock(unittest.TestCase):
    def test_one_pass_at_a_time_and_a_dead_pass_gives_way(self):
        with tempfile.TemporaryDirectory() as d:
            lock, now = Path(d) / "collect.lock", time.time()
            self.assertTrue(run_all.take_lock(lock, now))
            self.assertFalse(run_all.take_lock(lock, now))
            old = now - (run_all.LOCK_HOURS + 1) * 3600
            os.utime(lock, (old, old))
            self.assertFalse(run_all.take_lock(lock, now))      # three hours old, but its pass (this test) lives
            old = now - (run_all.LOCK_MAX_HOURS + 1) * 3600
            os.utime(lock, (old, old))
            self.assertTrue(run_all.take_lock(lock, now))

    def test_a_lock_holds_while_its_pass_lives(self):
        hours = 3600
        self.assertFalse(run_all.lock_is_dead("41 x", 5 * hours, lambda pid: True))      # slow, alive: it holds
        self.assertTrue(run_all.lock_is_dead("41 x", 60, lambda pid: False))             # its pass is gone
        self.assertTrue(run_all.lock_is_dead("41 x", (run_all.LOCK_MAX_HOURS + 1) * hours, lambda pid: True))      # nothing lives that long
        self.assertFalse(run_all.lock_is_dead("41 x", 1 * hours, lambda pid: None))      # cannot ask: its age
        self.assertTrue(run_all.lock_is_dead("41 x", 3 * hours, lambda pid: None))
        self.assertTrue(run_all.lock_is_dead("", 3 * hours, lambda pid: True))           # no id in the file: its age
        self.assertEqual((run_all.alive(os.getpid()), run_all.alive(0)), (True, False))

    def test_the_status_is_written_whole(self):
        with tempfile.TemporaryDirectory() as d:
            run_all.write_status(Path(d), {"started": "x", "failed": ["tower.py"]})
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["collect.json"])


class Limits(unittest.TestCase):
    def test_a_step_gives_its_code_and_one_that_hangs_is_stopped_with_what_it_started(self):
        self.assertEqual(run_all.run_step([sys.executable, "-c", "raise SystemExit(4)"], 60), (4, False))
        self.assertEqual(run_all.run_step(["no-such-program-here"], 60), (1, False))
        with tempfile.TemporaryDirectory() as d:
            pid = Path(d) / "pid"
            hang = ("import pathlib, subprocess, sys, time\n"
                    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                    "pathlib.Path(sys.argv[1]).write_text(str(p.pid))\ntime.sleep(120)")
            started = time.time()
            self.assertEqual(run_all.run_step([sys.executable, "-c", hang, str(pid)], 8), (1, True))
            self.assertLess(time.time() - started, 90)
            child = int(pid.read_text())
            for _ in range(50):
                if not run_all.alive(child):
                    break
                time.sleep(0.2)
            if os.name == "nt":                                 # elsewhere a dead child may wait for its reaper
                self.assertFalse(run_all.alive(child))

    def test_every_step_at_its_limit_ends_before_the_lock_dies(self):
        with tempfile.TemporaryDirectory() as d:
            steps = len(run_all.steps_of("full", Path(d), time.time()))
            self.assertLess(steps * run_all.STEP_MINUTES + 15, run_all.LOCK_MAX_HOURS * 60)

    def test_the_next_pass_says_where_the_last_one_was_cut_short(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            self.assertIsNone(run_all.cut_short(out))
            for status, want in (({"started": "a", "ended": None, "step": "tower.py"}, {"started": "a", "step": "tower.py"}),
                                 ({"started": "a", "ended": None}, {"started": "a", "step": None}),
                                 ({"started": "a", "ended": "b"}, None), ([], None)):
                (out / "collect.json").write_text(json.dumps(status), encoding="utf-8")
                self.assertEqual(run_all.cut_short(out), want, status)


class Elsewhere(unittest.TestCase):
    def test_the_command_of_another_tool_is_taken_only_as_a_list_of_words(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "c.json"
            for text, want in (('{"inventory": {"elsewhere": {"cmd": ["tool", "--write"], "cwd": "/x"}}}',
                                {"cmd": ["tool", "--write"], "cwd": "/x"}),
                               ('{"inventory": {"elsewhere": {"cmd": "tool --write"}}}', None),
                               ('{"inventory": {"elsewhere": {"cmd": []}}}', None),
                               ('{"inventory": {}}', None), ('{', None)):
                cfg.write_text(text, encoding="utf-8")
                self.assertEqual(run_all.units_elsewhere(cfg), want, text)
            self.assertIsNone(run_all.units_elsewhere(Path(d) / "absent.json"))

    def test_a_command_that_cannot_start_is_a_failure_not_a_crash(self):
        self.assertEqual(run_all.run_elsewhere({"cmd": ["no-such-program-here"], "cwd": None}), 1)


class Task(unittest.TestCase):
    def test_what_the_task_runs(self):
        xml = schedule.task_xml(2, "C:/R&D/pythonw.exe", Path("C:/app/collect/windowless.py"), "PC\\someone", dt.date(2026, 1, 2))
        said = {e.tag.split("}")[1]: e.text for e in ET.fromstring(xml.split("\n", 1)[1]).iter()}
        self.assertEqual(said["Command"], "C:/R&D/pythonw.exe")  # no conhost: it answers 0 whatever the pass answered
        self.assertEqual(said["Arguments"], f'"{Path("C:/app/collect/windowless.py")}"')
        self.assertEqual((said["Interval"], said["StartBoundary"], said["UserId"]), ("PT2H", "2026-01-02T00:07:00", "PC\\someone"))

    def test_a_missed_hour_is_made_up_for_one_pass_at_a_time_and_never_on_battery(self):
        xml = schedule.task_xml(1, "p", Path("w"), "u", dt.date(2026, 1, 2))
        self.assertTrue(schedule.catches_up(xml))
        self.assertFalse(schedule.catches_up("<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy></Settings>"))
        for said in ("<MultipleInstancesPolicy>IgnoreNew<", "<DisallowStartIfOnBatteries>true<", "<StopIfGoingOnBatteries>true<"):
            self.assertIn(said, xml)

    def test_the_two_pythons(self):
        self.assertEqual(Path(schedule.windowless_python("py/python.exe")), Path("py/pythonw.exe"))
        self.assertEqual(Path(windowless.console_python("py/pythonw.exe")), Path("py/python.exe"))
        self.assertEqual(windowless.console_python("python3"), "python3")

    def test_the_launcher_gives_the_exit_code_and_keeps_what_was_printed(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "data" / "collect.log"
            code = windowless.run([sys.executable, "-c", "import sys; print('why'); sys.exit(3)"], log)
            self.assertEqual((code, log.read_text(encoding="utf-8").strip()), (3, "why"))

    def wait(self, sleeps):
        """How many steps settle() took, when the computer sleeps that long during the steps named."""
        at = {"now": 1000.0, "steps": 0}

        def step(seconds):
            at["now"] += seconds + sleeps.get(at["steps"], 0)
            at["steps"] += 1
        windowless.settle(lambda: at["now"], step)
        return at["steps"]

    def test_a_pass_waits_for_two_minutes_awake_in_a_row(self):
        self.assertEqual(self.wait({}), 12)
        self.assertEqual(self.wait({3: 20}), 12)                 # a busy computer, not a sleep
        self.assertEqual(self.wait({5: 3600}), 6 + 12)           # it slept an hour: the two minutes start again

    def test_a_pass_is_not_done_again_right_after_a_whole_one(self):
        now = dt.datetime(2026, 1, 2, 12, 0, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "collect.json"

            def done(minutes, **more):
                started = (now - dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")
                f.write_text(json.dumps({"started": started, "ended": "x", "mode": "auto", **more}), encoding="utf-8")
                return windowless.just_done(f, now.timestamp())
            self.assertFalse(windowless.just_done(f, now.timestamp()))   # no pass yet
            self.assertTrue(done(5))
            self.assertFalse(done(60))                           # the hour before: the usual case
            self.assertFalse(done(-5))                           # a clock set back
            self.assertFalse(done(5, ended=None))                # cut short: still to be done
            self.assertFalse(done(5, mode="fast"))
            f.write_text("[]", encoding="utf-8")
            self.assertFalse(windowless.just_done(f, now.timestamp()))

    def test_the_launcher_waits_first_then_runs_or_says_why_not(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "collect").mkdir()
            (Path(d) / "data").mkdir()
            log = Path(d) / "data" / "collect.log"
            log.write_text("the last pass\n", encoding="utf-8")
            did = []
            with mock.patch.object(windowless, "__file__", str(Path(d) / "collect" / "windowless.py")), \
                    mock.patch.object(windowless, "settle", lambda: did.append("wait")), \
                    mock.patch.object(windowless, "run", lambda *a: did.append("run") or 1):
                with mock.patch.object(windowless, "just_done", lambda *a: False):
                    self.assertEqual((windowless.main(), did), (1, ["wait", "run"]))
                with mock.patch.object(windowless, "just_done", lambda *a: True):
                    self.assertEqual((windowless.main(), did), (0, ["wait", "run", "wait"]))
            said = log.read_text(encoding="utf-8")
            self.assertTrue(said.startswith("the last pass\n") and "not done again" in said)

    def test_the_crontab_line(self):
        self.assertTrue(schedule.cron_line(1, "python3", Path("/a/run_all.py")).startswith("7 * * * * "))
        self.assertIn(" */3 * * * ", schedule.cron_line(3, "python3", Path("/a/run_all.py")))


if __name__ == "__main__":
    unittest.main()
