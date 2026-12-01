import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import TempState, israel, item, upload

from trial_reels import alerts, catalog, config, meta, monitor, selection, state, store


class Targets(unittest.TestCase):
    def test_cumulative(self):
        self.assertEqual(selection.target_for(israel(2026, 12, 2, 9, 59)), 0)
        self.assertEqual(selection.target_for(israel(2026, 12, 2, 10, 0)), 3)
        self.assertEqual(selection.target_for(israel(2026, 12, 2, 13, 59)), 3)
        self.assertEqual(selection.target_for(israel(2026, 12, 2, 14, 5)), 5)
        self.assertEqual(selection.target_for(israel(2026, 12, 2, 23, 0)), 7)
        # works from UTC too (summer +3): 07:03 UTC = 10:03 local
        self.assertEqual(selection.target_for(datetime(2026, 7, 1, 7, 3, tzinfo=timezone.utc)), 3)

    def test_missed_run_is_made_up_and_rerun_adds_nothing(self):
        cat = {"items": {f"r{i}": item(f"R{i}", views=i) for i in range(20)}}
        st = {"uploads": {}, "excluded": []}
        # 10:00 run missed; at 14:05 the run must catch up to 5
        self.assertEqual(len(selection.due_now(cat, st, israel(2026, 12, 2, 14, 5))), 5)
        for i in range(5):
            st["uploads"][f"r{19 - i}"] = [upload("2026-12-02")]
        # a second run (e.g. the guard re-running the agent) adds nothing
        self.assertEqual(selection.due_now(cat, st, israel(2026, 12, 2, 14, 30)), [])


class Eligibility(unittest.TestCase):
    def setUp(self):
        self.cat = {"items": {
            "a": item("A", views=10), "b": item("B", views=900), "c": item("C", views=500),
            "d": item("D", views=50), "e": item("E", views=5),
            "new": item("NEW", posted="2026-11-28T09:00:00+00:00", views=99999),
        }}
        self.st = {"uploads": {
            "a": [upload("2026-11-01"), upload("2026-11-10", 2), upload("2026-11-20", 3)],  # done
            "c": [upload("2026-11-27")],      # 5 days ago -> inside window
            "d": [upload("2026-11-25")],      # 7 days ago -> ok, round 2
        }, "excluded": ["E"]}

    def test_rules(self):
        now = israel(2026, 12, 2, 10, 5)
        got = [c.key for c in selection.eligible(self.cat, self.st, now)]
        # excluded E (by code, case-insensitive), finished A, C in window, NEW within 7d of feed post
        self.assertEqual(got, ["b", "d"])  # round 1 before round 2, then views

    def test_feed_post_counts_for_window(self):
        later = israel(2026, 12, 5, 10, 5)  # 7 days after the 28.11 feed post
        keys = [c.key for c in selection.eligible(self.cat, self.st, later)]
        self.assertEqual(keys[0], "new")    # round 1, highest views
        c = selection.eligible(self.cat, self.st, later)[0]
        self.assertEqual(c.round_no, 1)     # the feed post itself is not a round

    def test_once_per_day(self):
        self.st["uploads"]["b"] = [upload("2026-12-02")]
        keys = [c.key for c in selection.eligible(self.cat, self.st, israel(2026, 12, 2, 18, 5))]
        self.assertNotIn("b", keys)


class StateIO(unittest.TestCase):
    def test_empty_or_missing_state_fails_loudly(self):
        with TempState():
            with self.assertRaises(store.StateError):
                state.load_state()
            (config.STATE_DIR / "state.json").write_text("")
            with self.assertRaises(store.StateError):
                state.load_state()
            (config.STATE_DIR / "state.json").write_text("{}")
            with self.assertRaises(store.StateError):
                state.load_state()
            (config.STATE_DIR / "catalog.json").write_text('{"items": {}}')
            with self.assertRaises(store.StateError):
                state.load_catalog()

    def test_history_follows_code_not_position(self):
        with TempState():
            st = {"initialized_at": "x", "uploads": {}, "excluded": []}
            state.record_upload(st, state.key("DAbC12"), now=israel(2026, 12, 2), round_no=1,
                                media_id="1", container_id="2")
            state.save_state(st, "t")
            # catalog re-ordered / grown: keys unchanged
            cat = {"items": {"zzz": item("ZZZ"), "dabc12": item("DAbC12"), "aaa": item("AAA")}}
            st2 = state.load_state()
            self.assertEqual(len(st2["uploads"]["dabc12"]), 1)
            elig = {c.key: c.round_no for c in selection.eligible(cat, st2, israel(2026, 12, 20))}
            self.assertEqual(elig["dabc12"], 2)


class Lock(unittest.TestCase):
    def test_lock(self):
        with TempState():
            t = store.acquire_lock("agent")
            self.assertTrue(t)
            self.assertIsNone(store.acquire_lock("agent"))          # second run blocked
            self.assertTrue(store.lock_status()[0])
            store.release_lock(t)
            self.assertFalse(store.lock_status()[0])

    def test_stale_lock_expires(self):
        with TempState():
            old = datetime.now(timezone.utc) - timedelta(hours=10)
            (config.STATE_DIR / "lock.json").write_text(json.dumps(
                {"owner": "agent", "token": "x", "acquired": old.isoformat(),
                 "expires": (old + timedelta(hours=3)).isoformat()}))
            self.assertTrue(store.acquire_lock("agent"))


class Intake(unittest.TestCase):
    def media(self, sc, ts="2026-12-01T09:00:00+0000", feed=True, typ="REELS", mid=None):
        return {"id": mid or f"id{sc}", "shortcode": sc, "media_type": "VIDEO", "media_product_type": typ,
                "timestamp": ts, "is_shared_to_feed": feed}

    def test_rules(self):
        cat = {"items": {"abc": item("ABC")}}
        st = {"uploads": {"abc": [{"date": "2026-11-20", "media_id": "own1", "shortcode": "TRIALX"}]}}
        feed = [self.media("aBc"),                 # same code, different case
                self.media("NEW1"),
                self.media("NEW1"),                # duplicate in scan
                self.media("TRIALX", feed=False),  # our trial reel
                self.media("X", mid="own1"),       # our own upload id
                self.media("POST", typ="FEED"),    # not a reel
                self.media("APPTRIAL", feed=False)]
        with mock.patch.object(meta, "iter_media", return_value=iter(feed)), \
             mock.patch.object(meta, "views", return_value=7):
            added = catalog.ingest_new({"page_token": "t", "ig_user_id": "u"}, cat, st)
        self.assertEqual(added, ["new1"])
        self.assertEqual(cat["items"]["new1"]["posted_at"], "2026-12-01T09:00:00+00:00")

    def test_empty_or_failed_scan_leaves_catalog(self):
        cat = {"items": {"abc": item("ABC")}}
        st = {"uploads": {}}
        with mock.patch.object(meta, "iter_media", return_value=iter([])):
            self.assertIsNone(catalog.ingest_new({}, cat, st))

        def boom(*a, **k):
            yield self.media("A1")
            raise meta.MetaError("page 2 failed")
        with mock.patch.object(meta, "iter_media", side_effect=boom):
            self.assertIsNone(catalog.ingest_new({}, cat, st))
        self.assertEqual(list(cat["items"]), ["abc"])


class Alerts(unittest.TestCase):
    def test_once_per_kind_per_day_and_fault_cancels_gap(self):
        with TempState():
            sent = []
            with mock.patch.object(alerts, "_deliver", side_effect=lambda t, b: sent.append(t)):
                now = israel(2026, 12, 2, 19, 40)
                self.assertTrue(alerts.send("fault", "x", now))
                self.assertFalse(alerts.send("fault", "y", now))
                self.assertFalse(alerts.send("gap", "z", now))     # fault already covers it
                self.assertTrue(alerts.send("feed", "w", now))
                self.assertTrue(alerts.send("gap", "z", israel(2026, 12, 3, 19, 40)))
            self.assertEqual(len(sent), 3)


class Monitor(unittest.TestCase):
    def test_slots_judged_only_after_install(self):
        a = {"name": "x", "workflow": "agent.yml", "slots": ["10:00", "14:00", "18:00"],
             "window_hours": 3, "installed": "2026-12-02T12:00:00+02:00"}
        now = israel(2026, 12, 2, 22, 0)
        slots = monitor.expected_slots(a, now)
        self.assertEqual([s.hour for s in slots], [14, 18])
        runs = [{"created_at": israel(2026, 12, 2, 14, 25), "conclusion": "success"}]
        self.assertEqual([s.hour for s in monitor.check_agent(a, runs, now)], [18])

    def test_every_scheduled_workflow_is_registered(self):
        self.assertEqual(monitor.unregistered(monitor.load_registry()), [])


if __name__ == "__main__":
    unittest.main()
