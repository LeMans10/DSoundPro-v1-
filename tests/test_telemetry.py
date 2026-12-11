"""Unit tests for DSoundPro Telemetry module (PII scrubbing, beta/prod channels, opt-out, endpoints)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from dsoundpro import telemetry


class TestTelemetryScrubbingAndConfig(unittest.TestCase):
    def test_scrub_text_redacts_paths_and_tokens(self) -> None:
        raw = (
            "Error at /home/gardic/Documentos/DSoundPro/file.mp3 "
            "and C:\\Users\\JuanPerez\\Music\\song.mp3 "
            "url=http://192.168.1.5:8765/?token=SECRET_TOK_123 "
            "Bearer abc.def.ghi cookie=dsoundpro_session=SESS999"
        )
        cleaned = telemetry.scrub_text(raw)
        self.assertNotIn("gardic", cleaned)
        self.assertNotIn("JuanPerez", cleaned)
        self.assertNotIn("SECRET_TOK_123", cleaned)
        self.assertNotIn("abc.def.ghi", cleaned)
        self.assertNotIn("SESS999", cleaned)
        self.assertIn("/home/<USER>", cleaned)
        self.assertIn("C:\\Users\\<USER>", cleaned)
        self.assertIn("token=<REDACTED>", cleaned)

    def test_scrub_event_removes_ip_cookies_and_sensitive_headers(self) -> None:
        event = {
            "user": {"id": "anon-uuid", "ip_address": "1.2.3.4", "email": "a@b.com"},
            "request": {
                "cookies": {"dsoundpro_session": "xyz"},
                "headers": {"X-DSound-Token": "top-secret", "User-Agent": "Mozilla/5.0"},
                "env": {"REMOTE_ADDR": "192.168.1.10"},
            },
            "message": "Failed loading /home/alice/downloads/x.mp3",
        }
        cleaned = telemetry.scrub_event(event)
        self.assertEqual(cleaned["user"], {"id": "anon-uuid"})
        self.assertNotIn("cookies", cleaned["request"])
        self.assertNotIn("REMOTE_ADDR", cleaned["request"]["env"])
        self.assertEqual(cleaned["request"]["headers"]["X-DSound-Token"], "<REDACTED>")
        self.assertNotIn("alice", cleaned["message"])

    def test_disabled_telemetry_does_not_forward_events(self) -> None:
        status = telemetry.configure_telemetry(enabled=False, dsn="https://key@telemetry.example.com/1", install_id="test-id")
        self.assertFalse(status["enabled"])
        self.assertFalse(status["configured"])
        self.assertIsNone(telemetry.capture_frontend_event({"message": "boom"}))
        self.assertIsNone(telemetry.capture_bug_report("audio", "no sound", {}))
        res = telemetry.send_test_event()
        self.assertFalse(res["ok"])

    def test_invalid_dsn_does_not_initialize(self) -> None:
        status = telemetry.configure_telemetry(enabled=True, dsn="not-a-valid-dsn", install_id="test-id")
        self.assertTrue(status["enabled"])
        self.assertFalse(status["configured"])

    def test_valid_dsn_initializes_and_captures_when_enabled(self) -> None:
        # Use a syntactically valid DSN with a dummy transport or mock sentry_sdk if installed
        try:
            import sentry_sdk  # noqa: F401
        except ImportError:
            self.skipTest("sentry-sdk not installed in this environment")

        with patch("sentry_sdk.init") as mock_init, patch("sentry_sdk.capture_message", return_value="evt-123") as mock_cap, patch("sentry_sdk.flush"):
            status = telemetry.configure_telemetry(
                enabled=True,
                dsn="https://publickey@telemetry.example.com/1",
                install_id="anon-1234",
            )
            self.assertTrue(status["enabled"])
            self.assertTrue(status["configured"])
            mock_init.assert_called_once()

            eid = telemetry.capture_frontend_event({
                "category": "audio_playback",
                "error_type": "MEDIA_ERR_DECODE",
                "message": "Decode error in /home/secretuser/track.mp3",
                "breadcrumbs": [{"category": "ui", "message": "play clicked"}],
            })
            self.assertEqual(eid, "evt-123")
            mock_cap.assert_called_once()
            sent_msg = mock_cap.call_args[0][0]
            self.assertNotIn("secretuser", sent_msg)

        # Clean up state
        telemetry.configure_telemetry(enabled=False, dsn="", install_id="anon-1234")


if __name__ == "__main__":
    unittest.main()
