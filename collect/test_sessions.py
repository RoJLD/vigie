"""The rules of sessions.py, on invented sessions: no engine is asked."""

import datetime as dt
import sys
import unittest

import sessions

NOW = dt.datetime(2026, 1, 10, 12, 0, tzinfo=dt.timezone.utc)
ST = sessions.DEFAULTS


def raw(title="t", state="running", quiet=5, prs=(), items=(), blocked=False, **kw):
    active = int((NOW.timestamp() - quiet * 60) * 1000) if quiet is not None else 0
    return {"title": title, "state": state, "active": active, "role": "solo", "ctx_pct": 40,
            "report": {"blocked": blocked, "items": list(items),
                       "prs": [{"repo": r, "number": n, "url": f"https://example.org/{r}/pull/{n}"} for r, n in prs]},
            **kw}


def shaped(*rows):
    return [sessions.shape(r, ST["live_minutes"], NOW) for r in rows]


class Live(unittest.TestCase):
    def test_a_session_is_live_while_it_moves(self):
        got = shaped(raw(quiet=5), raw(state="idle", quiet=120), raw(state="idle", quiet=400),
                     raw(state="stale", quiet=10), raw(state="ended", quiet=1), raw(quiet=None))
        self.assertEqual([s["live"] for s in got], [True, True, False, False, False, False])
        self.assertEqual((got[0]["quiet_min"], got[5]["quiet_min"]), (5, None))

    def test_a_state_this_version_does_not_know_is_not_live(self):
        self.assertEqual(shaped(raw(state="dreaming"))[0]["state"], "ended")

    def test_what_it_keeps(self):
        s = shaped(raw("Fix the door", prs=[("me/app", 3), ("me/lib", 1)], items=["wi-door"], blocked=True))[0]
        self.assertEqual((s["title"], s["repos"], s["items"], s["blocked"]),
                         ("Fix the door", ["me/app", "me/lib"], ["wi-door"], True))


class Repos(unittest.TestCase):
    def test_a_pile_up_is_more_live_sessions_than_the_ceiling(self):
        rows = shaped(raw("a", prs=[("me/app", 1), ("me/app", 2)]), raw("b", prs=[("me/app", 3)]),
                      raw("c", prs=[("me/lib", 4)]), raw("old", state="stale", prs=[("me/app", 9)]))
        got = sessions.per_repo(rows, 1)
        self.assertEqual([(r["repo"], r["n"], r["prs"], r["over"]) for r in got],
                         [("me/app", 2, 3, True), ("me/lib", 1, 1, False)])

    def test_what_two_sessions_hold_at_once(self):
        rows = shaped(raw("a", prs=[("me/app", 1)], items=["wi-x"]), raw("b", prs=[("me/app", 1)], items=["wi-y"]),
                      raw("c", items=["wi-x"]), raw("gone", state="ended", items=["wi-y"]))
        self.assertEqual(sessions.shared(rows), [{"kind": "item", "what": "wi-x", "sessions": ["a", "c"]},
                                                 {"kind": "pr", "what": "me/app#1", "sessions": ["a", "b"]}])


    def test_a_merged_pull_request_no_longer_crowds_its_repository(self):
        still = {("me/app", 1)}
        rows = [sessions.shape(r, ST["live_minutes"], NOW, still)
                for r in (raw("a", prs=[("Me/App", 1), ("me/app", 2)]), raw("b", prs=[("me/app", 2)]))]
        self.assertEqual([p["open"] for p in rows[0]["prs"]], [True, False])
        self.assertEqual((rows[0]["repos"], rows[1]["repos"]), (["Me/App"], []))
        self.assertEqual([(r["repo"], r["n"], r["prs"]) for r in sessions.per_repo(rows, 3)], [("Me/App", 1, 1)])
        self.assertEqual(sessions.shared(rows), [])
        self.assertIsNone(shaped(raw(prs=[("me/app", 1)]))[0]["prs"][0]["open"])


    def test_without_a_ceiling_nothing_is_over(self):
        rows = shaped(*[raw(str(i), prs=[("me/app", i)]) for i in range(9)])
        self.assertEqual([(r["n"], r["over"]) for r in sessions.per_repo(rows, sessions.DEFAULTS["per_repo"])],
                         [(9, False)])


class Queue(unittest.TestCase):
    def test_the_entries_are_counted_never_kept(self):
        q = sessions.queue_of([
            {"project": "p", "entries": [{"id": "1", "title": "Sign it", "band": "later"}, {"id": "2", "title": "Answer it"}]},
            {"project": "q", "entries": [{"id": "3", "title": "Allow it"}, "not an entry"]},
            {"project": "empty", "entries": None}])
        self.assertEqual(q["total"], 3)
        self.assertEqual(set(q), {"total", "refusals"})
        self.assertNotIn("Sign it", str(q))

    def test_the_refusals_of_the_guards_are_kept_with_their_window(self):
        q = sessions.queue_of([{"project": "p", "days": 28, "guard_refusals": 4, "entries": []},
                               {"project": "q", "days": 28, "guard_refusals": 9, "entries": []},
                               {"project": "r", "guard_refusals": 0, "entries": []}])
        self.assertEqual(q["refusals"], {"total": 13, "days": 28, "by": [{"project": "q", "n": 9}, {"project": "p", "n": 4}]})


class Lots(unittest.TestCase):
    ANSWER = [{"repo": "o/calm", "read": True, "whole": {"name": "whole", "cap": 3, "lots": 2, "pulls": [1, 2], "over": 0},
               "zones": []},
              {"repo": "o/busy", "read": True, "whole": {"name": "whole", "cap": None, "lots": 9, "pulls": [], "over": 0},
               "zones": [{"name": "entry", "cap": 1, "lots": 4, "pulls": [5, 6, 7, 8], "over": 3}]},
              {"repo": "o/dark", "read": False, "whole": {"cap": 2, "lots": 0, "pulls": []}, "zones": []}]

    def test_over_is_counted_here_from_the_lots_and_the_ceiling(self):
        doc = sessions.lots_of([{"repo": "o/a", "read": True, "whole": {"cap": 2, "lots": 5, "over": 0}, "zones": []}])
        self.assertEqual((doc["repos"][0]["rows"][0]["over"], doc["repos"][0]["over"]), (3, 3))

    def test_a_repository_without_a_ceiling_is_never_over_and_the_most_over_comes_first(self):
        doc = sessions.lots_of(self.ANSWER)
        self.assertEqual([r["repo"] for r in doc["repos"]], ["o/busy", "o/dark", "o/calm"])
        busy = doc["repos"][0]
        self.assertEqual([(x["name"], x["cap"], x["lots"], x["over"]) for x in busy["rows"]],
                         [("", None, 9, 0), ("entry", 1, 4, 3)])
        self.assertEqual([x["cap_state"] for x in busy["rows"]], ["none", "set"])

    def test_a_repository_that_was_not_read_is_unknown_never_under(self):
        dark = [r for r in sessions.lots_of(self.ANSWER)["repos"] if r["repo"] == "o/dark"][0]
        self.assertEqual((dark["read"], dark["rows"], dark["over"]), (False, [], 0))

    def test_no_command_is_unset_and_a_bad_answer_is_unread_and_said(self):
        self.assertEqual(sessions.lots_of(sessions.NOT_ASKED)["state"], "unset")
        for bad in (None, {"repo": "o/a"}, "text"):
            self.assertEqual(sessions.lots_of(bad)["state"], "unread", bad)
        self.assertEqual(sessions.reading([], [], ST, NOW)["lots"]["state"], "unset")
        doc = sessions.reading([], [], ST, NOW, raw_lots=None)
        self.assertEqual((doc["lots"]["state"], len(doc["errors"])), ("unread", 1))

    def test_what_is_not_a_count_is_dropped(self):
        doc = sessions.lots_of([{"repo": "o/a", "read": True, "whole": {"cap": "3", "lots": 2, "pulls": ["x", 4, True]},
                                 "zones": [{"name": "z", "cap": 1, "lots": -1}, "noise", {"name": "y", "lots": True}]},
                                {"repo": 7, "read": True}, "noise"])
        self.assertEqual(doc["repos"], [{"repo": "o/a", "read": True, "over": 0,
                                         "rows": [{"name": "", "cap": None, "cap_state": "unread", "lots": 2, "over": 0,
                                                   "pulls": [4]}]}])

    def test_a_ceiling_that_cannot_be_read_is_unknown_never_no_ceiling(self):
        rows = sessions.lots_of([{"repo": "o/a", "read": True, "whole": {"cap": "3", "lots": 9}, "zones": [
            {"name": "none", "lots": 9}, {"name": "null", "cap": None, "lots": 9}, {"name": "set", "cap": 3, "lots": 9},
            {"name": "bool", "cap": True, "lots": 9}, {"name": "neg", "cap": -1, "lots": 9}]}])["repos"][0]["rows"]
        self.assertEqual([(x["name"], x["cap_state"], x["cap"], x["over"]) for x in rows],
                         [("", "unread", None, 0), ("none", "none", None, 0), ("null", "none", None, 0),
                          ("set", "set", 3, 6), ("bool", "unread", None, 0), ("neg", "unread", None, 0)])

    def test_an_answer_of_an_odd_shape_loses_the_lots_never_the_sessions(self):
        odd = [{"repo": "o/a", "read": True, "whole": {"cap": 1, "lots": 2}, "zones": 3},
               {"repo": "o/b", "read": True, "whole": {"cap": 1}, "zones": []}]
        self.assertEqual([(r["repo"], r["read"]) for r in sessions.lots_of(odd)["repos"]], [("o/a", False), ("o/b", False)])

        class Wild(list):
            def __iter__(self):
                raise TypeError("a shape nobody foresaw")
        doc = sessions.reading([raw("a")], [], ST, NOW, raw_lots=Wild([1]))
        self.assertEqual((doc["lots"]["state"], [s["title"] for s in doc["sessions"]], doc["errors"]),
                         ("unread", ["a"], [sessions.LOTS_UNREAD]))

    def test_a_folder_that_is_no_text_runs_nothing(self):
        for cwd in (3, ["x"], "", {"a": 1}):
            self.assertIsNone(sessions.ask_lots({"cmd": [sys.executable, "-c", "print('[1]')"], "cwd": cwd}, 30), cwd)
        self.assertEqual(sessions.ask_lots({"cmd": [sys.executable, "-c", "print('[1]')"]}, "soon"), [1])

    def test_the_command_is_a_list_of_words_or_nothing_is_run(self):
        self.assertIs(sessions.ask_lots(None, 5), sessions.NOT_ASKED)
        for bad in ("python x.py", {"cmd": "python x.py"}, {"cmd": []}, {"cmd": ["python", 3]}):
            self.assertIsNone(sessions.ask_lots(bad, 5), bad)
        self.assertEqual(sessions.ask_lots({"cmd": [sys.executable, "-c", "print('[1]')"]}, 30), [1])
        self.assertIsNone(sessions.ask_lots({"cmd": [sys.executable, "-c", "print('not json')"]}, 30))
        self.assertIsNone(sessions.ask_lots({"cmd": [sys.executable, "-c", "raise SystemExit(3)"]}, 30))


class Reading(unittest.TestCase):
    def test_an_answer_that_did_not_come_is_said(self):
        doc = sessions.reading(None, None, ST, NOW)
        self.assertEqual((doc["sessions"], doc["queue"], len(doc["errors"])), (None, None, 2))

    def test_ended_sessions_are_counted_not_listed(self):
        doc = sessions.reading([raw("a"), raw("b", state="ended"), raw("c", blocked=True)], [], ST, NOW)
        self.assertEqual([s["title"] for s in doc["sessions"]], ["a", "c"])
        self.assertEqual((doc["counts"]["live"], doc["counts"]["ended"], doc["counts"]["blocked"]), (2, 1, 1))
        self.assertEqual(doc["queue"]["total"], 0)


if __name__ == "__main__":
    unittest.main()
