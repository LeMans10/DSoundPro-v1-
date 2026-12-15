"""Automated unit & integration tests for DSoundPro's algorithmic 'A continuación' RadioEngine."""

from __future__ import annotations

import gc
import http.client
import random
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dsoundpro import security, server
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
        if self.db is not None:
            self.db.close()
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

    def test_security_validators(self) -> None:
        # External URLs (SSRF checks)
        self.assertTrue(security.is_safe_external_url("https://e-cdns-images.dzcdn.net/images/cover/abc/500x500.jpg"))
        self.assertFalse(security.is_safe_external_url("http://e-cdns-images.dzcdn.net/cover.jpg", allow_http=False))
        self.assertTrue(security.is_safe_external_url("http://example.com/preview.mp3", allow_http=True))
        self.assertFalse(security.is_safe_external_url("http://127.0.0.1:8765/api/health", allow_http=True))
        self.assertFalse(security.is_safe_external_url("http://169.254.169.254/latest/meta-data/", allow_http=True))
        self.assertFalse(security.is_safe_external_url("http://192.168.1.10/secret", allow_http=True))
        self.assertFalse(security.is_safe_external_url("file:///etc/passwd", allow_http=True))
        self.assertFalse(security.is_safe_external_url("javascript:alert(1)", allow_http=True))

        # YouTube host whitelist
        self.assertTrue(security.is_safe_youtube_url("https://www.youtube.com/playlist?list=PL123"))
        self.assertTrue(security.is_safe_youtube_url("https://music.youtube.com/watch?v=abc"))
        self.assertTrue(security.is_safe_youtube_url("https://youtu.be/abc"))
        self.assertFalse(security.is_safe_youtube_url("https://evil.example.com/watch?v=abc"))
        self.assertFalse(security.is_safe_youtube_url("file:///C:/secret.txt"))

        # Private LAN validator (Wi-Fi Sync)
        self.assertTrue(security.is_private_lan_url("http://192.168.0.105:8765"))
        self.assertTrue(security.is_private_lan_url("http://10.0.0.5:8765"))
        self.assertTrue(security.is_private_lan_url("http://127.0.0.1:8765"))
        self.assertFalse(security.is_private_lan_url("https://8.8.8.8/api"))
        self.assertFalse(security.is_private_lan_url("http://169.254.169.254/latest"))
        self.assertFalse(security.is_private_lan_url("http://evil.example.com:8765"))

        # Path containment
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            base = Path(tmpdir) / "static"
            base.mkdir()
            safe_file = base / "app.js"
            safe_file.write_text("ok", encoding="utf-8")
            outside = Path(tmpdir) / "secret.txt"
            outside.write_text("nope", encoding="utf-8")
            self.assertTrue(security.is_path_within(safe_file, (base,)))
            self.assertFalse(security.is_path_within(base / ".." / "secret.txt", (base,)))

        # CSS hex color & gradient sanitization
        self.assertEqual(security.sanitize_hex_color("#1ed760"), "#1ed760")
        self.assertEqual(security.sanitize_hex_color("red;background:url(x)"), "#1e4fa3")
        safe_grad = "linear-gradient(135deg, #1e4fa3 0%, #0b2254 100%)"
        self.assertEqual(security.sanitize_gradient(safe_grad), safe_grad)
        self.assertEqual(
            security.sanitize_gradient("linear-gradient(135deg, #000); background:url(https://evil)"),
            "linear-gradient(135deg, #1e4fa3 0%, #0b2254 100%)",
        )

    def test_lan_auth_middleware_and_headers(self) -> None:
        with patch.object(server, "db", self.db):
            with TestClient(server.app, client=("192.168.1.50", 54321)) as remote_client:
                # 1. Missing token from remote LAN host -> 401
                r_unauth = remote_client.get("/api/home")
                self.assertEqual(r_unauth.status_code, 401)

                # 2. QR handoff /?token= -> 302 with HttpOnly session cookie
                r_qr = remote_client.get(f"/?token={server.SESSION_TOKEN}", follow_redirects=False)
                self.assertEqual(r_qr.status_code, 302)
                set_cookie = r_qr.headers.get("set-cookie", "").lower()
                self.assertIn("dsoundpro_session=", set_cookie)
                self.assertIn("httponly", set_cookie)

                # 3. Valid X-DSound-Token header -> 200 + security headers
                r_auth = remote_client.get("/api/home", headers={"X-DSound-Token": server.SESSION_TOKEN})
                self.assertEqual(r_auth.status_code, 200)
                self.assertEqual(r_auth.headers.get("x-content-type-options"), "nosniff")
                self.assertEqual(r_auth.headers.get("x-frame-options"), "DENY")
                self.assertEqual(r_auth.headers.get("referrer-policy"), "no-referrer")

                # 4. open-folder strictly loopback-only -> 403 even with valid token
                r_folder = remote_client.post(
                    "/api/downloads/open-folder",
                    headers={"X-DSound-Token": server.SESSION_TOKEN},
                )
                self.assertEqual(r_folder.status_code, 403)

    def test_mobile_backend_path_traversal_blocked(self) -> None:
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        prev_app = mobile_backend.APP
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            root_tmp = Path(tmpdir)
            files_dir = root_tmp / "files"
            static_dir = root_tmp / "static"
            files_dir.mkdir()
            static_dir.mkdir()
            (static_dir / "index.html").write_text("<h1>ok</h1>", encoding="utf-8")
            (root_tmp / "outside.txt").write_text("SECRET", encoding="utf-8")

            mobile_backend.APP = mobile_backend.MobileAppState(files_dir, static_dir, None)
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), mobile_backend.DSoundHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/static/..%2foutside.txt")
                res1 = conn.getresponse()
                res1.read()
                self.assertEqual(res1.status, 403)

                conn.request("GET", "/static/..%2f..%2fetc/passwd")
                res2 = conn.getresponse()
                res2.read()
                self.assertEqual(res2.status, 403)
                conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                mobile_backend.APP = prev_app
                gc.collect()

    def test_playlist_reorder(self) -> None:
        t1 = _mk_track("dz_1", "Artist A", "Track One")
        t2 = _mk_track("dz_2", "Artist B", "Track Two")
        t3 = _mk_track("dz_3", "Artist C", "Track Three")

        pl = self.db.create_playlist("Mi Orden", "Desc")
        self.db.add_track_to_playlist(pl["id"], t1)
        self.db.add_track_to_playlist(pl["id"], t2)
        self.db.add_track_to_playlist(pl["id"], t3)

        # Desktop DB direct reorder
        reordered = self.db.reorder_playlist_tracks(pl["id"], ["dz_3", "dz_1", "dz_2"])
        self.assertEqual([t["id"] for t in reordered["tracks"]], ["dz_3", "dz_1", "dz_2"])

        # Desktop FastAPI PUT /api/playlists/{id}/reorder
        with patch.object(server, "db", self.db):
            with TestClient(server.app) as client:
                r = client.put(
                    f"/api/playlists/{pl['id']}/reorder",
                    json={"track_ids": ["dz_2", "dz_3", "dz_1"]},
                )
                self.assertEqual(r.status_code, 200)
                self.assertEqual([t["id"] for t in r.json()["playlist"]["tracks"]], ["dz_2", "dz_3", "dz_1"])

        # MobileDB reorder parity
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob.db")
            mpl = mdb.create_playlist("Mobile Orden")
            mdb.add_playlist_track(mpl["id"], t1)
            mdb.add_playlist_track(mpl["id"], t2)
            mdb.add_playlist_track(mpl["id"], t3)
            m_re = mdb.reorder_playlist_tracks(mpl["id"], ["dz_3", "dz_2", "dz_1"])
            self.assertEqual([t["id"] for t in m_re["tracks"]], ["dz_3", "dz_2", "dz_1"])
            mdb.close()

    def test_block2_and_block3_backend_features(self) -> None:
        # 1. Custom EQ presets & normalize_volume persistence + snapshot backup
        saved = self.db.save_settings({
            "normalize_volume": True,
            "eq_preset": "Sony Bass",
            "eq_gains": [5, 3, 0, 2, 4],
            "custom_eq_presets": {"Sony Bass": [5, 3, 0, 2, 4]},
        })
        self.assertTrue(saved["normalize_volume"])
        self.assertEqual(saved["custom_eq_presets"]["Sony Bass"], [5, 3, 0, 2, 4])

        # 2. Playlist track_ids included for duplicate detection
        pl = self.db.create_playlist("DupCheck")
        self.db.add_track_to_playlist(pl["id"], _mk_track("dz_dup_1", "Daft Punk", "Around the World"))
        pls = self.db.list_playlists()
        target_pl = next(p for p in pls if p["id"] == pl["id"])
        self.assertIn("dz_dup_1", target_pl["track_ids"])

        # 3. Diagnostics endpoint & Wi-Fi pull-downloads SSRF guard
        with patch.object(server, "db", self.db):
            with TestClient(server.app) as client:
                r_diag = client.get("/api/diagnostics")
                self.assertEqual(r_diag.status_code, 200)
                dj = r_diag.json()
                self.assertEqual(dj["platform"], "Desktop")
                self.assertIn("yt_dlp_version", dj)
                self.assertIsInstance(dj["lyrics_cached_count"], int)

                # Reject public internet URL on pull-downloads
                r_bad = client.post("/api/sync/pull-downloads", json={"server_url": "https://8.8.8.8", "token": ""})
                self.assertEqual(r_bad.status_code, 400)

        # 4. MobileDB parity for custom_eq_presets, normalize_volume, track_ids, and lyrics count
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob2.db")
            ms = mdb.save_settings({
                "normalize_volume": True,
                "custom_eq_presets": {"Auto": [4, 2, 0, 1, 3]},
            })
            self.assertTrue(ms["normalize_volume"])
            self.assertEqual(ms["custom_eq_presets"]["Auto"], [4, 2, 0, 1, 3])
            mpl = mdb.create_playlist("MobDup")
            mdb.add_playlist_track(mpl["id"], _mk_track("dz_m1", "Phoenix", "Lisztomania"))
            m_list = mdb.list_playlists()
            self.assertIn("dz_m1", next(p for p in m_list if p["id"] == mpl["id"])["track_ids"])
            self.assertEqual(mdb.get_lyrics_cache_count(), 0)
            mdb.close()

    def test_youtube_collab_and_remix_matching(self) -> None:
        from dsoundpro.music_engine import is_resolved_audio_mismatched, score_youtube_candidate

        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        orig_cand = {"id": "orig1", "title": "Dracula", "channel": "Tame Impala - Topic", "duration": 212}
        collab_cand = {"id": "col1", "title": "Dracula (with JENNIE)", "channel": "Tame Impala - Topic", "duration": 215}
        remix_cand = {"id": "rmx1", "title": "Dracula (JENNIE Remix)", "channel": "Tame Impala - Topic", "duration": 215}

        for score_fn, mismatch_fn in (
            (score_youtube_candidate, is_resolved_audio_mismatched),
            (mobile_backend._score_yt_candidate, mobile_backend._is_yt_mismatched),
        ):
            s_orig = score_fn(orig_cand, "Dracula (with JENNIE)", "Tame Impala", 215)
            s_collab = score_fn(collab_cand, "Dracula (with JENNIE)", "Tame Impala", 215)
            s_remix = score_fn(remix_cand, "Dracula (with JENNIE)", "Tame Impala", 215)
            self.assertGreater(s_collab, s_orig + 8.0)
            self.assertGreater(s_remix, s_orig + 8.0)

            # Cached original video for a featuring/remix track must be detected as mismatched
            track_collab = {"id": "dz_drac_j", "source": "deezer", "title": "Dracula (with JENNIE)", "artist": "Tame Impala", "duration": 215}
            self.assertTrue(mismatch_fn("Dracula", 212, track_collab))
            self.assertFalse(mismatch_fn("Dracula (with JENNIE)", 215, track_collab))
            self.assertFalse(mismatch_fn("Dracula (JENNIE Remix)", 215, track_collab))

            # Soundtrack parenthetical should NOT cause a false mismatch against clean Topic title
            track_ost = {"id": "dz_arc", "source": "deezer", "title": "The Line (from the series Arcane League of Legends)", "artist": "Twenty One Pilots", "duration": 188}
            self.assertFalse(mismatch_fn("The Line", 188, track_ost))

    def test_audio_only_priority_and_censorship_toggle(self) -> None:
        from dsoundpro.music_engine import is_resolved_audio_mismatched, score_youtube_candidate

        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        mv_cand = {"id": "mv1", "title": "Bad Bunny - Tití Me Preguntó (Official Music Video)", "channel": "Bad Bunny", "duration": 268}
        audio_cand = {"id": "au1", "title": "Bad Bunny - Tití Me Preguntó (Official Audio)", "channel": "Bad Bunny", "duration": 243}
        topic_cand = {"id": "tp1", "title": "Tití Me Preguntó", "channel": "Bad Bunny - Topic", "duration": 243}

        explicit_cand = {"id": "ex1", "title": "Kendrick Lamar - HUMBLE. (Explicit Audio)", "channel": "Kendrick Lamar - Topic", "duration": 177}
        clean_cand = {"id": "cl1", "title": "Kendrick Lamar - HUMBLE. (Clean Version)", "channel": "Kendrick Lamar - Topic", "duration": 177}
        track_humble = {"id": "dz_humble", "source": "deezer", "title": "HUMBLE.", "artist": "Kendrick Lamar", "duration": 177}

        for score_fn, mismatch_fn in (
            (score_youtube_candidate, is_resolved_audio_mismatched),
            (mobile_backend._score_yt_candidate, mobile_backend._is_yt_mismatched),
        ):
            # Official Audio & Topic must strongly outscore Official Music Video
            s_mv = score_fn(mv_cand, "Tití Me Preguntó", "Bad Bunny", 243)
            s_audio = score_fn(audio_cand, "Tití Me Preguntó", "Bad Bunny", 243)
            s_topic = score_fn(topic_cand, "Tití Me Preguntó", "Bad Bunny", 243)
            self.assertGreater(s_audio, s_mv + 5.0)
            self.assertGreater(s_topic, s_mv + 6.0)
            self.assertTrue(mismatch_fn("Tití Me Preguntó (Official Music Video)", 268, {"id": "dz_titi", "source": "deezer", "title": "Tití Me Preguntó", "artist": "Bad Bunny", "duration": 243}))

            # Default (censorship_filter=False): uncensored strongly beats Clean Version
            self.assertGreater(
                score_fn(explicit_cand, "HUMBLE.", "Kendrick Lamar", 177, censorship_filter=False),
                score_fn(clean_cand, "HUMBLE.", "Kendrick Lamar", 177, censorship_filter=False) + 6.0,
            )
            self.assertTrue(mismatch_fn("HUMBLE. (Clean Version)", 177, track_humble, censorship_filter=False))
            self.assertFalse(mismatch_fn("HUMBLE. (Explicit Audio)", 177, track_humble, censorship_filter=False))

            # Censorship ON (censorship_filter=True): Clean Version strongly beats Explicit
            self.assertGreater(
                score_fn(clean_cand, "HUMBLE.", "Kendrick Lamar", 177, censorship_filter=True),
                score_fn(explicit_cand, "HUMBLE.", "Kendrick Lamar", 177, censorship_filter=True) + 6.0,
            )
            self.assertTrue(mismatch_fn("HUMBLE. (Explicit Audio)", 177, track_humble, censorship_filter=True))
            self.assertFalse(mismatch_fn("HUMBLE. (Clean Version)", 177, track_humble, censorship_filter=True))

        # Settings persistence in Desktop DB & MobileDB (default False = uncensored)
        self.assertFalse(self.db.get_settings()["censorship_filter"])
        self.assertTrue(self.db.save_settings({"censorship_filter": True})["censorship_filter"])
        self.assertFalse(self.db.save_settings({"censorship_filter": False})["censorship_filter"])

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob_cens.db")
            self.assertFalse(mdb.get_settings()["censorship_filter"])
            self.assertTrue(mdb.save_settings({"censorship_filter": True})["censorship_filter"])
            mdb.close()

    def test_stream_cache_invalidation_and_persistent_db(self) -> None:
        # 1. Desktop MusicEngine.invalidate_stream_cache evicts :0, :1, and bare keys
        self.engine._stream_cache["dz_99"] = {"url": "old"}
        self.engine._stream_cache["dz_99:0"] = {"url": "old_uncens"}
        self.engine._stream_cache["dz_99:1"] = {"url": "old_cens"}
        self.engine._stream_cache["dz_other:0"] = {"url": "keep"}
        self.engine.invalidate_stream_cache("dz_99")
        self.assertNotIn("dz_99", self.engine._stream_cache)
        self.assertNotIn("dz_99:0", self.engine._stream_cache)
        self.assertNotIn("dz_99:1", self.engine._stream_cache)
        self.assertIn("dz_other:0", self.engine._stream_cache)

        # 2. Persistent SQLite connection reuse + clean close on profile switch
        with self.db._connect() as c1:
            id1 = id(c1)
        with self.db._connect() as c2:
            id2 = id(c2)
        self.assertEqual(id1, id2)

        # 3. MobileApp.invalidate_stream_cache & MobileDB persistent connection parity
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            static_dir = Path(tmpdir) / "static"
            static_dir.mkdir(parents=True, exist_ok=True)
            mapp = mobile_backend.MobileAppState(Path(tmpdir), static_dir, None)
            mapp.stream_cache["dz_77:0"] = {"url": "expired0"}
            mapp.stream_cache["dz_77:1"] = {"url": "expired1"}
            mapp.stream_cache["dz_77"] = {"url": "expired_bare"}
            mapp.stream_cache["dz_keep:0"] = {"url": "alive"}
            mapp.invalidate_stream_cache("dz_77")
            self.assertNotIn("dz_77:0", mapp.stream_cache)
            self.assertNotIn("dz_77:1", mapp.stream_cache)
            self.assertNotIn("dz_77", mapp.stream_cache)
            self.assertIn("dz_keep:0", mapp.stream_cache)
            with mapp.db._conn() as mc1:
                mid1 = id(mc1)
            with mapp.db._conn() as mc2:
                mid2 = id(mc2)
            self.assertEqual(mid1, mid2)
            mapp.db.close()

    def test_blockC_features_and_parity(self) -> None:
        import os
        import time

        # 1. Multi-platform safe playlist import URL allowlist (YouTube, Spotify, Deezer)
        self.assertTrue(security.is_safe_playlist_import_url("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"))
        self.assertTrue(security.is_safe_playlist_import_url("https://open.spotify.com/album/4LH4d3cOWNNsVw41Gqt2kv"))
        self.assertTrue(security.is_safe_playlist_import_url("https://www.deezer.com/playlist/908622995"))
        self.assertTrue(security.is_safe_playlist_import_url("https://www.youtube.com/playlist?list=PL12345"))
        self.assertFalse(security.is_safe_playlist_import_url("http://127.0.0.1:8765/playlist/1"))
        self.assertFalse(security.is_safe_playlist_import_url("https://evil.example.com/playlist/123"))
        self.assertFalse(security.is_safe_playlist_import_url("file:///etc/passwd"))

        # 2. Desktop DB: audio_cache_mb, audio_output_id default & save, listening stats, auto_offline playlists
        self.assertEqual(self.db.get_settings()["audio_cache_mb"], 300)
        self.assertEqual(self.db.get_settings()["audio_output_id"], "default")
        self.assertEqual(self.db.save_settings({"audio_cache_mb": 500, "audio_output_id": "speaker", "audio_output_label": "Altavoz"})["audio_cache_mb"], 500)
        self.assertEqual(self.db.get_settings()["audio_output_id"], "speaker")

        t1 = _mk_track("dz_stat_1", "Daft Punk", "Instant Crush")
        t2 = _mk_track("dz_stat_2", "Tame Impala", "Let It Happen")
        self.db.record_play(t1)
        self.db.record_play(t1)
        self.db.record_play(t2)
        self.db.toggle_like(t1)
        stats = self.db.get_listening_stats()
        self.assertEqual(stats["total_plays"], 3)
        self.assertGreaterEqual(stats["total_minutes"], 10)
        self.assertGreaterEqual(stats["streak_days"], 1)
        self.assertEqual(stats["likes_count"], 1)
        self.assertEqual(stats["top_artists"][0]["artist"], "Daft Punk")
        self.assertEqual(stats["top_tracks"][0]["id"], "dz_stat_1")

        pl = self.db.create_playlist("Offline Mix", "Auto sync test")
        self.assertFalse(bool(pl.get("auto_offline")))
        updated_pl = self.db.set_playlist_auto_offline(pl["id"], True)
        self.assertTrue(bool(updated_pl["auto_offline"]))
        self.assertTrue(bool(self.db.get_playlist(pl["id"])["auto_offline"]))

        # 3. Desktop LRU audio cache enforcement & clear
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache_tmp:
            cache_dir = Path(cache_tmp)
            f_old = cache_dir / "old_track.m4a"
            f_new = cache_dir / "new_track.m4a"
            f_old.write_bytes(b"A" * 700_000)
            f_new.write_bytes(b"B" * 700_000)
            now = time.time()
            os.utime(f_old, (now - 100, now - 100))
            os.utime(f_new, (now, now))
            with patch.object(server, "AUDIO_CACHE_DIR", cache_dir):
                server._enforce_audio_cache_lru(1)  # 1 MB max -> must evict oldest
                self.assertFalse(f_old.exists())
                self.assertTrue(f_new.exists())
                st = server._audio_cache_stats()
                self.assertEqual(st["count"], 1)
                self.assertEqual(st["bytes"], 700_000)
                cleared = server._clear_audio_cache()
                self.assertEqual(cleared["removed"], 1)
                self.assertEqual(server._audio_cache_stats()["count"], 0)

        # 4. Desktop FastAPI endpoints: /api/stats, /api/cache/audio/clear, /api/playlists/{id}/offline, /api/diagnostics
        with patch.object(server, "db", self.db), patch.object(server, "engine", self.engine):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache_tmp:
                with patch.object(server, "AUDIO_CACHE_DIR", Path(cache_tmp)):
                    client = TestClient(server.app)
                    r_stats = client.get("/api/stats")
                    self.assertEqual(r_stats.status_code, 200)
                    self.assertEqual(r_stats.json()["total_plays"], 3)

                    r_off = client.post(f"/api/playlists/{pl['id']}/offline", json={"enabled": True})
                    self.assertEqual(r_off.status_code, 200)
                    self.assertTrue(r_off.json()["playlist"]["auto_offline"])

                    r_clr = client.post("/api/cache/audio/clear")
                    self.assertEqual(r_clr.status_code, 200)
                    self.assertIn("removed", r_clr.json())

                    r_diag = client.get("/api/diagnostics")
                    self.assertEqual(r_diag.status_code, 200)
                    self.assertIn("audio_cache_mb_used", r_diag.json())
                    self.assertIn("audio_cache_count", r_diag.json())

        # 5. Android MobileDB parity for stats, auto_offline, and audio_cache_mb
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob_blockC.db")
            self.assertEqual(mdb.get_settings()["audio_cache_mb"], 300)
            self.assertEqual(mdb.save_settings({"audio_cache_mb": 200})["audio_cache_mb"], 200)
            mdb.record_play(t1)
            mdb.record_play(t2)
            mstats = mdb.get_listening_stats()
            self.assertEqual(mstats["total_plays"], 2)
            self.assertGreaterEqual(mstats["streak_days"], 1)
            mpl = mdb.create_playlist("Mobile Offline", "")
            updated_mpl = mdb.set_playlist_auto_offline(mpl["id"], True)
            self.assertTrue(bool(updated_mpl["auto_offline"]))
            mdb.close()

    def test_csv_import_variant_matching_and_pinned_sources(self) -> None:
        import asyncio
        from dsoundpro.music_engine import classify_youtube_version, is_resolved_audio_mismatched, score_youtube_candidate

        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        # 1. Original Studio/Rock track must strongly outscore Demo / Synthesis / Acoustic / Bliss Mix
        studio_cand = {"id": "Yhwal9i1uyw", "title": "Bring Me To Life (Remastered 2023)", "channel": "Evanescence - Topic", "duration": 236}
        demo_cand = {"id": "ax39QZPvz-Q", "title": "Evanescence - Bring Me To Life (2002 Demo - Lyric Video)", "channel": "Evanescence", "duration": 233}
        synth_cand = {"id": "HWFnlfDpnLE", "title": "Evanescence - Bring Me To Life (Synthesis) (Official Audio)", "channel": "Evanescence", "duration": 257}
        bliss_cand = {"id": "DTPbDeH5o5Q", "title": "Bring Me To Life (Bliss Mix)", "channel": "Evanescence Channel", "duration": 237}
        tr_bmtl = {"id": "dz_80274512", "source": "deezer", "title": "Bring Me To Life", "artist": "Evanescence", "duration": 235}

        for score_fn, mismatch_fn in (
            (score_youtube_candidate, is_resolved_audio_mismatched),
            (mobile_backend._score_yt_candidate, mobile_backend._is_yt_mismatched),
        ):
            s_studio = score_fn(studio_cand, "Bring Me To Life", "Evanescence", 235)
            self.assertGreater(s_studio, score_fn(demo_cand, "Bring Me To Life", "Evanescence", 235) + 8.0)
            self.assertGreater(s_studio, score_fn(synth_cand, "Bring Me To Life", "Evanescence", 235) + 8.0)
            self.assertGreater(s_studio, score_fn(bliss_cand, "Bring Me To Life", "Evanescence", 235) + 8.0)

            self.assertTrue(mismatch_fn("Bring Me To Life (2002 Demo)", 233, tr_bmtl))
            self.assertTrue(mismatch_fn("Bring Me To Life (Synthesis)", 257, tr_bmtl))
            self.assertTrue(mismatch_fn("Bring Me To Life (Acoustic Version)", 220, tr_bmtl))
            self.assertFalse(mismatch_fn("Bring Me To Life (Remastered 2023)", 236, tr_bmtl))

            # Whole-word check must NOT penalize "Alive" for "live" or "Demons" for "demo"
            alive_cand = {"id": "al1", "title": "Alive", "channel": "Pearl Jam - Topic", "duration": 340}
            demons_cand = {"id": "dm1", "title": "Demons", "channel": "Imagine Dragons - Topic", "duration": 177}
            self.assertFalse(mismatch_fn("Alive", 340, {"id": "dz_al", "source": "deezer", "title": "Alive", "artist": "Pearl Jam", "duration": 340}))
            self.assertFalse(mismatch_fn("Demons", 177, {"id": "dz_dm", "source": "deezer", "title": "Demons", "artist": "Imagine Dragons", "duration": 177}))
            self.assertGreater(score_fn(alive_cand, "Alive", "Pearl Jam", 340), 10.0)
            self.assertGreater(score_fn(demons_cand, "Demons", "Imagine Dragons", 177), 10.0)

        self.assertEqual(classify_youtube_version("Bring Me To Life (Synthesis)", "Evanescence"), "Orquestal / Synthesis")
        self.assertEqual(classify_youtube_version("Bring Me To Life (2002 Demo)", "Evanescence"), "Demo")
        self.assertEqual(classify_youtube_version("Bring Me To Life (Remastered 2023)", "Evanescence - Topic"), "Audio Oficial")

        # 2. Exportify / TXT CSV parsing (Desktop + Android parity)
        sample_csv = (
            "\ufeffTrack Name,Artist Name(s),Album Name,Duration (ms)\n"
            "Bring Me To Life,Evanescence,Fallen,235000\n"
            "Instant Crush,Daft Punk;Julian Casablancas,Random Access Memories,337000\n"
        )
        with patch.object(self.engine, "_deezer_get", new=AsyncMock(return_value=None)), patch.object(
            self.engine, "_itunes_search", new=AsyncMock(return_value=[])
        ):
            parsed = asyncio.run(self.engine.extract_playlist_from_csv(sample_csv, "Exportify Test", limit=300))
            self.assertEqual(len(parsed["tracks"]), 2)
            self.assertEqual(parsed["tracks"][0]["title"], "Bring Me To Life")
            self.assertEqual(parsed["tracks"][0]["duration"], 235)
            self.assertEqual(parsed["tracks"][1]["artist"], "Daft Punk, Julian Casablancas")

        # 3. Pinned source persistence + FastAPI endpoints (/api/tracks/source, /api/playlists/import-csv, /api/settings)
        self.db.upsert_track(tr_bmtl)
        self.db.set_pinned_source(tr_bmtl["id"], "Yhwal9i1uyw", "Bring Me To Life (Remastered 2023)")
        pin = self.db.get_pinned_source(tr_bmtl["id"])
        self.assertIsNotNone(pin)
        self.assertEqual(pin["youtube_id"], "Yhwal9i1uyw")

        with patch.object(server, "db", self.db), patch.object(server, "engine", self.engine):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache_tmp:
                with patch.object(server, "AUDIO_CACHE_DIR", Path(cache_tmp)):
                    client = TestClient(server.app)
                    r_src = client.post(
                        "/api/tracks/source",
                        json={"track": tr_bmtl, "youtube_id": "3YxaaGgTQYM", "resolved_title": "Official HD Music Video"},
                    )
                    self.assertEqual(r_src.status_code, 200)
                    self.assertEqual(self.db.get_pinned_source(tr_bmtl["id"])["youtube_id"], "3YxaaGgTQYM")

                    r_set = client.post(
                        "/api/settings",
                        json={"censorship_filter": True, "audio_cache_mb": 500, "audio_output_id": "speaker"},
                    )
                    self.assertEqual(r_set.status_code, 200)
                    self.assertTrue(r_set.json()["settings"]["censorship_filter"])
                    self.assertEqual(r_set.json()["settings"]["audio_cache_mb"], 500)
                    self.assertEqual(r_set.json()["settings"]["audio_output_id"], "speaker")

                    with patch.object(self.engine, "_deezer_get", new=AsyncMock(return_value=None)), patch.object(
                        self.engine, "_itunes_search", new=AsyncMock(return_value=[])
                    ):
                        r_csv = client.post(
                            "/api/playlists/import-csv",
                            json={"content": "1. Evanescence - Bring Me To Life\n2. Muse - Uprising", "name": "Rock Mix"},
                        )
                        self.assertEqual(r_csv.status_code, 200)
                        self.assertEqual(r_csv.json()["imported_count"], 2)
                        self.assertEqual(r_csv.json()["playlist"]["name"], "Rock Mix")

        # 4. Android MobileDB parity for pinned_sources & CSV parsing
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            st = Path(tmpdir) / "static"
            st.mkdir()
            mapp = mobile_backend.MobileAppState(Path(tmpdir), st, None)
            mapp.db.upsert_track(tr_bmtl)
            mapp.db.set_pinned_source(tr_bmtl["id"], "Yhwal9i1uyw", "Studio")
            self.assertEqual(mapp.db.get_pinned_source(tr_bmtl["id"])["youtube_id"], "Yhwal9i1uyw")
            with patch.object(mapp, "_dz_get", return_value=None):
                m_csv = mapp.extract_playlist_from_csv("Evanescence - Bring Me To Life\nLinkin Park - Numb", "Mob CSV", limit=300)
                self.assertEqual(len(m_csv["tracks"]), 2)
            mapp.db.close()

    def test_block1_optimizations(self) -> None:
        import asyncio
        import hashlib
        from dsoundpro import downloader as dl_mod

        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        # 1. Batch playlist insertion (Desktop + MobileDB)
        batch_tracks = [_mk_track(f"dz_b_{i}", f"Artist {i}", f"Track {i}") for i in range(15)]
        pl = self.db.create_playlist("Batch Test", "15 tracks")
        full = self.db.add_tracks_to_playlist_batch(pl["id"], batch_tracks)
        self.assertEqual(len(full["tracks"]), 15)
        self.assertEqual(full["tracks"][0]["id"], "dz_b_0")
        self.assertEqual(full["tracks"][14]["id"], "dz_b_14")

        # 2. pinned_sources + auto_offline preserved in export/import snapshot
        self.db.set_playlist_auto_offline(pl["id"], True)
        self.db.set_pinned_source("dz_b_0", "Yhwal9i1uyw", "Pinned Studio")
        snap = self.db.export_profile_snapshot()
        self.assertTrue(any(p.get("auto_offline") for p in snap["playlists"] if p["name"] == "Batch Test"))
        self.assertTrue(any(ps["track_id"] == "dz_b_0" and ps["youtube_id"] == "Yhwal9i1uyw" for ps in snap["pinned_sources"]))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp2:
            db2 = Database(Path(tmp2) / "restore.db")
            db2.import_profile_snapshot(snap)
            self.assertEqual(db2.get_pinned_source("dz_b_0")["youtube_id"], "Yhwal9i1uyw")
            pl2 = next(p for p in db2.list_playlists() if p["name"] == "Batch Test")
            self.assertTrue(bool(db2.get_playlist(pl2["id"])["auto_offline"]))
            self.assertEqual(len(db2.get_playlist(pl2["id"])["tracks"]), 15)
            db2.close()

        # 3. Downloader reuses audio_cache & pinned_sources without invoking yt-dlp
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dl_tmp:
            data_dir = Path(dl_tmp) / "data"
            dl_dir = Path(dl_tmp) / "downloads"
            cache_dir = data_dir / "audio_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            dl_dir.mkdir(parents=True, exist_ok=True)
            tr_c = _mk_track("dz_cache_dl", "Cache Artist", "Cached Song")
            self.db.upsert_track(tr_c)
            ckey = hashlib.sha256(b"dz_cache_dl:0").hexdigest()[:32]
            (cache_dir / f"{ckey}.m4a").write_bytes(b"FAKE_M4A" * 3000)

            dm = dl_mod.DownloadManager(self.db)
            called = {"ffmpeg": False}

            def _fake_sub(*args, **kwargs):
                called["ffmpeg"] = True
                Path(args[0][-1]).write_bytes(b"MP3OUT")
                return type("R", (), {"returncode": 0})()

            with patch.object(dl_mod, "DATA_DIR", data_dir), patch.object(
                dl_mod, "DOWNLOADS_DIR", dl_dir
            ), patch.object(dl_mod, "get_ffmpeg_path", return_value="ffmpeg"), patch.object(
                dl_mod.subprocess, "run", side_effect=_fake_sub
            ), patch.object(
                dl_mod.yt_dlp, "YoutubeDL", side_effect=AssertionError("Should NOT call yt_dlp when cached")
            ), patch.object(dm, "_download_cover_jpeg", return_value=None), patch.object(
                dm, "_embed_metadata", return_value=None
            ):
                job = {"format": "mp3", "bitrate": "320", "status": "queued", "progress": 0, "message": ""}
                dm._download_sync(tr_c, job)
                self.assertTrue(called["ffmpeg"])
                self.assertEqual(job["status"], "completed")

        # 4. In-flight resolve lock deduplicates concurrent resolve_stream calls
        calls = {"n": 0}

        def _slow_yt(qid, is_vid):
            calls["n"] += 1
            return {"url": "https://cdn.example.com/a.m4a", "mime": "audio/mp4", "youtube_id": "v1", "resolved_title": "Test", "duration": 200, "headers": {}, "expires_at": 9999999999.0}

        async def _run_concurrent():
            tr_lk = _mk_track("dz_lock_test", "Artist", "Title", youtube_id="v1")
            with patch.object(self.engine, "_resolve_yt_audio_sync", side_effect=_slow_yt), patch(
                "dsoundpro.music_engine.is_resolved_audio_mismatched", return_value=False
            ):
                await asyncio.gather(self.engine.resolve_stream(tr_lk), self.engine.resolve_stream(tr_lk))

        asyncio.run(_run_concurrent())
        self.assertEqual(calls["n"], 1)

        # 5. Android lazy _get_yt_dlp + MobileDB batch insert & backup parity
        self.assertTrue(callable(mobile_backend._get_yt_dlp))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_m:
            mdb = mobile_backend.MobileDB(Path(tmp_m) / "m_b1.db")
            mpl = mdb.create_playlist("Mob Batch", "")
            mfull = mdb.add_playlist_tracks_batch(mpl["id"], batch_tracks)
            self.assertEqual(len(mfull["tracks"]), 15)
            mdb.set_pinned_source("dz_b_0", "Yhwal9i1uyw", "Studio")
            msnap = mdb.export_profile_snapshot()
            self.assertEqual(msnap["pinned_sources"][0]["youtube_id"], "Yhwal9i1uyw")
            mdb.close()

    def test_block3_definitive_features(self) -> None:
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend

        # 1. Desktop Smart Playlists + Metadata Editor
        t_a = _mk_track("dz_sm_1", "Arctic Monkeys", "Do I Wanna Know?")
        self.db.record_play(t_a)
        self.db.record_play(t_a)
        self.db.toggle_like(t_a)
        smarts = self.db.get_smart_playlists()
        self.assertEqual(len(smarts), 4)
        self.assertTrue(any(sp["id"] == "smart-top-month" and len(sp["tracks"]) >= 1 for sp in smarts))

        updated_meta = self.db.update_track_metadata("dz_sm_1", "Do I Wanna Know (Edited)", "Arctic Monkeys AM", "AM Deluxe")
        self.assertEqual(updated_meta["title"], "Do I Wanna Know (Edited)")
        self.assertEqual(updated_meta["album"], "AM Deluxe")

        # 2. FastAPI endpoints: /api/smart-playlists, /api/playlists/{id}/tracks/batch, /api/tracks/{id}/metadata, /api/downloads/job/{id}
        pl = self.db.create_playlist("Queue Save", "")
        t_b = _mk_track("dz_sm_2", "Muse", "Hysteria")
        with patch.object(server, "db", self.db), patch.object(server, "engine", self.engine):
            client = TestClient(server.app)
            r_sm = client.get("/api/smart-playlists")
            self.assertEqual(r_sm.status_code, 200)
            self.assertEqual(len(r_sm.json()["smart_playlists"]), 4)

            r_batch = client.post(f"/api/playlists/{pl['id']}/tracks/batch", json={"tracks": [t_a, t_b]})
            self.assertEqual(r_batch.status_code, 200)
            self.assertEqual(r_batch.json()["added_count"], 2)
            self.assertEqual(len(r_batch.json()["playlist"]["tracks"]), 2)

            r_meta = client.put(f"/api/tracks/{t_a['id']}/metadata", json={"title": "Edited 2", "artist": "AM", "album": "AM"})
            self.assertEqual(r_meta.status_code, 200)
            self.assertEqual(r_meta.json()["track"]["title"], "Edited 2")

            server.downloader.jobs["dz_err_job"] = {"track_id": "dz_err_job", "status": "error", "progress": 10}
            r_del_job = client.delete("/api/downloads/job/dz_err_job")
            self.assertEqual(r_del_job.status_code, 200)
            self.assertTrue(r_del_job.json()["dismissed"])
            self.assertIsNone(server.downloader.get_job("dz_err_job"))

        # 3. Android MobileDB parity for get_smart_playlists & update_track_metadata
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob_b3.db")
            mdb.record_play(t_a)
            mdb.toggle_like(t_a)
            ms = mdb.get_smart_playlists()
            self.assertEqual(len(ms), 4)
            m_up = mdb.update_track_metadata(t_a["id"], "Mob Title", "Mob Artist", "Mob Album")
            self.assertEqual(m_up["title"], "Mob Title")
            mdb.close()

    def test_offline_embedded_cover_extraction(self) -> None:
        from mutagen.id3 import APIC, ID3

        fake_jpeg = b"\xff\xd8\xff\xe0" + (b"\x00" * 256) + b"\xff\xd9"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp = Path(tmpdir)
            dl_dir = tmp / "downloads"
            cov_dir = tmp / "covers"
            dl_dir.mkdir()
            cov_dir.mkdir()
            mp3_path = dl_dir / "offline_song.mp3"
            mp3_path.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 512)
            tags = ID3()
            tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=fake_jpeg))
            tags.save(str(mp3_path), v2_version=3)

            tr = _mk_track("dz_off_cov_1", "Offline Artist", "Offline Song")
            self.db.upsert_track(tr)
            self.db.mark_track_downloaded("dz_off_cov_1", str(mp3_path), "mp3", mp3_path.stat().st_size)

            with patch.object(server, "db", self.db), patch.object(server, "DOWNLOADS_DIR", dl_dir), patch.object(
                server, "UPLOADS_DIR", dl_dir
            ), patch.object(server, "COVERS_DIR", cov_dir):
                client = TestClient(server.app)
                r = client.get("/api/tracks/dz_off_cov_1/cover")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.content, fake_jpeg)
                self.assertTrue((cov_dir / "dz_off_cov_1.jpg").is_file())

            # Android external scanned music (/storage/emulated/0/...) cover extraction parity
            mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
            if str(mobile_dir) not in sys.path:
                sys.path.insert(0, str(mobile_dir))
            import mobile_backend

            ext_dir = tmp / "ext_music"
            ext_dir.mkdir()
            ext_mp3 = ext_dir / "external_song.mp3"
            ext_mp3.write_bytes(mp3_path.read_bytes())

            fake_app = type("FakeApp", (), {"covers_dir": cov_dir, "downloads_dir": dl_dir, "uploads_dir": dl_dir})()
            with patch.object(mobile_backend, "APP", fake_app), patch.object(
                mobile_backend, "_is_path_within", return_value=True
            ):
                cov_out = mobile_backend.DSoundHandler._ensure_local_track_cover(
                    {"id": "local:abc123def456", "local_path": str(ext_mp3), "cover_url": ""}
                )
                self.assertIsNotNone(cov_out)
                self.assertEqual(cov_out.read_bytes(), fake_jpeg)

    def test_ytdlp_self_updater_and_date_version(self) -> None:
        import io
        import re
        import zipfile
        import build_apk
        import build_exe
        from dsoundpro import ytdlp_updater

        # 1. Version format must be Vyyyy.mm.dd
        exe_ver = build_exe.compute_date_version()
        apk_ver, apk_code = build_apk.compute_date_version()
        self.assertRegex(exe_ver, r"^V\d{4}\.\d{2}\.\d{2}$")
        self.assertEqual(exe_ver, apk_ver)
        self.assertGreater(apk_code, 200000)

        # 2. Version comparator
        self.assertTrue(ytdlp_updater.is_newer_version("2026.12.20", "2026.12.12"))
        self.assertFalse(ytdlp_updater.is_newer_version("2026.12.12", "2026.12.12"))

        # 3. Safe wheel extraction + zip-slip blocking
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("yt_dlp/__init__.py", "YoutubeDL = object\n")
            zf.writestr("yt_dlp/version.py", "__version__ = '2099.01.01'\n")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            dest = Path(tmpdir) / "override"
            ytdlp_updater._safe_extract_ytdlp_wheel(buf.getvalue(), dest)
            self.assertTrue((dest / "yt_dlp" / "__init__.py").is_file())

            # Zip-slip attempt must raise ValueError
            bad_buf = io.BytesIO()
            with zipfile.ZipFile(bad_buf, "w") as zf:
                zf.writestr("yt_dlp/../../evil.py", "print('x')")
            with self.assertRaises(ValueError):
                ytdlp_updater._safe_extract_ytdlp_wheel(bad_buf.getvalue(), Path(tmpdir) / "bad")

    def test_polish_folder_filter_sync_likes_self_sync_and_spotify_matching(self) -> None:
        mobile_dir = ROOT / "android_app" / "app" / "src" / "main" / "python"
        if str(mobile_dir) not in sys.path:
            sys.path.insert(0, str(mobile_dir))
        import mobile_backend
        from dsoundpro.music_engine import MusicEngine

        # 1. Android local folder filter blocks WhatsApp/Recordings by default and respects chosen folders
        self.assertFalse(mobile_backend._is_local_path_allowed("/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Audio/AUD-1.opus", None, skip_noise=True))
        self.assertTrue(mobile_backend._is_local_path_allowed("/storage/emulated/0/Music/Rock/song.mp3", None, skip_noise=True))
        self.assertTrue(mobile_backend._is_local_path_allowed("/storage/emulated/0/Music/song.mp3", ["/storage/emulated/0/Music"]))
        self.assertFalse(mobile_backend._is_local_path_allowed("/storage/emulated/0/Download/voice.mp3", ["/storage/emulated/0/Music"]))

        # 2. MobileDB prunes unselected local tracks while keeping Music tracks
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            mdb = mobile_backend.MobileDB(Path(tmpdir) / "mob_fold.db")
            mdb.upsert_track({"id": "local:wa1", "title": "Nota de voz", "artist": "WA", "source": "local", "local_path": "/storage/emulated/0/WhatsApp/Media/WhatsApp Audio/a.mp3", "is_downloaded": True, "is_local_import": True})
            mdb.upsert_track({"id": "local:mu1", "title": "Mi Cancion", "artist": "Artista", "source": "local", "local_path": "/storage/emulated/0/Music/b.mp3", "is_downloaded": True, "is_local_import": True})
            pruned = mdb.prune_unselected_local_tracks(["/storage/emulated/0/Music"])
            self.assertEqual(pruned, 1)
            self.assertIsNone(mdb.get_track("local:wa1"))
            self.assertIsNotNone(mdb.get_track("local:mu1"))

            # 3. Likes export & import preserve likes + liked_track_ids
            t1 = _mk_track("dz_lk_1", "Tame Impala", "Let It Happen")
            t2 = _mk_track("dz_lk_2", "Daft Punk", "Instant Crush")
            mdb.toggle_like(t1)
            mdb.toggle_like(t2)
            snap = mdb.export_profile_snapshot()
            self.assertEqual(len(snap["likes"]), 2)
            self.assertEqual(set(snap["liked_track_ids"]), {"dz_lk_1", "dz_lk_2"})

            mdb2 = mobile_backend.MobileDB(Path(tmpdir) / "mob_dest.db")
            res = mdb2.import_profile_snapshot(snap)
            self.assertEqual(res["likes_imported"], 2)
            self.assertEqual(mdb2.get_liked_ids(), {"dz_lk_1", "dz_lk_2"})
            mdb.close()
            mdb2.close()

        # 4. Self-sync blocking on Desktop (/api/sync/pull rejects loopback and matching device_id)
        self.assertTrue(server._is_self_sync_url("http://127.0.0.1:8765", 8765))
        self.assertTrue(server._is_self_sync_url("http://localhost:8765", 8765))
        with patch.object(server, "db", self.db):
            client = TestClient(server.app)
            r_self = client.post("/api/sync/pull", json={"server_url": "http://127.0.0.1:8765", "token": "abc"})
            self.assertEqual(r_self.status_code, 400)
            self.assertIn("consigo mismo", r_self.json()["detail"].lower())

        # 5. Spotify catalog matcher rejects karaoke/wrong artist and selects real cover match
        good = {"id": "dz_1", "title": "Bring Me To Life", "artist": "Evanescence", "album": "Fallen", "duration": 236, "cover_url": "https://cdn.example/fallen.jpg"}
        karaoke = {"id": "dz_2", "title": "Bring Me To Life (Karaoke Tribute)", "artist": "Karaoke Stars", "album": "Hits", "duration": 236, "cover_url": "https://cdn.example/k.jpg"}
        wrong = {"id": "dz_3", "title": "Completely Other Song", "artist": "Other Artist", "album": "Other", "duration": 200, "cover_url": "https://cdn.example/o.jpg"}
        self.assertGreater(MusicEngine._score_catalog_match(good, "Bring Me To Life", "Evanescence", 236), 70.0)
        self.assertLess(MusicEngine._score_catalog_match(karaoke, "Bring Me To Life", "Evanescence", 236), 0.0)
        self.assertLess(MusicEngine._score_catalog_match(wrong, "Bring Me To Life", "Evanescence", 236), 0.0)

        # 6. /api/for-you supports refresh=1 & exclude=... to return fresh recommendations
        pool = [_mk_track(f"dz_fy_{i}", f"Artist {i % 5}", f"Track {i}") for i in range(1, 16)]
        self.db.toggle_like(pool[0])

        async def _fake_pool(_seed):
            return [{"track": t, "signal": "artist_radio", "rank": i} for i, t in enumerate(pool)]

        with patch.object(server, "db", self.db), patch.object(server, "radio", self.radio), patch.object(
            self.radio, "_gather_candidate_pool", side_effect=_fake_pool
        ):
            client = TestClient(server.app)
            r1 = client.get("/api/for-you?limit=6")
            self.assertEqual(r1.status_code, 200)
            ids1 = [t["id"] for t in r1.json()["tracks"]]
            self.assertEqual(len(ids1), 6)

            r2 = client.get(f"/api/for-you?limit=6&refresh=1&exclude={','.join(ids1)}")
            self.assertEqual(r2.status_code, 200)
            ids2 = [t["id"] for t in r2.json()["tracks"]]
            self.assertEqual(len(ids2), 6)
            self.assertEqual(len(set(ids1) & set(ids2)), 0)

            # 7. Bloque A: SettingsUpdate persists auto_update_ytdlp & Desktop /api/local/folders works
            r_set = client.post("/api/settings", json={"auto_update_ytdlp": False})
            self.assertEqual(r_set.status_code, 200)
            self.assertFalse(r_set.json()["settings"]["auto_update_ytdlp"])
            r_fld = client.get("/api/local/folders")
            self.assertEqual(r_fld.status_code, 200)
            self.assertIn("folders", r_fld.json())


if __name__ == "__main__":
    unittest.main()
