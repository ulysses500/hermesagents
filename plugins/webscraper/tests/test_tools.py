import json
import unittest

from _server import FixtureServer
from _support import settings

import wsp.tools as tools


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FixtureServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        tools.set_context(None)
        # Tools read settings from the environment/context; tests use env for private access.
        import os

        os.environ["WEBSCRAPER_ALLOW_PRIVATE"] = "1"
        os.environ["WEBSCRAPER_RESPECT_ROBOTS"] = "0"

    def tearDown(self):
        import os

        os.environ.pop("WEBSCRAPER_ALLOW_PRIVATE", None)
        os.environ.pop("WEBSCRAPER_RESPECT_ROBOTS", None)

    def test_scrape_page_returns_json(self):
        payload = json.loads(tools.scrape_page({"url": self.server.base + "/"}))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["title"], "Shop page one")
        self.assertTrue(payload["collections"])

    def test_scrape_extract_returns_records_and_artifacts(self):
        payload = json.loads(
            tools.scrape_extract(
                {
                    "url": self.server.base + "/",
                    "container": ".product",
                    "fields": [{"name": "name", "selector": "h2 a", "attr": "text"}],
                    "limit": 2,
                }
            )
        )
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["recordCount"], 3)
        self.assertEqual(payload["returned"], 2)
        self.assertTrue(payload["artifacts"]["csv"].endswith(".csv"))

    def test_errors_are_json(self):
        payload = json.loads(tools.scrape_page({"url": "file:///etc/passwd"}))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "invalid_scheme")

    def test_command_help(self):
        text = tools.handle_scrape_command("help")
        self.assertIn("/scrape <url>", text)
        self.assertIn("LLM-assisted", text)

    def test_command_rejects_bad_url(self):
        text = tools.handle_scrape_command("not-a-url")
        self.assertIn("absolute URL", text)


if __name__ == "__main__":
    unittest.main()
