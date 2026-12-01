import os
import tempfile
import unittest

from _support import settings

os.environ.setdefault("WEBSCRAPER_DATA_DIR", tempfile.mkdtemp())

from wsp.engine import browsers, profile
from wsp.engine.fetch import _profile_location


class FingerprintTests(unittest.TestCase):
    def test_chrome_ua_and_brands(self):
        fp = profile.build("chrome", "136.0.7103.93", os_name="darwin")
        self.assertIn("Chrome/136.0.0.0", fp.user_agent)
        self.assertNotIn("Edg/", fp.user_agent)
        self.assertIn('"Google Chrome";v="136"', fp.headers["sec-ch-ua"])
        self.assertEqual(fp.impersonate, "chrome136")
        self.assertEqual(fp.stealth, "patched")

    def test_edge_ua_and_brands(self):
        fp = profile.build("edge", "136.0.3240.76", os_name="darwin")
        self.assertIn("Edg/136.0.0.0", fp.user_agent)
        self.assertIn('"Microsoft Edge";v="136"', fp.headers["sec-ch-ua"])
        self.assertEqual(fp.impersonate, "edge101")

    def test_brave_reports_chrome_like_client_hints(self):
        fp = profile.build("brave", "136.0.7103.93", os_name="darwin")
        self.assertNotIn("Brave", fp.user_agent)
        self.assertNotIn("Brave", fp.headers["sec-ch-ua"])
        self.assertIn("Chrome/136.0.0.0", fp.user_agent)

    def test_firefox_sends_no_client_hints(self):
        fp = profile.build("firefox", "156.0.1", os_name="darwin")
        self.assertIn("Firefox/156.0.1", fp.user_agent)
        self.assertIn("rv:156.0", fp.user_agent)
        self.assertNotIn("Chrome/", fp.user_agent)
        self.assertNotIn("sec-ch-ua", fp.headers)
        self.assertEqual(fp.family, "firefox")
        self.assertEqual(fp.impersonate, "firefox135")
        self.assertEqual(fp.stealth, "standard")

    def test_platform_string_follows_os(self):
        linux = profile.build("chrome", "136.0", os_name="linux")
        windows = profile.build("chrome", "136.0", os_name="windows")
        self.assertIn("X11; Linux x86_64", linux.user_agent)
        self.assertEqual(linux.headers["sec-ch-ua-platform"], '"Linux"')
        self.assertIn("Windows NT 10.0", windows.user_agent)
        self.assertEqual(windows.headers["sec-ch-ua-platform"], '"Windows"')

    def test_impersonation_tracks_installed_major(self):
        self.assertEqual(profile.impersonate_target("chrome", "99"), "chrome99")
        self.assertEqual(profile.impersonate_target("chrome", "118"), "chrome116")
        self.assertEqual(profile.impersonate_target("chrome", "200"), "chrome136")
        self.assertEqual(profile.impersonate_target("firefox", "156"), "firefox135")

    def test_version_parsing(self):
        self.assertEqual(profile.normalize_version("chrome", "Google Chrome 131.0.6778.86"), "131.0.6778.86")
        self.assertEqual(profile.major_of("131.0.6778.86"), "131")
        self.assertEqual(profile.normalize_version("firefox", ""), "148.0")


class DiscoveryTests(unittest.TestCase):
    def test_detected_browsers_are_described(self):
        found = browsers.detect(refresh=True)
        self.assertIsInstance(found, list)
        for item in found:
            self.assertTrue(item.engine)
            self.assertIn(item.family, {"chromium", "firefox"})
            if not item.bundled:
                self.assertTrue(os.path.isabs(item.path))

    def test_order_is_honored(self):
        config = settings(browser_engine_order=["firefox", "brave", "chrome"])
        ordered = browsers.candidates(config, refresh=True)
        engines = [item.engine for item in ordered if not item.bundled]
        seen = [name for name in dict.fromkeys(engines)]
        expected = [name for name in ["firefox", "brave", "chrome"] if name in seen]
        self.assertEqual(seen, expected)

    def test_explicit_engine_filters_to_that_engine(self):
        config = settings(browser_engine="helium")
        found = browsers.candidates(config, refresh=True)
        self.assertTrue(all(item.engine == "helium" for item in found))

    def test_custom_path_is_used_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "chrome")
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\necho 'Google Chrome 136.0.7103.93'\n")
            os.chmod(path, 0o755)
            try:
                config = settings(browser_path=path, browser_engine="auto")
                found = browsers.candidates(config, refresh=True)
                self.assertEqual(found[0].path, path)
                self.assertEqual(found[0].engine, "chrome")
            finally:
                os.unlink(path)

    def test_custom_path_must_look_like_a_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "definitely-not-a-browser")
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\necho 'Google Chrome 136.0.7103.93'\n")
            os.chmod(path, 0o755)
            config = settings(browser_path=path, browser_engine="auto")
            found = browsers.candidates(config, refresh=True)
            self.assertNotIn(path, [item.path for item in found])

    def test_profile_directories_are_per_engine(self):
        chrome = browsers.Browser(engine="chrome", family="chromium", name="Chrome", path="/x", version="136.0.1", major="136")
        brave = browsers.Browser(engine="brave", family="chromium", name="Brave", path="/y", version="136.0.1", major="136")
        firefox = browsers.Browser(engine="firefox", family="firefox", name="Firefox", path="/z", version="156.0.1", major="156")
        chrome_dir, chrome_key = _profile_location(chrome, settings())
        brave_dir, brave_key = _profile_location(brave, settings())
        firefox_dir, firefox_key = _profile_location(firefox, settings())
        self.assertEqual(chrome_dir.name, "default")
        self.assertIn("chrome-136", str(chrome_dir))
        self.assertIn("brave-136", str(brave_dir))
        self.assertIn("firefox-156", str(firefox_dir))
        self.assertNotEqual(chrome_key, brave_key)
        self.assertNotEqual(brave_key, firefox_key)


if __name__ == "__main__":
    unittest.main()
