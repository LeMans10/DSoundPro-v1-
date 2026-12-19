import io
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from dsoundpro import server
from dsoundpro.downloader import DownloadManager
from dsoundpro.security import is_safe_external_url

_ANDROID_PY_DIR = str(
    Path(__file__).resolve().parent.parent / "android_app" / "app" / "src" / "main" / "python"
)
if _ANDROID_PY_DIR not in sys.path:
    sys.path.insert(0, _ANDROID_PY_DIR)

import mobile_backend  # noqa: E402


def _make_tiny_png_bytes() -> bytes:
    img = Image.new("RGB", (4, 4), color=(10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestSecurityExternalUrl(unittest.TestCase):
    def test_rejects_private_loopback_local_and_non_https(self):
        blocked = [
            "http://example.com/image.jpg",
            "ftp://example.com/image.jpg",
            "https://localhost/admin",
            "https://127.0.0.1/secret",
            "https://[::1]/secret",
            "https://10.0.0.1/internal",
            "https://192.168.1.10/internal",
            "https://172.16.0.5/internal",
            "https://169.254.169.254/latest/meta-data",
            "https://myprinter.local/status",
        ]
        for url in blocked:
            with self.subTest(url=url):
                self.assertFalse(is_safe_external_url(url))

    def test_rejects_dns_resolving_to_private_or_loopback(self):
        with patch(
            "dsoundpro.security.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))],
        ):
            self.assertFalse(is_safe_external_url("https://rebind.example.com/cover.jpg"))

        with patch(
            "dsoundpro.security.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 0))],
        ):
            self.assertFalse(is_safe_external_url("https://lan.example.com/cover.jpg"))

    def test_fail_closed_on_unresolvable_hostname(self):
        with patch(
            "dsoundpro.security.socket.getaddrinfo",
            side_effect=socket.gaierror("Name or service not known"),
        ):
            self.assertFalse(is_safe_external_url("https://nonexistent.invalid/cover.jpg"))

    def test_allows_public_ip_resolution(self):
        with patch(
            "dsoundpro.security.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        ):
            self.assertTrue(is_safe_external_url("https://cdn.example.com/cover.jpg"))


class TestMobileBackendExternalUrl(unittest.TestCase):
    def test_rejects_dns_resolving_to_private_or_loopback(self):
        with patch(
            "mobile_backend.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))],
        ):
            self.assertFalse(
                mobile_backend._is_safe_external_url("https://rebind.example.com/cover.jpg")
            )

        with patch(
            "mobile_backend.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 0))],
        ):
            self.assertFalse(
                mobile_backend._is_safe_external_url("https://internal.example.com/cover.jpg")
            )

    def test_fail_closed_on_unresolvable_hostname(self):
        with patch(
            "mobile_backend.socket.getaddrinfo",
            side_effect=socket.gaierror("DNS failure"),
        ):
            self.assertFalse(
                mobile_backend._is_safe_external_url("https://nonexistent.invalid/cover.jpg")
            )

    def test_allows_public_ip_resolution(self):
        with patch(
            "mobile_backend.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        ):
            self.assertTrue(
                mobile_backend._is_safe_external_url("https://cdn.example.com/cover.jpg")
            )


class TestDownloaderRedirectSSRF(unittest.TestCase):
    def setUp(self):
        self.dm = DownloadManager(db=MagicMock())

    def test_blocks_redirect_to_loopback_or_private_ip(self):
        requested_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested_urls.append(str(request.url))
            if request.url.host == "cdn.example.com":
                return httpx.Response(
                    302,
                    headers={"Location": "http://127.0.0.1/secret.jpg"},
                    request=request,
                )
            return httpx.Response(200, content=_make_tiny_png_bytes(), request=request)

        transport = httpx.MockTransport(handler)
        real_client = httpx.Client

        def fake_client(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client(*args, **kwargs)

        def fake_getaddrinfo(host, *args, **kwargs):
            if host == "cdn.example.com":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
            raise socket.gaierror("blocked")

        with (
            patch("dsoundpro.security.socket.getaddrinfo", side_effect=fake_getaddrinfo),
            patch("dsoundpro.downloader.httpx.Client", side_effect=fake_client),
        ):
            result = self.dm._download_cover_jpeg("https://cdn.example.com/cover.jpg")

        self.assertIsNone(result)
        self.assertEqual(requested_urls, ["https://cdn.example.com/cover.jpg"])

    def test_allows_safe_redirect_and_caps_redirect_hops(self):
        png_bytes = _make_tiny_png_bytes()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/start":
                return httpx.Response(302, headers={"Location": "/final.png"}, request=request)
            if request.url.path == "/final.png":
                return httpx.Response(200, content=png_bytes, request=request)
            if request.url.path.startswith("/loop"):
                return httpx.Response(302, headers={"Location": "/loop"}, request=request)
            return httpx.Response(404, request=request)

        transport = httpx.MockTransport(handler)
        real_client = httpx.Client

        def fake_client(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client(*args, **kwargs)

        with (
            patch(
                "dsoundpro.security.socket.getaddrinfo",
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
            ),
            patch("dsoundpro.downloader.httpx.Client", side_effect=fake_client),
        ):
            ok_jpeg = self.dm._download_cover_jpeg("https://cdn.example.com/start")
            too_many = self.dm._download_cover_jpeg("https://cdn.example.com/loop")

        self.assertIsNotNone(ok_jpeg)
        self.assertTrue(ok_jpeg.startswith(b"\xff\xd8"))
        self.assertIsNone(too_many)


class TestLanAuthMiddleware(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app, client=("192.168.1.50", 54321))
        self.token = server.SESSION_TOKEN

    def test_query_token_rejected_on_api_routes(self):
        resp_settings = self.client.get(f"/api/settings?token={self.token}")
        self.assertEqual(resp_settings.status_code, 401)

        resp_home = self.client.get(f"/api/home?token={self.token}")
        self.assertEqual(resp_home.status_code, 401)

    def test_root_query_token_sets_httponly_cookie_and_redirects(self):
        resp = self.client.get(f"/?token={self.token}", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers.get("location"), "/")
        set_cookie = resp.headers.get("set-cookie", "")
        self.assertIn(f"dsoundpro_session={self.token}", set_cookie)
        self.assertIn("httponly", set_cookie.lower())

    def test_header_and_cookie_tokens_allowed_on_api_routes(self):
        resp_header = self.client.get(
            "/api/settings", headers={"X-DSound-Token": self.token}
        )
        self.assertEqual(resp_header.status_code, 200)

        self.client.cookies.set("dsoundpro_session", self.token)
        resp_cookie = self.client.get("/api/settings")
        self.assertEqual(resp_cookie.status_code, 200)


if __name__ == "__main__":
    unittest.main()
