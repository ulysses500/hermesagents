import platform
import unittest

from _server import FixtureServer
from _support import settings

from wsp.engine.fetch import fetch_http, looks_like_js_shell, browser_headers
from wsp.engine.security import ScrapeError


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FixtureServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def test_fetches_html_and_sets_browser_headers(self):
        result = fetch_http(self.server.base + "/", settings())
        self.assertTrue(result.ok)
        self.assertIn("Shop page one", result.text)
        self.assertEqual(result.engine, "curl_cffi")
        request = next(req for req in self.server.requests if req[1] == "/")
        ua = request[2].get("user-agent", "")
        self.assertIn("Chrome/", ua)
        self.assertNotIn("WebScraper", ua)
        self.assertIn("text/html", request[2].get("accept", ""))

    def test_follows_same_host_redirect(self):
        result = fetch_http(self.server.base + "/redirect-ok", settings())
        self.assertTrue(result.ok)
        self.assertIn("Shop page two", result.text)
        self.assertEqual(len(result.redirects), 1)

    def test_rejects_redirect_to_file_scheme(self):
        with self.assertRaises(ScrapeError) as ctx:
            fetch_http(self.server.base + "/redirect-file", settings())
        self.assertIn(ctx.exception.code, {"invalid_scheme", "private_host"})

    def test_rejects_redirect_to_private_host_when_not_allowed(self):
        config = settings(allow_private=False)
        with self.assertRaises(ScrapeError):
            fetch_http(self.server.base + "/redirect-ok", config)

    def test_rejects_non_html_content_type(self):
        with self.assertRaises(ScrapeError) as ctx:
            fetch_http(self.server.base + "/image", settings())
        self.assertEqual(ctx.exception.code, "unsupported_content_type")

    def test_enforces_size_cap(self):
        with self.assertRaises(ScrapeError) as ctx:
            fetch_http(self.server.base + "/large", settings(max_bytes=1000))
        self.assertEqual(ctx.exception.code, "response_too_large")

    def test_ssrf_blocks_loopback_without_opt_in(self):
        with self.assertRaises(ScrapeError) as ctx:
            fetch_http(self.server.base + "/", settings(allow_private=False))
        self.assertEqual(ctx.exception.code, "private_host")

    def test_robots_disallow(self):
        with self.assertRaises(ScrapeError) as ctx:
            fetch_http(self.server.base + "/blocked", settings(respect_robots=True))
        self.assertEqual(ctx.exception.code, "robots_blocked")

    def test_js_shell_detection(self):
        self.assertTrue(looks_like_js_shell('<html><script src="a"></script><script src="b"></script><script src="c"></script><script src="d"></script><div id="root"></div></html>'))
        self.assertFalse(looks_like_js_shell("<html><body><p>" + "word " * 500 + "</p></body></html>"))

    def test_browser_headers_are_consistent(self):
        config = settings()
        headers = browser_headers(config, "https://example.com/")
        self.assertIn("Chrome/", headers["User-Agent"])
        self.assertEqual(headers["sec-ch-ua-mobile"], "?0")
        expected = {"Darwin": '"macOS"', "Windows": '"Windows"'}.get(platform.system(), '"Linux"')
        self.assertEqual(headers["sec-ch-ua-platform"], expected)
        self.assertNotIn("HeadlessChrome", headers["User-Agent"])


if __name__ == "__main__":
    unittest.main()
