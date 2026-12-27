"""The rules of sessions.py, on invented sessions: no engine is asked."""

import datetime as dt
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
