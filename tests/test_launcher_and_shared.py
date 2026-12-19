"""Unit tests for launcher (run.py) and shared Python sync (build_apk.py)."""

from __future__ import annotations

import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import build_apk
import run


class TestFindAvailablePort(unittest.TestCase):
    def test_skips_already_bound_port_and_returns_next(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                blocker.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            blocker.bind(("0.0.0.0", 0))
            blocker.listen(1)
            occupied_port = blocker.getsockname()[1]

            chosen = run.find_available_port(occupied_port, max_tries=20)

            self.assertNotEqual(chosen, occupied_port)
            self.assertGreater(chosen, occupied_port)
            self.assertLess(chosen, occupied_port + 20)


class TestMainBrowserFallback(unittest.TestCase):
    def test_creates_fresh_uvicorn_server_when_native_app_returns_false(self) -> None:
        created_servers: list[mock.MagicMock] = []
        browser_opened = threading.Event()
        stop_tray_mock = mock.MagicMock()

        def _make_server(config: object) -> mock.MagicMock:
            srv = mock.MagicMock(name=f"UvicornServer#{len(created_servers) + 1}")
            srv.config = config
            srv.should_exit = False
            created_servers.append(srv)
            return srv

        def _fake_open_desktop(url: str, *args: object, **kwargs: object) -> None:
            browser_opened.set()

        with (
            mock.patch.object(sys, "argv", ["run.py"]),
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(run, "ensure_directories") as mock_ensure_dirs,
            mock.patch.object(run, "ensure_app_icons") as mock_ensure_icons,
            mock.patch.object(run, "find_available_port", return_value=18765),
            mock.patch.object(run, "print_banner"),
            mock.patch.object(run, "_run_native_windows_app", return_value=False) as mock_native,
            mock.patch.object(run, "open_desktop_window", side_effect=_fake_open_desktop) as mock_open,
            mock.patch.object(run, "start_windows_system_tray", return_value=stop_tray_mock) as mock_tray,
            mock.patch.object(run.uvicorn, "Server", side_effect=_make_server) as mock_server_cls,
        ):
            run.main()
            self.assertTrue(browser_opened.wait(timeout=2.0), "open_desktop_window was not called")

        mock_ensure_dirs.assert_called_once()
        mock_ensure_icons.assert_called_once()
        mock_native.assert_called_once()
        mock_open.assert_called_once_with("http://localhost:18765")
        mock_tray.assert_called_once()
        stop_tray_mock.assert_called_once()

        self.assertEqual(mock_server_cls.call_count, 2)
        self.assertEqual(len(created_servers), 2)
        first_server, second_server = created_servers
        self.assertIsNot(first_server, second_server)
        self.assertTrue(first_server.should_exit)
        first_server.run.assert_called_once()
        second_server.run.assert_called_once()


class TestSyncSharedPython(unittest.TestCase):
    def test_copies_security_py_cleanly_with_identical_contents(self) -> None:
        source_security = build_apk.ROOT / "dsoundpro" / "security.py"
        self.assertTrue(source_security.is_file())

        with tempfile.TemporaryDirectory() as tmp_dir:
            dst_dir = Path(tmp_dir) / "dsoundpro_shared"
            dst_dir.mkdir(parents=True, exist_ok=True)
            stale_file = dst_dir / "stale_module.py"
            stale_file.write_text("# stale\n", encoding="utf-8")

            with mock.patch.object(build_apk, "SHARED_PYTHON_DST", dst_dir):
                build_apk.sync_shared_python()

            self.assertFalse(stale_file.exists())
            self.assertTrue((dst_dir / "__init__.py").is_file())
            copied_security = dst_dir / "security.py"
            self.assertTrue(copied_security.is_file())
            self.assertEqual(copied_security.read_bytes(), source_security.read_bytes())


if __name__ == "__main__":
    unittest.main()
