"""The rules of run_all.py and schedule.py: which scripts a pass runs, one pass at a time, what a task runs."""

import os
import tempfile
import time
import unittest
from pathlib import Path

import run_all
import schedule


class Steps(unittest.TestCase):
    def names(self, mode, out):
        return [s[0] for s in run_all.steps_of(mode, Path(out), time.time())]

    def test_fast_leaves_the_slow_ones_and_full_runs_them(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertNotIn("security_posture.py", self.names("fast", d))
            self.assertEqual(self.names("full", d)[-3:], ["runner_load.py", "security_posture.py", "tower.py"])
            self.assertLess(self.names("full", d).index("tower.py"), self.names("full", d).index("sessions.py"))

    def test_auto_reads_the_three_costly_ones_only_when_one_is_old_or_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.names("auto", d)[0], "coverage.py")            # missing: a whole pass
            self.assertIn("security_posture.py", self.names("auto", d))
            for name in run_all.SLOW_READINGS:
                (Path(d) / name).write_text("{}", encoding="utf-8")
            hourly = self.names("auto", d)                                      # fresh: the light pass
            self.assertEqual(hourly[0], "tower.py")
            self.assertTrue({"coverage.py", "runner_load.py", "security_posture.py"}.isdisjoint(hourly))
            self.assertIn("inventory_state.py", hourly)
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
        self.assertTrue(run_all.lock_is_dead("41 x", 13 * hours, lambda pid: True))      # nothing lives that long
        self.assertFalse(run_all.lock_is_dead("41 x", 1 * hours, lambda pid: None))      # cannot ask: its age
        self.assertTrue(run_all.lock_is_dead("41 x", 3 * hours, lambda pid: None))
        self.assertTrue(run_all.lock_is_dead("", 3 * hours, lambda pid: True))           # no id in the file: its age
        self.assertEqual((run_all.alive(os.getpid()), run_all.alive(0)), (True, False))

    def test_the_status_is_written_whole(self):
        with tempfile.TemporaryDirectory() as d:
            run_all.write_status(Path(d), {"started": "x", "failed": ["tower.py"]})
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["collect.json"])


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
        run = schedule.command("C:/py/python.exe", Path("C:/app/collect/run_all.py"))
        self.assertTrue(run.startswith("conhost.exe --headless ") and run.endswith(" --auto"))
        args = schedule.create_args("T", 2, run)
        self.assertEqual(args[:8], ["schtasks", "/Create", "/TN", "T", "/SC", "HOURLY", "/MO", "2"])
        self.assertEqual(args[-2:], [run, "/F"])

    def test_the_crontab_line(self):
        self.assertTrue(schedule.cron_line(1, "python3", Path("/a/run_all.py")).startswith("7 * * * * "))
        self.assertIn(" */3 * * * ", schedule.cron_line(3, "python3", Path("/a/run_all.py")))


if __name__ == "__main__":
    unittest.main()
