import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import dsoundpro.downloader as downloader_mod
from dsoundpro.downloader import DownloadManager

_ANDROID_PY_DIR = str(
    Path(__file__).resolve().parent.parent / "android_app" / "app" / "src" / "main" / "python"
)
if _ANDROID_PY_DIR not in sys.path:
    sys.path.insert(0, _ANDROID_PY_DIR)

import mobile_backend  # noqa: E402


def _make_fake_handler(range_header: str | None = None):
    handler = mobile_backend.DSoundHandler.__new__(mobile_backend.DSoundHandler)
    handler.headers = {"Range": range_header} if range_header is not None else {}
    handler.wfile = io.BytesIO()
    handler._status = None
    handler._sent_headers = {}
    handler._headers_ended = False

    def _send_response(code: int, message=None) -> None:
        handler._status = code

    def _send_header(key: str, value: str) -> None:
        handler._sent_headers[key] = value

    def _end_headers() -> None:
        handler._headers_ended = True

    handler.send_response = _send_response
    handler.send_header = _send_header
    handler.end_headers = _end_headers
    handler._send_security_headers = lambda: None
    handler._send_json = lambda payload, status=200: setattr(handler, "_status", status)
    return handler


class TestMobileBackendRange(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.sample_path = Path(self._tmp.name) / "sample.bin"
        self.sample_path.write_bytes(b"0123456789")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_standard_range_returns_206_and_exact_bytes(self) -> None:
        handler = _make_fake_handler("bytes=0-3")
        handler._serve_file_with_range(self.sample_path)
        self.assertEqual(handler._status, 206)
        self.assertEqual(handler._sent_headers.get("Content-Range"), "bytes 0-3/10")
        self.assertEqual(handler._sent_headers.get("Content-Length"), "4")
        self.assertEqual(handler.wfile.getvalue(), b"0123")

    def test_suffix_range_returns_last_bytes_with_206(self) -> None:
        handler = _make_fake_handler("bytes=-4")
        handler._serve_file_with_range(self.sample_path)
        self.assertEqual(handler._status, 206)
        self.assertEqual(handler._sent_headers.get("Content-Range"), "bytes 6-9/10")
        self.assertEqual(handler._sent_headers.get("Content-Length"), "4")
        self.assertEqual(handler.wfile.getvalue(), b"6789")

    def test_malformed_and_unsatisfiable_ranges_return_416(self) -> None:
        bad_ranges = [
            "bytes=abc-def",
            "bytes=10-12",
            "bytes=5-2",
            "bytes=-",
            "bytes=invalid",
        ]
        for rng in bad_ranges:
            with self.subTest(range_header=rng):
                handler = _make_fake_handler(rng)
                handler._serve_file_with_range(self.sample_path)
                self.assertEqual(handler._status, 416)
                self.assertEqual(handler._sent_headers.get("Content-Range"), "bytes */10")
                self.assertEqual(handler.wfile.getvalue(), b"")

    def test_connection_reset_error_caught_cleanly(self) -> None:
        handler = _make_fake_handler("bytes=0-9")
        handler.wfile = MagicMock()
        handler.wfile.write.side_effect = ConnectionResetError("connection reset by peer")
        # Should not raise
        handler._serve_file_with_range(self.sample_path)
        self.assertEqual(handler._status, 206)
        handler.wfile.write.assert_called_once()


class TestDownloaderCollisionAndMetadata(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_resolve_download_path_avoids_collision_for_different_track(self) -> None:
        downloads_dir = self.tmp_dir / "downloads"
        downloads_dir.mkdir()
        with patch.object(downloader_mod, "DOWNLOADS_DIR", downloads_dir):
            first = downloader_mod._resolve_download_path("Artist - Song", "mp3", "track_1", None)
            self.assertEqual(first, downloads_dir / "Artist - Song.mp3")

            first.write_bytes(b"track-1-audio")
            second = downloader_mod._resolve_download_path("Artist - Song", "mp3", "track_2", None)
            self.assertEqual(second, downloads_dir / "Artist - Song (2).mp3")

            second.write_bytes(b"track-2-audio")
            third = downloader_mod._resolve_download_path("Artist - Song", "mp3", "track_3", None)
            self.assertEqual(third, downloads_dir / "Artist - Song (3).mp3")

    def test_resolve_download_path_reuses_same_track_existing_path(self) -> None:
        downloads_dir = self.tmp_dir / "downloads"
        downloads_dir.mkdir()
        existing = downloads_dir / "Artist - Song.mp3"
        existing.write_bytes(b"existing-track-1")

        with patch.object(downloader_mod, "DOWNLOADS_DIR", downloads_dir):
            resolved = downloader_mod._resolve_download_path(
                "Artist - Song", "mp3", "track_1", str(existing)
            )
            self.assertEqual(resolved, existing)

    def test_embed_metadata_failure_logs_warning_and_sets_job_warning(self) -> None:
        downloads_dir = self.tmp_dir / "downloads"
        data_dir = self.tmp_dir / "data"
        covers_dir = self.tmp_dir / "covers"
        cache_dir = data_dir / "audio_cache"
        for d in (downloads_dir, data_dir, covers_dir, cache_dir):
            d.mkdir(parents=True, exist_ok=True)

        track_id = "trk_meta_fail"
        cache_key = hashlib.sha256(f"{track_id}:0".encode("utf-8")).hexdigest()[:32]
        cached_audio = cache_dir / f"{cache_key}.m4a"
        cached_audio.write_bytes(b"A" * 20000)

        db = MagicMock()
        db.get_settings.return_value = {"censorship_filter": False}
        db.get_pinned_source.return_value = None

        with (
            patch.object(downloader_mod, "DOWNLOADS_DIR", downloads_dir),
            patch.object(downloader_mod, "DATA_DIR", data_dir),
            patch.object(downloader_mod, "COVERS_DIR", covers_dir),
            patch.object(downloader_mod, "ensure_directories"),
            patch.object(downloader_mod, "get_ffmpeg_path", return_value="ffmpeg"),
        ):
            dm = DownloadManager(db)
            track = {
                "id": track_id,
                "artist": "Test Artist",
                "title": "Test Title",
                "cover_url": "",
            }
            job = {
                "track_id": track_id,
                "format": "mp3",
                "bitrate": "320",
                "status": "queued",
                "progress": 0,
                "message": "",
            }

            def _fake_ffmpeg(cmd, **kwargs):
                out_path = Path(cmd[-1])
                out_path.write_bytes(b"converted-mp3-data")
                proc = MagicMock()
                proc.returncode = 0
                return proc

            with (
                patch.object(downloader_mod.subprocess, "run", side_effect=_fake_ffmpeg),
                patch.object(dm, "_download_cover_jpeg", return_value=None),
                patch.object(dm, "_embed_metadata", side_effect=RuntimeError("corrupt ID3 tag")),
                self.assertLogs("dsoundpro.downloader", level="WARNING") as log_ctx,
            ):
                dm._download_sync(track, job)

            self.assertEqual(job["status"], "completed")
            self.assertIn("metadata_warning", job)
            self.assertIn("corrupt ID3 tag", job["metadata_warning"])
            self.assertTrue(any("corrupt ID3 tag" in msg for msg in log_ctx.output))
            self.assertTrue(Path(job["file_path"]).is_file())
            db.mark_track_downloaded.assert_called_once()


if __name__ == "__main__":
    unittest.main()
