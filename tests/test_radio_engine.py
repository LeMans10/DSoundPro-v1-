"""Automated unit & integration tests for DSoundPro's algorithmic 'A continuación' RadioEngine."""

from __future__ import annotations

import gc
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dsoundpro.database import Database
from dsoundpro.music_engine import (
    MusicEngine,
    is_resolved_audio_mismatched,
    score_youtube_candidate,
)
from dsoundpro.radio_engine import (
    RadioEngine,
    canonical_track_key,
    normalize_artist_key,
    normalize_title_key,
)


def _mk_track(tid: str, artist: str, title: str, source: str = "deezer", youtube_id: str = "") -> dict:
    return {
        "id": tid,
        "title": title,
        "artist": artist,
        "album": "Test Album",
        "duration": 210,
        "cover_url": "https://example.com/cover.jpg",
        "source": source,
        "youtube_id": youtube_id,
        "preview_url": "",
    }


def _sample_candidates() -> list[dict]:
    """Synthetic multi-source candidate pool mimicking Deezer + YouTube Mix responses."""
    return [
        # Duplicate of the seed itself (different formatting & source) -> MUST be filtered out
        {"track": _mk_track("yt_seed", "Tame Impala", "The Less I Know The Better (Official Video)", "youtube", "2SUwOgmvzK4"), "signal": "yt_mix", "signal_rank": 0, "dz_rank": 0},
        # Same-artist tracks
        {"track": _mk_track("dz_ti_1", "Tame Impala", "Borderline"), "signal": "same_artist", "signal_rank": 0, "dz_rank": 900000},
        {"track": _mk_track("yt_ti_1", "Tame Impala", "Borderline (Official Audio)", "youtube", "2g5xkLqIElU"), "signal": "yt_mix", "signal_rank": 1, "dz_rank": 0},
        {"track": _mk_track("dz_ti_2", "Tame Impala", "Let It Happen"), "signal": "same_artist", "signal_rank": 1, "dz_rank": 880000},
        {"track": _mk_track("dz_ti_3", "Tame Impala", "New Person, Same Old Mistakes"), "signal": "same_artist", "signal_rank": 2, "dz_rank": 850000},
        {"track": _mk_track("dz_ti_4", "Tame Impala", "Feels Like We Only Go Backwards"), "signal": "same_artist", "signal_rank": 3, "dz_rank": 840000},
        # Related artists & radio tracks (multiple per artist to test diversity capping)
        {"track": _mk_track("dz_mgmt_1", "MGMT", "Little Dark Age"), "signal": "related_artist", "signal_rank": 0, "rel_artist_rank": 0, "dz_rank": 890000},
        {"track": _mk_track("dz_mgmt_2", "MGMT", "Electric Feel"), "signal": "dz_radio", "signal_rank": 1, "dz_rank": 870000},
        {"track": _mk_track("dz_mgmt_3", "MGMT", "Kids"), "signal": "related_artist", "signal_rank": 2, "rel_artist_rank": 0, "dz_rank": 860000},
        {"track": _mk_track("dz_gor_1", "Gorillaz", "Feel Good Inc."), "signal": "dz_radio", "signal_rank": 0, "dz_rank": 920000},
        {"track": _mk_track("dz_gor_2", "Gorillaz", "On Melancholy Hill"), "signal": "related_artist", "signal_rank": 3, "rel_artist_rank": 1, "dz_rank": 850000},
        {"track": _mk_track("dz_gor_3", "Gorillaz", "Clint Eastwood"), "signal": "related_artist", "signal_rank": 4, "rel_artist_rank": 1, "dz_rank": 840000},
        {"track": _mk_track("dz_mac_1", "Mac DeMarco", "Chamber Of Reflection"), "signal": "related_artist", "signal_rank": 5, "rel_artist_rank": 2, "dz_rank": 860000},
        {"track": _mk_track("dz_mac_2", "Mac DeMarco", "Salad Days"), "signal": "related_artist", "signal_rank": 6, "rel_artist_rank": 2, "dz_rank": 780000},
        {"track": _mk_track("dz_umo_1", "Unknown Mortal Orchestra", "Multi-Love"), "signal": "dz_radio", "signal_rank": 2, "dz_rank": 790000},
        {"track": _mk_track("dz_voidz_1", "The Voidz", "Leave It In My Dreams"), "signal": "related_artist", "signal_rank": 7, "rel_artist_rank": 3, "dz_rank": 720000},
        {"track": _mk_track("dz_pond_1", "Pond", "Paint Me Silver"), "signal": "collab", "signal_rank": 0, "dz_rank": 740000},
        {"track": _mk_track("dz_str_1", "The Strokes", "The Adults Are Talking"), "signal": "dz_radio", "signal_rank": 3, "dz_rank": 880000},
        {"track": _mk_track("dz_foster_1", "Foster The People", "Pumped Up Kicks"), "signal": "dz_radio", "signal_rank": 4, "dz_rank": 910000},
        {"track": _mk_track("dz_phx_1", "Phoenix", "1901"), "signal": "related_artist", "signal_rank": 8, "rel_artist_rank": 4, "dz_rank": 800000},
    ]


class TestRadioEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        self.engine = MusicEngine(self.db)
        self.radio = RadioEngine(self.engine, self.db)
        self.seed = _mk_track("dz_seed", "Tame Impala", "The Less I Know The Better")

    def tearDown(self) -> None:
        self.db = None
        self.engine = None
        self.radio = None
        gc.collect()
        try:
            self._tmp.cleanup()
        except PermissionError:
            pass

    def test_canonical_deduplication_keys(self) -> None:
        k1 = canonical_track_key("Tame Impala", "Borderline")
        k2 = canonical_track_key("Tame Impala - Topic", "Borderline (Official Audio)")
        k3 = canonical_track_key("Tame Impala feat. Someone", "Borderline [Remastered 2024]")
        self.assertEqual(k1, k2)
        self.assertEqual(k1, k3)
        self.assertEqual(normalize_artist_key("José José"), "josejose")
        self.assertEqual(normalize_artist_key("Official Arctic Monkeys"), "arcticmonkeys")
        self.assertEqual(normalize_artist_key("TameImpalaVEVO"), "tameimpala")
        self.assertEqual(normalize_title_key("Canción (Video Oficial)"), "cancion")

    def test_mix_mode_diversity_and_dedup(self) -> None:
        tracks = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=set(),
            exclude_keys=set(),
            mode="mix",
            limit=12,
            rng=random.Random(42),
        )
        self.assertEqual(len(tracks), 12)

        # Seed track (even under yt_seed with "(Official Video)") must never appear
        ids = [t["id"] for t in tracks]
        self.assertNotIn("yt_seed", ids)
        self.assertNotIn("dz_seed", ids)

        # Borderline merged across Deezer + YouTube -> keeps Deezer metadata + YouTube ID
        borderline = [t for t in tracks if normalize_title_key(t["title"]) == "borderline"]
        self.assertLessEqual(len(borderline), 1)
        if borderline:
            self.assertEqual(borderline[0]["id"], "dz_ti_1")
            self.assertEqual(borderline[0]["youtube_id"], "2g5xkLqIElU")

        # First "Up Next" track should smoothly transition to another artist
        self.assertNotEqual(normalize_artist_key(tracks[0]["artist"]), "tameimpala")

        # No two consecutive tracks by the same artist in mix mode
        artists = [normalize_artist_key(t["artist"]) for t in tracks]
        for a, b in zip(artists, artists[1:]):
            self.assertNotEqual(a, b, f"Found consecutive same artist in mix mode: {artists}")

        # Artist cap <= 2 per batch in mix mode
        for ak in set(artists):
            self.assertLessEqual(artists.count(ak), 2, f"Artist {ak} exceeded cap in mix mode")

    def test_discover_mode_avoids_seed_artist(self) -> None:
        tracks = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=set(),
            exclude_keys=set(),
            mode="discover",
            limit=8,
            rng=random.Random(7),
        )
        artists = [normalize_artist_key(t["artist"]) for t in tracks]
        self.assertNotIn("tameimpala", artists)
        # Every artist appears at most once in discover mode when pool allows
        self.assertEqual(len(artists), len(set(artists)))

    def test_artist_mode_prioritizes_seed_artist(self) -> None:
        tracks = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=set(),
            exclude_keys=set(),
            mode="artist",
            limit=8,
            rng=random.Random(3),
        )
        top5_artists = [normalize_artist_key(t["artist"]) for t in tracks[:5]]
        self.assertGreaterEqual(top5_artists.count("tameimpala"), 3)

    def test_exclusions_prevent_refill_repeats(self) -> None:
        batch1 = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=set(),
            exclude_keys=set(),
            mode="mix",
            limit=6,
            rng=random.Random(1),
        )
        ex_ids = {t["id"] for t in batch1}
        ex_keys = {canonical_track_key(t["artist"], t["title"]) for t in batch1}

        batch2 = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=ex_ids,
            exclude_keys=ex_keys,
            mode="mix",
            limit=6,
            rng=random.Random(2),
        )
        self.assertEqual(len(batch2), 6)
        self.assertTrue(ex_ids.isdisjoint({t["id"] for t in batch2}))

    def test_sqlite_taste_profile_and_settings(self) -> None:
        # Default autoplay_radio & theme_color settings
        settings = self.db.get_settings()
        self.assertTrue(settings["autoplay_radio"])
        self.assertEqual(settings["theme_color"], "indigo")
        self.assertFalse(settings["dynamic_ambient"])

        # Like Phoenix and play Gorillaz recently
        self.db.toggle_like(_mk_track("dz_phx_1", "Phoenix", "1901"))
        self.db.record_play(_mk_track("dz_gor_1", "Gorillaz", "Feel Good Inc."))

        taste = self.db.get_taste_profile()
        self.assertIn("phoenix", taste["liked_artists"])
        self.assertIn("dz_gor_1", taste["recent_track_ids"])

    def test_fastapi_radio_and_settings_endpoints(self) -> None:
        from dsoundpro import server

        with patch.object(server.radio, "_gather_candidate_pool", new=AsyncMock(return_value=_sample_candidates())):
            client = TestClient(server.app)
            resp = client.post(
                "/api/radio",
                json={
                    "seed": self.seed,
                    "exclude_ids": ["dz_gor_1"],
                    "mode": "mix",
                    "limit": 10,
                },
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["mode"], "mix")
            self.assertIn("Tame Impala", body["reason"])
            self.assertEqual(len(body["tracks"]), 10)
            self.assertNotIn("dz_gor_1", [t["id"] for t in body["tracks"]])

            # Persist autoplay_radio & theme_color via /api/settings
            s_resp = client.post("/api/settings", json={"autoplay_radio": False, "theme_color": "pastel-pink"})
            self.assertEqual(s_resp.status_code, 200)
            self.assertFalse(s_resp.json()["settings"]["autoplay_radio"])
            self.assertEqual(s_resp.json()["settings"]["theme_color"], "pastel-pink")
            # Restore defaults
            s_resp2 = client.post("/api/settings", json={"autoplay_radio": True, "theme_color": "indigo"})
            self.assertTrue(s_resp2.json()["settings"]["autoplay_radio"])
            self.assertEqual(s_resp2.json()["settings"]["theme_color"], "indigo")

    def test_implicit_feedback_and_disliked_suppression(self) -> None:
        # Complete + like Phoenix -> high positive score
        phx = _mk_track("dz_phx_1", "Phoenix", "1901")
        self.db.record_feedback(phx, "complete")
        self.db.toggle_like(phx)

        # Dismiss Gorillaz track and skip MGMT track twice -> suppressed in disliked_track_ids
        gor = _mk_track("dz_gor_1", "Gorillaz", "Feel Good Inc.")
        mgmt = _mk_track("dz_mgmt_1", "MGMT", "Little Dark Age")
        self.db.record_feedback(gor, "dismiss")
        self.db.record_feedback(mgmt, "skip")
        self.db.record_feedback(mgmt, "skip")

        taste = self.db.get_taste_profile()
        self.assertGreater(taste["artist_scores"]["phoenix"], 3.0)
        self.assertLess(taste["artist_scores"]["mgmt"], 0.0)
        self.assertIn("dz_gor_1", taste["disliked_track_ids"])
        self.assertIn("dz_mgmt_1", taste["disliked_track_ids"])
        self.assertEqual(taste["top_artists"][0]["artist_key"], "phoenix")

        # Radio scoring should push dismissed/skipped tracks far below liked Phoenix
        ranked = self.radio.score_and_sequence(
            _sample_candidates(),
            self.seed,
            exclude_ids=set(),
            exclude_keys=set(),
            mode="mix",
            limit=12,
            taste_profile=taste,
            rng=random.Random(10),
        )
        ranked_ids = [t["id"] for t in ranked]
        self.assertIn("dz_phx_1", ranked_ids[:6])
        self.assertNotIn("dz_gor_1", ranked_ids[:6])

        # Reset taste profile clears learned affinity while preserving playlists/likes
        self.db.reset_taste_profile()
        after_reset = self.db.get_taste_profile()
        self.assertEqual(after_reset["stats"]["completes"], 0)
        self.assertEqual(after_reset["stats"]["skips"], 0)
        self.assertEqual(after_reset["disliked_track_ids"], set())

    def test_multi_profile_isolation_and_json_backup(self) -> None:
        # Populate Principal profile
        t1 = _mk_track("dz_phx_1", "Phoenix", "1901")
        self.db.toggle_like(t1)
        self.db.save_settings({"theme_color": "royal-purple"})
        pl = self.db.create_playlist("Indie Favs", "Mi lista")
        self.db.add_track_to_playlist(pl["id"], t1)
        snap = self.db.export_profile_snapshot()

        # Create & switch to isolated profile "Invitado"
        guest = self.db.create_profile("Invitado", "#f9a8d4")
        self.db.switch_profile(guest["id"])
        self.assertEqual(len(self.db.get_liked_tracks()), 0)
        self.assertEqual(self.db.get_settings()["theme_color"], "indigo")

        # Import Principal's snapshot into Invitado
        imp = self.db.import_profile_snapshot(snap)
        self.assertEqual(imp["likes_imported"], 1)
        self.assertGreaterEqual(imp["playlists_imported"], 1)
        self.assertEqual(self.db.get_settings()["theme_color"], "royal-purple")
        self.assertEqual(len(self.db.get_liked_tracks()), 1)

        # Delete Invitado -> safely falls back to Principal
        self.assertTrue(self.db.delete_profile(guest["id"]))
        self.assertEqual(self.db.active_profile_id, "default")
        self.assertFalse(self.db.delete_profile("default"))

    def test_mobile_backend_radio_parity(self) -> None:
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            app_state = mobile_backend.MobileAppState(Path(tmpdir), Path(tmpdir), None)
            self.assertTrue(app_state.db.get_settings()["autoplay_radio"])
            self.assertEqual(app_state.db.get_settings()["theme_color"], "indigo")
            app_state.db.record_feedback(_mk_track("dz_phx_1", "Phoenix", "1901"), "complete")
            app_state.db.record_feedback(_mk_track("dz_gor_1", "Gorillaz", "Feel Good Inc."), "dismiss")
            tp = app_state.db.get_taste_profile()
            self.assertIn("dz_gor_1", tp["disliked_track_ids"])
            self.assertEqual(tp["top_artists"][0]["artist_key"], "phoenix")

            # Profile export / switch / import parity on mobile
            snap = app_state.db.export_profile_snapshot()
            p2 = app_state.db.create_profile("Amigo", "#1ed760")
            app_state.db.switch_profile(p2["id"])
            self.assertEqual(len(app_state.db.get_taste_profile()["top_artists"]), 0)
            app_state.db.import_profile_snapshot(snap)
            self.assertEqual(app_state.db.get_taste_profile()["top_artists"][0]["artist_key"], "phoenix")

            with patch.object(app_state, "_gather_radio_pool", return_value=_sample_candidates()):
                res = app_state.generate_radio(self.seed, exclude_ids=["dz_gor_1"], mode="mix", limit=10)
                self.assertEqual(len(res["tracks"]), 10)
                self.assertNotIn("dz_gor_1", [t["id"] for t in res["tracks"]])
                self.assertNotIn("yt_seed", [t["id"] for t in res["tracks"]])
            app_state = None
            gc.collect()

    def test_youtube_smart_matching_avoids_wrong_song(self) -> None:
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        target_title = "in the pool"
        target_artist = "kensuke ushio"
        expected_dur = 245

        official = {"id": "Y3UH_9ZV1-A", "title": "in the pool", "channel": "kensuke ushio - Topic", "duration": 246}
        wrong_song = {"id": "KwOdIVN-BYE", "title": "in the sea", "channel": "kensuke ushio - Topic", "duration": 67}
        piano_cover = {"id": "rJgNgZRCi6s", "title": "in the pool", "channel": "The Dreamer Piano", "duration": 246}
        long_ost = {"id": "Pzkm1EmgmMI", "title": "Chainsaw Man The Movie: Reze Arc | OST - 09 - in the pool", "channel": "Chainsaw Man Music Collection", "duration": 488}
        other_topic = {"id": "lPnJPz02i-4", "title": "in the pool", "channel": "J. Bluems - Topic", "duration": 156}

        s_off = score_youtube_candidate(official, target_title, target_artist, expected_dur)
        s_sea = score_youtube_candidate(wrong_song, target_title, target_artist, expected_dur)
        s_cov = score_youtube_candidate(piano_cover, target_title, target_artist, expected_dur)
        s_long = score_youtube_candidate(long_ost, target_title, target_artist, expected_dur)
        s_oth = score_youtube_candidate(other_topic, target_title, target_artist, expected_dur)

        self.assertGreaterEqual(s_off, 12.0)
        self.assertLess(s_sea, 0.0)
        self.assertGreater(s_off, s_cov)
        self.assertGreater(s_off, s_long)
        self.assertGreater(s_off, s_oth)

        # Verify mobile_backend parity
        self.assertEqual(
            mobile_backend._score_yt_candidate(official, target_title, target_artist, expected_dur),
            s_off,
        )
        self.assertEqual(
            mobile_backend._score_yt_candidate(wrong_song, target_title, target_artist, expected_dur),
            s_sea,
        )

        # Verify self-healing mismatch detection
        track = {"id": "dz_pool", "title": "in the pool", "artist": "kensuke ushio", "duration": 245, "source": "deezer"}
        self.assertTrue(is_resolved_audio_mismatched("in the sea", 67, track))
        self.assertFalse(is_resolved_audio_mismatched("in the pool", 246, track))
        self.assertTrue(mobile_backend._is_yt_mismatched("in the sea", 67, track))
        self.assertFalse(mobile_backend._is_yt_mismatched("in the pool", 246, track))

        # Native YouTube tracks must never trigger mismatch self-healing
        yt_track = {"id": "yt_KwOdIVN-BYE", "title": "in the pool", "artist": "kensuke ushio", "duration": 245, "source": "youtube"}
        self.assertFalse(is_resolved_audio_mismatched("in the sea", 67, yt_track))
        self.assertFalse(mobile_backend._is_yt_mismatched("in the sea", 67, yt_track))


if __name__ == "__main__":
    unittest.main()
