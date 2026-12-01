"""HTML parsing, deterministic CSS extraction, overview, and list detection."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse

from lxml import etree, html

from .security import ScrapeError, clip

_TEXT_ATTRS = {"text", "innertext", "inner_text", "textcontent", "content_text"}
_HTML_ATTRS = {"html", "innerhtml", "inner_html", "outerhtml", "outer_html"}
_URL_ATTRS = {"href", "src", "action", "poster", "data-src", "data-url", "data-href"}
_DROP_TAGS = ("script", "style", "noscript", "template", "svg", "canvas", "form", "iframe", "object", "embed")
_SKIP_ANCESTORS = {"nav", "header", "footer", "aside", "script", "style", "noscript", "template"}

# Raw-HTML fields are sanitized before they reach the model or an export.
_BLOCK_TAGS = {
    "script", "style", "noscript", "template", "svg", "canvas", "form", "iframe",
    "object", "embed", "link", "meta", "base", "frame", "frameset", "applet",
}
_DROP_ATTRS = {
    "style", "srcdoc", "srcset", "formaction", "action", "ping", "background",
    "dynsrc", "lowsrc",
}
_URL_ATTRIBUTES = {"href", "src", "poster", "data-src", "data-url", "data-href"}


def parse_html(text: str) -> html.HtmlElement:
    if not text or not str(text).strip():
        raise ScrapeError("The page body was empty.", "empty_page", 502)
    try:
        return html.fromstring(text)
    except (etree.ParserError, ValueError):
        try:
            return html.document_fromstring(text)
        except Exception as exc:
            raise ScrapeError(f"Could not parse the page HTML: {exc}", "parse_error", 502) from exc


def normalize_space(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def select_elements(root, selector: str) -> list[Any]:
    selector = (selector or "").strip()
    if not selector:
        return []
    try:
        return list(root.cssselect(selector))
    except Exception as exc:
        # lxml raises for syntactically invalid selectors; surface a clear error.
        message = str(exc).lower()
        if "cssselect" in message or "no cssselect" in message:
            raise ScrapeError(
                "CSS selectors need the cssselect package. Install it in the Hermes environment.",
                "missing_dependency",
                500,
            ) from exc
        raise ScrapeError(f"Invalid CSS selector {selector!r}: {exc}", "invalid_selector", 400) from exc


def _is_skipped(el: Any) -> bool:
    node = el
    while node is not None:
        tag = getattr(node, "tag", None)
        if isinstance(tag, str) and tag.lower() in _SKIP_ANCESTORS:
            return True
        node = node.getparent()
    return False


def element_text(el: Any) -> str:
    try:
        return normalize_space(el.text_content())
    except Exception:
        return ""


def inner_html(el: Any) -> str:
    try:
        parts = [el.text or ""]
        for child in el:
            parts.append(
                html.tostring(child, encoding="unicode", method="html") if not isinstance(child, str) else child
            )
        return "".join(parts).strip()
    except Exception:
        return ""


def outer_html(el: Any) -> str:
    try:
        return html.tostring(el, encoding="unicode", method="html").strip()
    except Exception:
        return ""


def _safe_url(value: str) -> bool:
    compact = re.sub(r"[\x00-\x20]+", "", value or "").lower()
    if not compact:
        return True
    if compact.startswith(("javascript:", "vbscript:")):
        return False
    if compact.startswith("data:"):
        return bool(re.match(r"data:image/(?:png|gif|jpe?g|webp|avif|bmp)[;,]", compact))
    return True


def sanitize_html(fragment: str) -> str:
    """Strip executable markup and unsafe attributes from an HTML fragment.

    Removes script-bearing and embedding tags, ``on*`` handlers, inline styles,
    and ``javascript:``/``vbscript:``/non-image ``data:`` URLs. Used for
    ``attr: html|innerhtml|outerhtml`` unless the field sets ``raw: true``.
    """
    text = fragment or ""
    if not text.strip():
        return ""
    try:
        root = html.fragment_fromstring(text, create_parent="div")
    except (etree.ParserError, ValueError):
        return ""
    for element in list(root.iterdescendants()):
        if element.getparent() is None:
            continue  # a parent was already dropped
        tag = element.tag
        if not isinstance(tag, str):
            element.drop_tree()
            continue
        if tag.lower() in _BLOCK_TAGS:
            element.drop_tree()
            continue
        for attribute in list(element.attrib):
            key = attribute.lower()
            if key.startswith("on") or key in _DROP_ATTRS:
                del element.attrib[attribute]
            elif key in _URL_ATTRIBUTES and not _safe_url(element.attrib[attribute]):
                del element.attrib[attribute]
    body = (root.text or "") + "".join(
        html.tostring(child, encoding="unicode", method="html") if not isinstance(child, str) else child
        for child in root
    )
    return body.strip()


def resolve_value(value: str, base_url: str, attr: str = "") -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if attr == "srcset" or "," in value and re.search(r"\s+\d+[wx]", value):
        value = value.split(",", 1)[0].strip().split(" ")[0]
    lowered = value.lower()
    if lowered.startswith(("javascript:", "vbscript:")):
        return ""
    if lowered.startswith("data:"):
        # Inline images are data; inline documents and scripts are not.
        return value if re.match(r"data:image/(?:png|gif|jpe?g|webp|avif|bmp)[;,]", lowered) else ""
    if lowered.startswith(("mailto:", "tel:")):
        return value
    if value.startswith("//"):
        return urlparse(base_url).scheme + ":" + value
    try:
        return urljoin(base_url, value)
    except Exception:
        return value


def field_value(el: Any, spec: dict[str, Any], base_url: str) -> Any:
    selector = str(spec.get("selector") or "").strip()
    attr = str(spec.get("attr") or "text").strip()
    take_all = bool(spec.get("all"))
    matches = select_elements(el, selector) if selector else [el]

    def one(node: Any) -> str:
        key = attr.lower()
        if key in _TEXT_ATTRS:
            return element_text(node)
        if key in _HTML_ATTRS:
            value = outer_html(node) if key.startswith("outer") else inner_html(node)
            return value if spec.get("raw") else sanitize_html(value)
        if key in ("value", "content"):
            if key == "content":
                raw = node.get("content") or node.get("value") or ""
            else:
                raw = node.get("value") or (node.text_content() if hasattr(node, "text_content") else "")
            return resolve_value(normalize_space(raw), base_url, key)
        raw = node.get(attr)
        if raw is None:
            for candidate in (attr, attr.lower(), attr.replace("_", "-")):
                raw = node.get(candidate)
                if raw is not None:
                    break
        if raw is None:
            return ""
        raw = normalize_space(raw)
        if key in _URL_ATTRS or key == "srcset":
            return resolve_value(raw, base_url, key)
        return raw

    if take_all:
        values = []
        for node in matches:
            value = one(node)
            if value:
                values.append(value)
        return values

    for node in matches:
        value = one(node)
        if value:
            return value
    return ""


def _field_specs(fields: Iterable[Any]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(fields or []):
        if isinstance(raw, str):
            spec = {"name": f"field{index + 1}", "selector": raw, "attr": "text"}
        elif isinstance(raw, dict):
            spec = dict(raw)
        else:
            raise ScrapeError("Each field must be an object or a CSS selector string.", "invalid_field", 400)
        name = str(spec.get("name") or f"field{index + 1}").strip()
        name = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip().replace(" ", "_") or f"field{index + 1}"
        selector = str(spec.get("selector") or "").strip()
        if not selector:
            raise ScrapeError(f"Field {name!r} has no CSS selector.", "invalid_field", 400)
        if name in seen:
            name = f"{name}_{index + 1}"
        seen.add(name)
        specs.append(
            {
                "name": name,
                "selector": selector,
                "attr": str(spec.get("attr") or "text").strip() or "text",
                "all": bool(spec.get("all", False)),
                "raw": bool(spec.get("raw", False)),
            }
        )
    return specs


def extract_records(
    doc_or_html: Any,
    *,
    container: str,
    fields: Iterable[Any],
    base_url: str,
    max_records: int = 2000,
) -> list[dict[str, Any]]:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    specs = _field_specs(fields)
    containers = select_elements(doc, container) if (container or "").strip() else [doc]
    if not containers:
        return []

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in containers:
        record: dict[str, Any] = {}
        for spec in specs:
            record[spec["name"]] = field_value(node, spec, base_url)
        if not any(value not in ("", [], None) for value in record.values()):
            continue
        signature = hashlib.sha1(json.dumps(record, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
        if signature in seen:
            continue
        seen.add(signature)
        records.append(record)
        if len(records) >= max_records:
            break
    return records


def _meta(doc: Any, *, name: str = "", prop: str = "", itemprop: str = "") -> str:
    if name:
        nodes = doc.xpath(f'//meta[translate(@name,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")="{name.lower()}"]/@content')
        if nodes:
            return normalize_space(nodes[0])
    if prop:
        nodes = doc.xpath(f'//meta[@property="{prop}"]/@content')
        if nodes:
            return normalize_space(nodes[0])
    if itemprop:
        nodes = doc.xpath(f'//*[@itemprop="{itemprop}"]/@content')
        if nodes:
            return normalize_space(nodes[0])
    return ""


def readable_root(doc: Any):
    for xpath in (
        '//main',
        '//*[@role="main"]',
        '//article',
        '//*[@id="content" or @id="main" or @id="primary"]',
        "//body",
        "//*",
    ):
        nodes = doc.xpath(xpath)
        if nodes:
            node = nodes[0]
            if len(element_text(node)) >= 80 or xpath in ("//body", "//*"):
                return node
    return doc


def readable_text(doc_or_html: Any, limit: int = 4000) -> str:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    root = readable_root(doc)
    clone = etree.fromstring(html.tostring(root), parser=html.HTMLParser(recover=True))
    for tag in _DROP_TAGS + ("nav", "footer", "header", "aside"):
        for node in clone.xpath(f"//{tag}"):
            node.drop_tree()
    text = element_text(clone)
    return clip(text, limit)


def extract_tables(doc_or_html: Any, limit: int = 5) -> list[dict[str, Any]]:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    tables: list[dict[str, Any]] = []
    for table in doc.xpath("//table")[:limit]:
        caption = ""
        captions = table.xpath("./caption")
        if captions:
            caption = element_text(captions[0])
        rows = table.xpath(".//tr")
        headers: list[str] = []
        body: list[list[str]] = []
        for row in rows:
            cells = row.xpath("./th|./td")
            values = [element_text(cell) for cell in cells]
            if not any(values):
                continue
            if not headers and row.xpath("./th") and len(values) == len(cells):
                headers = values
                continue
            body.append(values)
            if len(body) >= 8:
                break
        if headers or body:
            tables.append(
                {
                    "caption": caption,
                    "headers": headers,
                    "rows": body,
                    "rowCount": len(rows),
                }
            )
    return tables


def extract_json_ld(doc_or_html: Any, limit: int = 5) -> list[Any]:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    values: list[Any] = []
    for raw in doc.xpath('//script[@type="application/ld+json"]/text()')[:limit]:
        try:
            values.append(json.loads(raw))
        except Exception:
            continue
    return values


def page_overview(doc_or_html: Any, url: str, *, max_links: int = 40) -> dict[str, Any]:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    title = ""
    titles = doc.xpath("//title/text()")
    if titles:
        title = normalize_space(titles[0])
    if not title:
        title = _meta(doc, prop="og:title") or _meta(doc, name="twitter:title")

    base = doc.xpath("//base/@href")
    base_url = resolve_value(base[0], url) if base else url

    headings = []
    for node in doc.xpath("//h1|//h2|//h3|//h4")[:30]:
        text = element_text(node)
        if text:
            headings.append({"level": node.tag.lower(), "text": clip(text, 160)})

    links = []
    seen = set()
    for node in doc.xpath("//a[@href]"):
        href = resolve_value(node.get("href") or "", base_url)
        text = element_text(node)
        key = (href, text)
        if not href or key in seen or href.startswith(("javascript:", "mailto:", "tel:")):
            continue
        seen.add(key)
        links.append({"text": clip(text, 100), "url": href})
        if len(links) >= max_links:
            break

    images = []
    for node in doc.xpath("//img")[:20]:
        src = node.get("src") or node.get("data-src") or ""
        images.append(
            {
                "src": resolve_value(src, base_url, "src"),
                "alt": clip(normalize_space(node.get("alt") or ""), 120),
            }
        )

    text = readable_text(doc, limit=4000)
    canonical = ""
    canon = doc.xpath('//link[@rel="canonical"]/@href')
    if canon:
        canonical = resolve_value(canon[0], base_url)

    overview = {
        "url": url,
        "title": clip(title, 300),
        "description": clip(_meta(doc, name="description") or _meta(doc, prop="og:description"), 500),
        "canonical": canonical,
        "lang": normalize_space(doc.get("lang") or doc.get("xml:lang") or ""),
        "metaRobots": _meta(doc, name="robots"),
        "og": {
            "title": _meta(doc, prop="og:title"),
            "description": _meta(doc, prop="og:description"),
            "image": _meta(doc, prop="og:image"),
            "type": _meta(doc, prop="og:type"),
        },
        "counts": {
            "headings": len(doc.xpath("//h1|//h2|//h3|//h4|//h5|//h6")),
            "links": len(doc.xpath("//a[@href]")),
            "images": len(doc.xpath("//img")),
            "tables": len(doc.xpath("//table")),
            "forms": len(doc.xpath("//form")),
            "words": len(text.split()),
        },
        "headings": headings,
        "links": links,
        "images": images,
        "tables": extract_tables(doc, limit=3),
        "jsonLd": extract_json_ld(doc, limit=3),
        "text": text,
    }
    return overview


def _css_escape(value: str) -> str:
    return re.sub(r"([^a-zA-Z0-9_-])", r"\\\1", value)


def _unique_class_selector(el: Any, doc: Any) -> str:
    tag = str(el.tag).lower()
    classes = [c for c in normalize_space(el.get("class") or "").split(" ") if c and not c.isdigit()]
    for klass in classes[:3]:
        candidate = f"{tag}.{_css_escape(klass)}"
        try:
            if len(doc.cssselect(candidate)) <= 3:
                return candidate
        except Exception:
            continue
    if el.get("id"):
        return f"#{_css_escape(el.get('id'))}"
    return tag


def css_path(el: Any) -> str:
    parts: list[str] = []
    node = el
    while node is not None and getattr(node, "tag", None) not in (None, "html"):
        tag = str(node.tag).lower()
        if tag in ("body",):
            parts.append("body")
            break
        parent = node.getparent()
        if parent is None:
            parts.append(tag)
            break
        same = [c for c in parent if getattr(c, "tag", None) == node.tag]
        index = same.index(node) + 1 if node in same else 1
        parts.append(f"{tag}:nth-of-type({index})")
        node = parent
        if len(parts) > 6:
            break
    return " > ".join(reversed(parts))


def _signature(el: Any) -> str:
    tag = str(getattr(el, "tag", "") or "").lower()
    classes = sorted(c for c in normalize_space(el.get("class") or "").split(" ") if c)[:3]
    return f"{tag}.{'.'.join(classes)}"


def _container_selector(items: list[Any], parent: Any, doc: Any) -> str:
    """Selector for the repeated child, not its wrapper."""
    tag = str(items[0].tag).lower()
    class_sets = [set(normalize_space(item.get("class") or "").split(" ")) for item in items]
    common = set.intersection(*class_sets) if class_sets else set()
    classes = sorted(c for c in common if c and not c.isdigit())[:2]
    if classes:
        return f"{tag}." + ".".join(_css_escape(c) for c in classes)
    if items[0].get("id"):
        return f"#{_css_escape(items[0].get('id'))}"
    parent_selector = _unique_class_selector(parent, doc)
    if parent_selector == str(parent.tag).lower() and not parent.get("id"):
        parent_selector = css_path(parent)
    return f"{parent_selector} > {tag}"


def _suggest_fields(first: Any, base_url: str) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    used: set[str] = set()

    def add(name: str, selector: str, attr: str = "text", take_all: bool = False) -> None:
        if name in used or not selector:
            return
        used.add(name)
        fields.append({"name": name, "selector": selector, "attr": attr, "all": take_all})

    headings = first.xpath(".//h1|.//h2|.//h3|.//h4|.//h5")
    title_el = None
    for node in headings:
        if element_text(node):
            title_el = node
            break
    if title_el is None:
        for node in first.xpath(".//a"):
            text = element_text(node)
            if len(text) >= 3:
                title_el = node
                break
    if title_el is not None:
        add("title", _unique_class_selector(title_el, first.getroottree().getroot()))

    link_el = None
    for node in first.xpath(".//a[@href]"):
        link_el = node
        break
    if link_el is not None:
        add("url", _unique_class_selector(link_el, first.getroottree().getroot()), "href")

    image_el = None
    for node in first.xpath(".//img"):
        if node.get("src") or node.get("data-src") or node.get("srcset"):
            image_el = node
            break
    if image_el is not None:
        attr = "src" if image_el.get("src") else ("data-src" if image_el.get("data-src") else "srcset")
        add("image", _unique_class_selector(image_el, first.getroottree().getroot()), attr)

    price_candidates = []
    for node in first.xpath('.//*[@itemprop="price" or @data-price or contains(translate(@class,"PRICE","price"),"price")]'):
        text = element_text(node)
        if re.search(r"[£$€¥₹\d]", text) or node.get("content"):
            price_candidates.append((len(text), node))
    price_candidates.sort(key=lambda item: item[0])
    if price_candidates:
        node = price_candidates[0][1]
        if node.get("itemprop") == "price":
            selector = '[itemprop="price"]'
        elif node.get("data-price") is not None:
            selector = "[data-price]"
        else:
            klass = normalize_space(node.get("class") or "").split(" ")[0]
            selector = f".{_css_escape(klass)}" if klass else _unique_class_selector(node, first.getroottree().getroot())
        add("price", selector)

    paragraphs = first.xpath(".//p")
    for node in paragraphs:
        if len(element_text(node)) >= 24:
            klass = normalize_space(node.get("class") or "").split(" ")[0]
            add("description", f"p.{_css_escape(klass)}" if klass else _unique_class_selector(node, first.getroottree().getroot()))
            break

    return fields


def detect_collections(doc_or_html: Any, url: str, *, limit: int = 5) -> list[dict[str, Any]]:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    candidates: list[dict[str, Any]] = []
    seen_signatures: set[str] = set()
    inspected = 0

    for parent in doc.iter():
        inspected += 1
        if inspected > 6000:
            break
        if not isinstance(parent.tag, str):
            continue
        if parent.tag.lower() in _SKIP_ANCESTORS:
            continue
        if _is_skipped(parent):
            continue
        children = [child for child in parent if isinstance(getattr(child, "tag", None), str)]
        if len(children) < 3 or len(children) > 250:
            continue
        groups: dict[str, list[Any]] = {}
        for child in children:
            groups.setdefault(_signature(child), []).append(child)
        for signature, items in groups.items():
            if len(items) < 3:
                continue
            if not signature or signature.startswith("."):
                continue
            if signature.split(".")[0] in {"script", "style", "option", "li"} and len(items) < 3:
                continue
            signature_key = f"{signature}:{len(items)}:{hashlib.sha1(''.join(outer_html(i)[:80] for i in items[:3]).encode()).hexdigest()[:8]}"
            if signature_key in seen_signatures:
                continue
            texts = [element_text(item) for item in items]
            avg_text = sum(len(text) for text in texts) / len(items)
            linked = sum(1 for item in items if item.xpath(".//a[@href]"))
            images = sum(1 for item in items if item.xpath(".//img"))
            headings = sum(1 for item in items if item.xpath(".//h1|.//h2|.//h3|.//h4"))
            prices = sum(
                1
                for item in items
                if item.xpath('.//*[@itemprop="price" or @data-price or contains(translate(@class,"PRICE","price"),"price")]')
            )
            if linked / len(items) < 0.5 or avg_text < 8:
                continue
            has_class = bool(items[0].get("class"))
            score = len(items) * 2 + (linked / len(items)) * 10 + images * 2 + headings * 2 + prices * 3
            if not has_class:
                score -= 25
            first = items[0]
            root = doc
            selector = _container_selector(items, parent, root)
            fields = _suggest_fields(first, url)
            if not fields:
                continue
            sample = []
            for item in items[:3]:
                text = element_text(item)
                link = ""
                for anchor in item.xpath(".//a[@href]"):
                    link = resolve_value(anchor.get("href") or "", url)
                    break
                image = ""
                for img in item.xpath(".//img"):
                    image = resolve_value(img.get("src") or img.get("data-src") or "", url)
                    break
                sample.append(
                    {
                        "title": clip(_first_title(item), 140),
                        "url": link,
                        "image": image,
                        "text": clip(text, 240),
                    }
                )
            candidates.append(
                {
                    "selector": selector,
                    "count": len(items),
                    "score": round(score, 1),
                    "hasImages": images > 0,
                    "hasPrices": prices > 0,
                    "sample": sample,
                    "fields": fields,
                }
            )
            seen_signatures.add(signature_key)
            break  # one candidate per parent

    candidates.sort(key=lambda item: (-item["score"], -item["count"]))
    unique: list[dict[str, Any]] = []
    seen_selectors: set[str] = set()
    for candidate in candidates:
        if candidate["selector"] in seen_selectors:
            continue
        seen_selectors.add(candidate["selector"])
        unique.append(candidate)
        if len(unique) >= limit:
            break
    return unique


def _first_title(item: Any) -> str:
    for node in item.xpath(".//h1|.//h2|.//h3|.//h4|.//h5"):
        text = element_text(node)
        if text:
            return text
    for node in item.xpath(".//a"):
        text = element_text(node)
        if text:
            return text
    return element_text(item)


def minify_html(doc_or_html: Any, limit: int = 14000) -> str:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    clone = etree.fromstring(html.tostring(doc), parser=html.HTMLParser(recover=True))
    for tag in _DROP_TAGS + ("nav", "footer", "header", "aside", "link", "meta"):
        for node in clone.xpath(f"//{tag}"):
            node.drop_tree()
    for node in clone.iter():
        if not isinstance(node.tag, str):
            continue
        for attr in list(node.attrib):
            if not (
                attr in {"class", "id", "href", "src", "alt", "title", "itemprop", "content"}
                or attr.startswith("data-")
            ):
                del node.attrib[attr]
            elif attr in {"href", "src"} and str(node.attrib[attr]).startswith(("javascript:", "data:")):
                del node.attrib[attr]
        if node.text:
            node.text = normalize_space(node.text)
        if node.tail:
            node.tail = ""
    raw = html.tostring(clone, encoding="unicode", method="html")
    raw = re.sub(r">\s+<", "><", raw)
    return clip(raw, limit)


def llm_page_sample(doc_or_html: Any, url: str, *, max_html: int = 12000) -> str:
    doc = parse_html(doc_or_html) if isinstance(doc_or_html, str) else doc_or_html
    overview = page_overview(doc, url, max_links=15)
    collections = detect_collections(doc, url, limit=3)
    payload = {
        "url": url,
        "title": overview["title"],
        "description": overview["description"],
        "counts": overview["counts"],
        "headings": overview["headings"][:12],
        "tables": overview["tables"][:2],
        "detectedLists": [
            {
                "selector": item["selector"],
                "count": item["count"],
                "sample": item["sample"],
                "fields": item["fields"],
            }
            for item in collections
        ],
        "sampleHtml": minify_html(doc, limit=max_html),
        "text": overview["text"][:2500],
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)
