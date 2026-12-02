import hashlib
import json
import shutil
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from helpers import TempState, item, make_video, upload

from trial_reels import agent, alerts, config, guard, meta, state, storage, store, video


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Variants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(__import__("tempfile").mkdtemp())
        cls.small = make_video(cls.tmp / "small.mp4", 360, 640)
        cls.full = make_video(cls.tmp / "full.mp4", 1080, 1920, seconds=3)
        cls.mid = make_video(cls.tmp / "mid.mp4", 720, 1280, seconds=3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_round1_full_res_is_the_original_file(self):
        r = video.build_variant(self.full, 1, self.tmp / "o1.mp4")
        self.assertFalse(r["reencoded"])
        self.assertEqual(sha(self.full), sha(self.tmp / "o1.mp4"))

    def test_small_file_is_upscaled_every_round(self):
        for rnd, trim in ((1, 0.0), (2, 0.5), (3, 1.0)):
            r = video.build_variant(self.small, rnd, self.tmp / f"s{rnd}.mp4")
            self.assertTrue(r["upscaled"])
            o = r["output"]
            self.assertEqual((o["width"], o["height"]), (1080, 1920))
            self.assertAlmostEqual(o["duration"], r["source"]["duration"] - trim, delta=0.15)

    def test_decision_comes_from_the_file_not_metadata(self):
        # 720x1280 file: whatever the API claimed, the probe says upscale
        r = video.build_variant(self.mid, 2, self.tmp / "m2.mp4")
        self.assertEqual((r["source"]["width"], r["source"]["height"]), (720, 1280))
        self.assertTrue(r["upscaled"])

    def test_every_round_has_a_different_opening(self):
        outs = [video.build_variant(self.full, n, self.tmp / f"f{n}.mp4") for n in (1, 2, 3)]
        hashes = {sha(self.tmp / f"f{n}.mp4") for n in (1, 2, 3)}
        self.assertEqual(len(hashes), 3)
        self.assertEqual(outs[2]["zoom"], 1.03)

    def test_speed_never_changes(self):
        # duration only drops by the trim; nothing is sped up
        r = video.build_variant(self.full, 3, self.tmp / "sp.mp4")
        self.assertAlmostEqual(r["source"]["duration"] - r["output"]["duration"], 1.0, delta=0.15)

    def test_snapshot_for_eye_check(self):
        video.build_variant(self.small, 3, self.tmp / "eye.mp4")
        video.snapshot(self.small, Path("/tmp/eye-before.png"))
        video.snapshot(self.tmp / "eye.mp4", Path("/tmp/eye-after.png"))
        self.assertTrue(Path("/tmp/eye-after.png").exists())


class FakeMeta:
    def __init__(self, feed_flags=None):
        self.created, self.published = [], []
        self.feed_flags = feed_flags or {}
        self.n = 0

    def create_container(self, tok, url, caption, **k):
        self.n += 1
        self.created.append(url)
        return f"c{self.n}"

    def publish(self, tok, cid):
        self.published.append(cid)
        return f"m{cid}"

    def trial_check(self, tok, mid):
        return {"id": mid, "shortcode": f"T{mid}", "permalink": f"https://ig/{mid}",
                "is_shared_to_feed": self.feed_flags.get(mid, False)}


class AgentFlow(unittest.TestCase):
    def run_agent(self, now, fake, src_video, url=None):
        with mock.patch.dict("os.environ", {"TR_NOW": now.isoformat(),
                                            "TR_LOCK_TOKEN_FILE": str(config.WORK_DIR / "lt")}), \
             mock.patch.object(agent, "LOCK_TOKEN_FILE", config.WORK_DIR / "lt"), \
             mock.patch.object(meta, "load_token", return_value={"page_token": "t", "ig_user_id": "u"}), \
             mock.patch.object(meta, "publishing_quota", return_value=0), \
             mock.patch.object(meta, "fresh_media_url", side_effect=url or (lambda t, m: f"https://cdn/{m}")), \
             mock.patch.object(video, "download", side_effect=lambda u, d: Path(shutil.copyfile(src_video, d))), \
             mock.patch.object(agent.catalog_mod, "ingest_new", return_value=[]), \
             mock.patch.object(storage, "verify_public", return_value=(True, (200, 1, "video/mp4"))), \
             mock.patch.object(config, "PUBLIC_BASE_URL", "https://x.github.io/r"), \
             mock.patch.object(meta, "create_container", fake.create_container), \
             mock.patch.object(meta, "publish", fake.publish), \
             mock.patch.object(meta, "trial_check", fake.trial_check), \
             mock.patch.object(agent.time, "sleep"):
            rc1 = agent.prepare()
            rc2 = agent.publish()
            rc3 = agent.release()
        return rc1, rc2, rc3

    def test_full_day(self):
        with TempState() as root:
            src = make_video(root / "src.mp4", 360, 640, seconds=3)
            cat = {"items": {f"r{i}": item(f"R{i}", views=i * 10) for i in range(10)}}
            st = {"initialized_at": "x", "uploads": {}, "excluded": []}
            state.save_catalog(cat, "c")
            state.save_state(st, "s")
            fake = FakeMeta()
            tz = config.TZ
            for h, expect_total in ((10, 3), (10, 3), (14, 5), (18, 7), (18, 7)):
                rc = self.run_agent(datetime(2026, 12, 2, h, 4, tzinfo=tz), fake, src)
                self.assertEqual(rc, (0, 0, 0))
                st = state.load_state()
                self.assertEqual(state.uploads_today(st, datetime(2026, 12, 2, h, 4, tzinfo=tz)), expect_total)
            # strongest first, each once, all verified trial, lock released
            ups = st["uploads"]
            self.assertEqual(sorted(ups), sorted(f"r{i}" for i in range(3, 10)))
            self.assertTrue(all(u[0]["trial_verified"] for u in ups.values()))
            self.assertFalse(store.lock_status()[0])
            self.assertEqual(len(fake.published), 7)
            # next day nobody from yesterday comes back; the remaining 3 go
            self.run_agent(datetime(2026, 12, 3, 18, 4, tzinfo=tz), fake, src)
            st = state.load_state()
            self.assertEqual(state.uploads_today(st, datetime(2026, 12, 3, 18, 4, tzinfo=tz)), 3)

    def test_busy_lock_means_quiet_success(self):
        with TempState() as root:
            state.save_catalog({"items": {"a": item("A")}}, "c")
            state.save_state({"initialized_at": "x", "uploads": {}, "excluded": []}, "s")
            other = store.acquire_lock("agent")
            self.assertTrue(other)
            config.WORK_DIR.mkdir(parents=True, exist_ok=True)
            with mock.patch.object(agent, "LOCK_TOKEN_FILE", config.WORK_DIR / "lt"):
                self.assertEqual(agent.prepare(), 0)
            self.assertTrue(store.lock_status()[0])   # not stolen

    def test_feed_leak_alerts_and_fails(self):
        with TempState() as root:
            src = make_video(root / "src.mp4", 1080, 1920, seconds=2)
            state.save_catalog({"items": {"a": item("A")}}, "c")
            state.save_state({"initialized_at": "x", "uploads": {}, "excluded": []}, "s")
            fake = FakeMeta(feed_flags={"mc1": True})
            sent = []
            with mock.patch.object(alerts, "_deliver", side_effect=lambda t, b: sent.append(t)):
                rc = self.run_agent(datetime(2026, 12, 2, 10, 4, tzinfo=config.TZ), fake, src)
            self.assertEqual(rc[1], 1)
            self.assertEqual(len(sent), 1)
            self.assertFalse(state.load_state()["uploads"]["a"][0]["trial_verified"])


class Guard(unittest.TestCase):
    def test_leaves_quietly_while_agent_runs(self):
        with TempState():
            store.acquire_lock("agent")
            with mock.patch.object(guard, "diagnose_tools") as d, \
                 mock.patch.object(guard.gh, "run_and_wait") as r:
                self.assertEqual(guard.run(), 0)
            d.assert_not_called()
            r.assert_not_called()

    def gst(self):
        state.save_catalog({"items": {f"r{i}": item(f"R{i}") for i in range(10)}}, "c")
        state.save_state({"initialized_at": "x", "uploads": {}, "excluded": []}, "s")

    def common(self):
        return [mock.patch.object(guard, "diagnose_tools", return_value=[]),
                mock.patch.object(guard, "storage_selftest", return_value=None),
                mock.patch.object(guard, "monitor_alive", return_value=True),
                mock.patch.object(meta, "load_token", return_value={}),
                mock.patch.object(meta, "check_token", return_value={})]

    def _run(self, now, agent_side_effect, extra=()):
        sent = []
        ps = self.common() + list(extra)
        for p in ps:
            p.start()
        try:
            with mock.patch.dict("os.environ", {"TR_NOW": now.isoformat()}), \
                 mock.patch.object(guard.gh, "run_and_wait", side_effect=agent_side_effect) as r, \
                 mock.patch.object(alerts, "_deliver", side_effect=lambda t, b: sent.append(t)):
                guard.run()
        finally:
            for p in ps:
                p.stop()
        return r, sent

    def test_gap_before_last_run_is_fixed_not_alerted(self):
        with TempState():
            self.gst()
            def fake_agent(wf, **k):
                st = state.load_state()
                for i in range(3):
                    st["uploads"][f"r{i}"] = [upload("2026-12-02")]
                state.save_state(st, "x")
                return "success", 1
            r, sent = self._run(datetime(2026, 12, 2, 11, 33, tzinfo=config.TZ), fake_agent)
            self.assertEqual(r.call_count, 1)
            self.assertEqual(sent, [])

    def test_gap_after_last_run_alerts_once(self):
        with TempState():
            self.gst()
            r, sent = self._run(datetime(2026, 12, 2, 19, 33, tzinfo=config.TZ), lambda wf, **k: ("success", 1))
            self.assertEqual(r.call_count, 2)        # self-repair tried twice
            self.assertEqual(len(sent), 1)
            self.assertIn("חסרות", sent[0])

    def test_no_candidates_is_fine_and_runs_full_path_test(self):
        with TempState():
            # every reel inside its 7-day window: zero uploads today, zero candidates
            state.save_catalog({"items": {"a": item("A")}}, "c")
            state.save_state({"initialized_at": "x", "uploads": {"a": [upload("2026-11-30")]}, "excluded": []}, "s")
            r, sent = self._run(datetime(2026, 12, 2, 19, 33, tzinfo=config.TZ), lambda wf, **k: ("success", 1))
            self.assertEqual([c.args[0] for c in r.call_args_list], ["e2e.yml"])
            self.assertEqual(sent, [])

    def test_fault_cancels_gap_alert(self):
        with TempState():
            self.gst()
            extra = [mock.patch.object(guard, "storage_selftest", return_value="storage down")]
            r, sent = self._run(datetime(2026, 12, 2, 19, 33, tzinfo=config.TZ),
                                lambda wf, **k: ("failure", 1), extra)
            self.assertEqual(len(sent), 1)
            self.assertIn("תקלה", sent[0])


class SelfCheck(unittest.TestCase):
    def test_build_time_check_passes_with_real_tools(self):
        # runs the exact production selfcheck, so a wrong tool flag fails CI, not a live run
        from trial_reels import selfcheck
        self.assertEqual(selfcheck.main(), 0)


if __name__ == "__main__":
    unittest.main()


class Unavailable(unittest.TestCase):
    def test_reel_without_file_is_replaced_and_removed_from_rotation(self):
        with TempState() as root:
            src = make_video(root / "src.mp4", 1080, 1920, seconds=2)
            state.save_catalog({"items": {"a": item("A", views=900), "b": item("B", views=100),
                                          "c": item("C", views=50), "d": item("D", views=10)}}, "c")
            state.save_state({"initialized_at": "x", "uploads": {}, "excluded": []}, "s")
            fake = FakeMeta()

            def url(t, m):
                if m == "id_A":
                    raise meta.MetaError("no media_url for id_A")
                return f"https://cdn/{m}"
            rc = AgentFlow.run_agent(self, datetime(2026, 12, 2, 10, 4, tzinfo=config.TZ), fake, src, url=url)
            self.assertEqual(rc, (0, 0, 0))                       # not a failure: target met
            st = state.load_state()
            self.assertEqual(sorted(st["uploads"]), ["b", "c", "d"])
            self.assertIn("a", st["unavailable"])
            self.assertNotIn("a", [c.key for c in __import__("trial_reels.selection").selection.eligible(
                state.load_catalog(), st, datetime(2026, 12, 20, 10, 4, tzinfo=config.TZ))])
