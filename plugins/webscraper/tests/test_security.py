import unittest

from _support import settings

from wsp.engine.security import (
    DomainRateLimiter,
    ScrapeError,
    redact,
    redact_url,
    validate_url,
)


class UrlSecurityTests(unittest.TestCase):
    def test_blocks_private_and_local_targets(self):
        config = settings(allow_private=False)
        for url in (
            "http://127.0.0.1/",
            "http://localhost:8080/",
            "http://10.0.0.5/",
            "http://192.168.1.4/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "http://metadata.google.internal/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ScrapeError) as ctx:
                    validate_url(url, config)
                self.assertIn(ctx.exception.code, {"private_host", "invalid_port"})

    def test_rejects_non_http_and_userinfo(self):
        config = settings(allow_private=False)
        for url in ("file:///etc/passwd", "ftp://example.com/a", "javascript:alert(1)", "https://user:pass@example.com/"):
            with self.subTest(url=url):
                with self.assertRaises(ScrapeError):
                    validate_url(url, config)

    def test_rejects_invalid_ports(self):
        with self.assertRaises(ScrapeError) as ctx:
            validate_url("http://1.1.1.1:99999/", settings(allow_private=False))
        self.assertIn(ctx.exception.code, {"invalid_url", "invalid_port"})

    def test_allows_public_ip_and_private_when_requested(self):
        self.assertEqual(validate_url("https://1.1.1.1/", settings(allow_private=False)), "https://1.1.1.1/")
        self.assertEqual(validate_url("http://127.0.0.1:8080/", settings(allow_private=True)), "http://127.0.0.1:8080/")

    def test_domain_allow_and_block_lists(self):
        allowed = settings(allow_private=False, allowed_domains=["example.com"])
        with self.assertRaises(ScrapeError) as ctx:
            validate_url("https://93.184.216.34/", allowed)
        self.assertEqual(ctx.exception.code, "host_not_allowed")
        blocked = settings(allow_private=False, blocked_domains=["example.com"])
        with self.assertRaises(ScrapeError) as ctx:
            validate_url("https://example.com/", blocked)
        self.assertEqual(ctx.exception.code, "host_not_allowed")


class RedactionTests(unittest.TestCase):
    def test_redacts_headers_tokens_and_url_credentials(self):
        text = "Authorization: Bearer abcdefghijklmnopqrstuvwxyz\napi_key=supersecret123\nCookie: session=abc123"
        cleaned = redact(text)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", cleaned)
        self.assertNotIn("supersecret123", cleaned)
        self.assertNotIn("abc123", cleaned)
        self.assertEqual(redact_url("https://user:pass@example.com/a"), "https://example.com/a")


class RateLimiterTests(unittest.TestCase):
    def test_bucket_saturates_with_clear_error(self):
        limiter = DomainRateLimiter(per_minute=1, burst=1)
        limiter.acquire("example.com")
        with self.assertRaises(ScrapeError) as ctx:
            limiter.acquire("example.com", max_wait_s=0.05)
        self.assertEqual(ctx.exception.code, "rate_limited")

    def test_cancel_is_checked(self):
        limiter = DomainRateLimiter(per_minute=1, burst=1)
        limiter.acquire("example.com")
        with self.assertRaises(ScrapeError) as ctx:
            limiter.acquire("example.com", should_cancel=lambda: True, max_wait_s=1)
        self.assertEqual(ctx.exception.code, "cancelled")


if __name__ == "__main__":
    unittest.main()
