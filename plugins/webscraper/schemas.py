"""Tool schemas exposed to the Hermes model."""

from __future__ import annotations

_FIELD_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "snake_case column name"},
        "selector": {"type": "string", "description": "CSS selector relative to the container"},
        "attr": {
            "type": "string",
            "description": "text, html, href, src, srcset, content, or any HTML attribute name",
            "default": "text",
        },
        "all": {"type": "boolean", "description": "Collect every match as an array", "default": False},
        "raw": {
            "type": "boolean",
            "description": "Keep the original HTML unsanitized (dangerous; only for trusted pages)",
            "default": False,
        },
    },
    "required": ["name", "selector"],
}

_PAGINATION_SCHEMA = {
    "type": "object",
    "properties": {
        "enabled": {"type": "boolean", "default": False},
        "nextSelector": {"type": "string", "description": "CSS selector for the next-page link"},
        "maxPages": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
        "delayMs": {"type": "integer", "minimum": 0, "maximum": 60000, "default": 800},
        "sameSite": {"type": "boolean", "default": True, "description": "Only follow next links on the same host"},
    },
}

_ALLOW_PRIVATE = {
    "type": "boolean",
    "default": False,
    "description": "Development only: allow localhost/private addresses.",
}

_BROWSER = {
    "type": "string",
    "enum": ["auto", "http", "browser"],
    "default": "auto",
    "description": "auto tries HTTP first, then the best installed browser; http forces HTTP; browser forces a rendered page.",
}

_ENGINE = {
    "type": "string",
    "enum": [
        "auto",
        "chrome",
        "edge",
        "brave",
        "firefox",
        "chromium",
        "vivaldi",
        "opera",
        "arc",
        "yandex",
        "thorium",
        "helium",
        "bundled",
    ],
    "default": "auto",
    "description": "Preferred browser for rendered fetches. auto uses Chrome, Edge, Brave, Firefox, then other Chromium builds.",
}

SCRAPE_PAGE = {
    "name": "scrape_page",
    "description": (
        "Preview one web page without extracting a full dataset. Returns the title, metadata, "
        "readable text, headings, links, images, tables, JSON-LD, and heuristic repeated-list "
        "candidates with suggested CSS fields. Use this first when you need to inspect a page or "
        "choose selectors. Supports public http/https pages only by default, checks robots.txt, and "
        "paces requests per domain. For JavaScript-only pages it can fall back to a stealth Chrome render."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Absolute http:// or https:// URL"},
            "browser": _BROWSER,
            "engine": _ENGINE,
            "max_links": {"type": "integer", "minimum": 0, "maximum": 100, "default": 40},
            "include_text": {"type": "boolean", "default": True},
            "allow_private": _ALLOW_PRIVATE,
            "respect_robots": {"type": "boolean", "default": True},
        },
        "required": ["url"],
    },
}

SCRAPE_EXTRACT = {
    "name": "scrape_extract",
    "description": (
        "Extract structured records with deterministic CSS selectors. Provide a repeating container "
        "and named fields; each field can take text, HTML, an attribute, or all matches as an array. "
        "Follows next-page links when pagination is enabled. Writes CSV, JSON, and JSONL artifacts "
        "under the Hermes webscraper data directory and returns a preview of the rows. Use "
        "scrape_page first if you do not know the selectors."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Absolute http:// or https:// URL"},
            "container": {
                "type": "string",
                "description": "CSS selector for the repeating item; empty for a single record",
            },
            "fields": {"type": "array", "items": _FIELD_SCHEMA, "minItems": 1},
            "pagination": _PAGINATION_SCHEMA,
            "formats": {
                "type": "array",
                "items": {"type": "string", "enum": ["csv", "json", "jsonl", "md"]},
                "default": ["csv", "json", "jsonl"],
            },
            "browser": _BROWSER,
            "engine": _ENGINE,
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 25,
                "description": "Rows to return in the chat preview (all rows are written to files)",
            },
            "allow_private": _ALLOW_PRIVATE,
            "respect_robots": {"type": "boolean", "default": True},
        },
        "required": ["url", "fields"],
    },
}

SCRAPE_SMART = {
    "name": "scrape_smart",
    "description": (
        "Extract records from a page using a plain-English instruction. Uses Hermes' active model to "
        "infer a CSS container and fields from a minimized, redacted page sample, then extracts "
        "deterministically. If CSS cannot isolate the data, falls back to model-based extraction from "
        "page text. Page content is sent to the model only for this explicit tool. Writes CSV, JSON, "
        "and JSONL artifacts and returns a preview plus the inferred schema."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Absolute http:// or https:// URL"},
            "instruction": {
                "type": "string",
                "description": "What to extract, e.g. 'every product: name, price, rating, and product URL'",
            },
            "max_pages": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
            "next_selector": {
                "type": "string",
                "description": "Optional CSS selector for the next-page link; inferred when omitted",
            },
            "pagination": _PAGINATION_SCHEMA,
            "formats": {
                "type": "array",
                "items": {"type": "string", "enum": ["csv", "json", "jsonl", "md"]},
                "default": ["csv", "json", "jsonl"],
            },
            "browser": _BROWSER,
            "engine": _ENGINE,
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
            "allow_private": _ALLOW_PRIVATE,
            "respect_robots": {"type": "boolean", "default": True},
        },
        "required": ["url", "instruction"],
    },
}

SCRAPE_JOB_START = {
    "name": "scrape_job_start",
    "description": (
        "Start a long extract or smart scrape in the background and return a job id. Use this for "
        "multi-page runs or browser-heavy sites so the chat is not blocked. Poll with "
        "scrape_job_status and stop with scrape_job_cancel. Accepts the same fields as "
        "scrape_extract or scrape_smart, selected by mode."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["extract", "smart"]},
            "url": {"type": "string"},
            "instruction": {"type": "string", "description": "Required for mode=smart"},
            "container": {"type": "string"},
            "fields": {"type": "array", "items": _FIELD_SCHEMA},
            "pagination": _PAGINATION_SCHEMA,
            "max_pages": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
            "formats": {
                "type": "array",
                "items": {"type": "string", "enum": ["csv", "json", "jsonl", "md"]},
                "default": ["csv", "json", "jsonl"],
            },
            "browser": _BROWSER,
            "engine": _ENGINE,
            "allow_private": _ALLOW_PRIVATE,
            "respect_robots": {"type": "boolean", "default": True},
        },
        "required": ["mode", "url"],
    },
}

SCRAPE_JOB_STATUS = {
    "name": "scrape_job_status",
    "description": "Check a background scrape job. Returns status, progress events, record counts, and artifact paths.",
    "parameters": {
        "type": "object",
        "properties": {"job_id": {"type": "string", "description": "Job id returned by scrape_job_start"}},
        "required": ["job_id"],
    },
}

SCRAPE_JOB_CANCEL = {
    "name": "scrape_job_cancel",
    "description": "Request cancellation of a running scrape job.",
    "parameters": {
        "type": "object",
        "properties": {"job_id": {"type": "string"}},
        "required": ["job_id"],
    },
}
