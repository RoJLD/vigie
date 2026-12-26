"""The rules of extension_use.py, on invented transcripts."""

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

import extension_use as eu

NOW = dt.datetime(2026, 1, 31, 12, 0, tzinfo=dt.timezone.utc)


def call(day, tool, text="private words"):
    return json.dumps({"type": "assistant", "timestamp": f"{day}T10:00:00Z", "message": {"content": [
        {"type": "text", "text": text}, {"type": "tool_use", "id": "t1", "name": tool, "input": {"q": text}}]}},
        separators=(",", ":")) + "\n"


class Use(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.log = self.dir / "someone-private.jsonl"
        self.log.write_text(call("2026-01-30", "mcp__plugin_browser_browser__click") + call("2026-01-31", "mcp__plugin_browser_browser__open")
                            + call("2026-01-31", "Bash") + call("2025-11-01", "mcp__old__x"), encoding="utf-8")

    def pass_(self, budget=60.0):
        return eu.refresh(self.dir, str(self.dir / "*.jsonl"), 30, budget, NOW)

    def test_calls_are_counted_by_server_and_day_inside_the_window(self):
        got = self.pass_()
        self.assertEqual(got["days"], {"2026-01-30": {"plugin_browser_browser": 1}, "2026-01-31": {"plugin_browser_browser": 1}})
        self.assertEqual(eu.of(got, "plugin_browser"), {"calls": 2, "last": "2026-01-31", "complete": True})
        self.assertEqual(eu.of(got, "nothing"), {"calls": 0, "last": None, "complete": True})
        self.assertIsNone(eu.of(None, "x"))

    def test_the_next_pass_reads_only_what_was_added_and_leaves_a_half_line(self):
        self.pass_()
        with self.log.open("a", encoding="utf-8") as f:
            f.write(call("2026-01-31", "mcp__plugin_browser_browser__open") + '{"type":"assistant","timestamp":"2026-01')
        self.assertEqual(eu.of(self.pass_(), "browser")["calls"], 3)
        self.assertEqual(eu.of(self.pass_(), "browser")["calls"], 3)

    def test_a_pass_without_time_says_it_is_not_complete(self):
        got = self.pass_(budget=-1.0)
        self.assertFalse(got["complete"])
        self.assertTrue(self.pass_()["complete"])

    def test_no_word_and_no_file_name_is_kept(self):
        self.pass_()
        kept = (self.dir / eu.STATE).read_text(encoding="utf-8")
        self.assertNotIn("private", kept)


if __name__ == "__main__":
    unittest.main()
