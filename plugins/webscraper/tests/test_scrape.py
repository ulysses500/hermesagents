import unittest
from pathlib import Path
from types import SimpleNamespace

from _server import FixtureServer
from _support import settings

from wsp.engine.llm import infer_schema
from wsp.engine.scrape import scrape


class FakeLLM:
    def __init__(self, inference=None, records=None):
        self.inference = inference
        self.records = records
        self.calls = []

    def complete_structured(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("schema_name") == "webscraper.extraction":
            return SimpleNamespace(parsed=self.inference)
        return SimpleNamespace(parsed={"records": self.records or []})


class FakeCtx:
    def __init__(self, llm):
        self.llm = llm


class ScrapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FixtureServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def test_preview_detects_lists(self):
        result = scrape({"url": self.server.base + "/", "mode": "preview"}, settings=settings())
        self.assertTrue(result["ok"])
        self.assertEqual(result["pages"], 1)
        self.assertEqual(result["overview"]["title"], "Shop page one")
        self.assertTrue(result["collections"])
        self.assertEqual(result["fetch"]["engine"], "curl_cffi")
        self.assertTrue(Path(result["artifacts"]["summary"]).exists())

    def test_extract_with_pagination_and_exports(self):
        result = scrape(
            {
                "url": self.server.base + "/",
                "mode": "extract",
                "container": ".product",
                "fields": [
                    {"name": "name", "selector": "h2 a"},
                    {"name": "url", "selector": "h2 a", "attr": "href"},
                    {"name": "price", "selector": ".price"},
                ],
                "pagination": {
                    "enabled": True,
                    "nextSelector": 'a[rel="next"]',
                    "maxPages": 3,
                    "delayMs": 0,
                },
                "formats": ["csv", "json", "jsonl"],
            },
            settings=settings(),
        )
        self.assertEqual(result["pages"], 2)
        self.assertEqual(result["recordCount"], 5)
        self.assertEqual(result["records"][0]["name"], "Alpha")
        self.assertEqual(result["records"][-1]["name"], "Epsilon")
        self.assertTrue(result["records"][0]["url"].endswith("/p/alpha"))
        artifacts = result["artifacts"]
        self.assertTrue(Path(artifacts["csv"]).exists())
        self.assertTrue(Path(artifacts["json"]).exists())
        self.assertTrue(Path(artifacts["jsonl"]).exists())

    def test_extract_stops_at_record_cap(self):
        result = scrape(
            {
                "url": self.server.base + "/",
                "mode": "extract",
                "container": ".product",
                "fields": [{"name": "name", "selector": "h2 a"}],
                "pagination": {"enabled": True, "nextSelector": 'a[rel="next"]', "maxPages": 2},
            },
            settings=settings(max_records=2),
        )
        self.assertEqual(result["recordCount"], 2)
        self.assertIn("cap", result["haltReason"].lower())

    def test_pagination_loop_detection(self):
        result = scrape(
            {
                "url": self.server.base + "/",
                "mode": "extract",
                "container": ".product",
                "fields": [{"name": "name", "selector": "h2 a"}],
                "pagination": {"enabled": True, "nextSelector": 'a[rel="next"]', "maxPages": 5, "delayMs": 0},
            },
            settings=settings(),
        )
        self.assertEqual(result["pages"], 2)

    def test_smart_uses_inferred_css_schema(self):
        llm = FakeLLM(
            inference={
                "container": ".product",
                "fields": [
                    {"name": "name", "selector": "h2 a", "attr": "text"},
                    {"name": "url", "selector": "h2 a", "attr": "href"},
                    {"name": "price", "selector": ".price", "attr": "text"},
                ],
                "paginationSelector": "",
                "confidence": 0.9,
                "notes": "products",
            }
        )
        result = scrape(
            {
                "url": self.server.base + "/",
                "mode": "smart",
                "instruction": "every product name, url, and price",
            },
            settings=settings(),
            ctx=FakeCtx(llm),
        )
        self.assertEqual(result["recordCount"], 3)
        self.assertEqual(result["inference"]["strategy"], "css")
        self.assertGreaterEqual(result["inference"]["coverage"], 0.9)
        self.assertEqual(result["records"][0]["name"], "Alpha")

    def test_smart_falls_back_to_llm_records(self):
        llm = FakeLLM(
            inference={
                "container": ".missing",
                "fields": [{"name": "name", "selector": "h2"}, {"name": "price", "selector": ".price"}],
                "confidence": 0.2,
            },
            records=[{"name": "Alpha", "price": "$10.00"}, {"name": "Beta", "price": "$20.00"}],
        )
        result = scrape(
            {"url": self.server.base + "/", "mode": "smart", "instruction": "products"},
            settings=settings(),
            ctx=FakeCtx(llm),
        )
        self.assertEqual(result["inference"]["strategy"], "llm")
        self.assertEqual(result["recordCount"], 2)
        self.assertTrue(any(call.get("schema_name") == "webscraper.records" for call in llm.calls))

    def test_smart_without_llm_returns_clear_error(self):
        from wsp.engine.security import ScrapeError

        with self.assertRaises(ScrapeError) as ctx:
            scrape(
                {"url": self.server.base + "/", "mode": "smart", "instruction": "products"},
                settings=settings(),
                ctx=None,
            )
        self.assertEqual(ctx.exception.code, "llm_unavailable")

    def test_extract_rejects_private_target_without_opt_in(self):
        from wsp.engine.security import ScrapeError

        base = self.server.base.replace("127.0.0.1", "127.0.0.1")
        with self.assertRaises(ScrapeError) as ctx:
            scrape(
                {"url": base + "/", "mode": "preview"},
                settings=settings(allow_private=False),
            )
        self.assertEqual(ctx.exception.code, "private_host")

    def test_infer_schema_verifies_selectors(self):
        llm = FakeLLM(
            inference={
                "container": ".product",
                "fields": [{"name": "name", "selector": "h2 a", "attr": "text"}],
                "confidence": 0.8,
            }
        )
        from wsp.engine.extract import parse_html

        html = parse_html("<div class='product'><h2><a>Alpha</a></h2></div>")
        result = infer_schema(FakeCtx(llm), "<html><body><div class='product'><h2><a>Alpha</a></h2></div></body></html>", "https://example.com/", "name")
        self.assertEqual(result["container"], ".product")
        self.assertEqual(result["coverage"], 1.0)


if __name__ == "__main__":
    unittest.main()
