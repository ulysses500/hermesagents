import unittest

from _support import settings

from wsp.engine.extract import (
    detect_collections,
    extract_records,
    extract_tables,
    llm_page_sample,
    page_overview,
    readable_text,
)

PRODUCTS = """
<article class="product">
  <a href="/p/alpha"><img src="/img/alpha.jpg" alt="Alpha"></a>
  <h2><a href="/p/alpha">Alpha</a></h2>
  <span class="price">$10.00</span>
  <span class="tags"><a href="/t/a">a</a><a href="/t/b">b</a></span>
  <p>Alpha is a thoughtfully made thing for testing selectors.</p>
</article>
<article class="product">
  <a href="/p/beta"><img src="/img/beta.jpg" alt="Beta"></a>
  <h2><a href="/p/beta">Beta</a></h2>
  <span class="price">$20.00</span>
  <span class="tags"><a href="/t/a">a</a></span>
  <p>Beta is another thoughtfully made thing for testing selectors.</p>
</article>
<article class="product">
  <a href="/p/gamma"><img src="/img/gamma.jpg" alt="Gamma"></a>
  <h2><a href="/p/gamma">Gamma</a></h2>
  <span class="price">$30.00</span>
  <span class="tags"><a href="/t/c">c</a></span>
  <p>Gamma rounds out the fixture for selector tests.</p>
</article>
"""

PAGE = f"""<!doctype html>
<html lang="en"><head>
<title>Fixture shop</title>
<meta name="description" content="A tiny shop used by the test suite.">
<meta property="og:title" content="Fixture shop">
</head><body>
<header><nav><a href="/">Home</a><a href="/about">About</a></nav></header>
<main><h1>Products</h1>
<div class="grid">{PRODUCTS}</div>
<table><caption>Prices</caption><tr><th>Name</th><th>Price</th></tr><tr><td>Alpha</td><td>$10</td></tr></table>
</main>
<footer><a href="/privacy">Privacy</a></footer>
</body></html>"""

BASE = "https://shop.example.com/catalog/"


class ExtractTests(unittest.TestCase):
    def test_extracts_fields_attributes_and_arrays(self):
        records = extract_records(
            PAGE,
            container=".product",
            fields=[
                {"name": "title", "selector": "h2", "attr": "text"},
                {"name": "url", "selector": "h2 a", "attr": "href"},
                {"name": "image", "selector": "img", "attr": "src"},
                {"name": "price", "selector": ".price"},
                {"name": "tags", "selector": ".tags a", "attr": "href", "all": True},
            ],
            base_url=BASE,
        )
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["title"], "Alpha")
        self.assertEqual(records[0]["url"], "https://shop.example.com/p/alpha")
        self.assertEqual(records[0]["image"], "https://shop.example.com/img/alpha.jpg")
        self.assertEqual(records[0]["price"], "$10.00")
        self.assertEqual(records[0]["tags"], ["https://shop.example.com/t/a", "https://shop.example.com/t/b"])

    def test_single_record_without_container(self):
        records = extract_records(
            PAGE,
            container="",
            fields=[{"name": "title", "selector": "h1"}, {"name": "desc", "selector": 'meta[name="description"]', "attr": "content"}],
            base_url=BASE,
        )
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["title"], "Products")
        self.assertIn("tiny shop", records[0]["desc"])

    def test_invalid_selector_is_reported(self):
        with self.assertRaises(Exception) as ctx:
            extract_records(PAGE, container=".product", fields=[{"name": "x", "selector": "div[["}], base_url=BASE)
        self.assertIn("selector", str(ctx.exception).lower())

    def test_overview(self):
        overview = page_overview(PAGE, BASE)
        self.assertEqual(overview["title"], "Fixture shop")
        self.assertIn("tiny shop", overview["description"])
        self.assertEqual(overview["lang"], "en")
        self.assertGreaterEqual(overview["counts"]["links"], 6)
        self.assertEqual(overview["counts"]["tables"], 1)
        self.assertTrue(any(h["text"] == "Products" for h in overview["headings"]))
        self.assertNotIn("Privacy", readable_text(PAGE))

    def test_tables(self):
        tables = extract_tables(PAGE)
        self.assertEqual(tables[0]["caption"], "Prices")
        self.assertEqual(tables[0]["headers"], ["Name", "Price"])
        self.assertEqual(tables[0]["rows"][0], ["Alpha", "$10"])

    def test_detects_collections_with_fields(self):
        collections = detect_collections(PAGE, BASE)
        self.assertTrue(collections)
        products = next(item for item in collections if "product" in item["selector"])
        self.assertEqual(products["count"], 3)
        names = {field["name"] for field in products["fields"]}
        self.assertTrue({"title", "url", "image", "price"}.issubset(names))
        self.assertEqual(products["sample"][0]["title"], "Alpha")
        self.assertEqual(products["sample"][0]["url"], "https://shop.example.com/p/alpha")

    def test_llm_sample_is_minimized_and_redacted(self):
        html = PAGE.replace("</body>", '<script>var password="hunter2-secret"</script></body>')
        sample = llm_page_sample(html, BASE)
        self.assertIn("Fixture shop", sample)
        self.assertNotIn("hunter2-secret", sample)
        self.assertNotIn("<script", sample.lower())


if __name__ == "__main__":
    unittest.main()
