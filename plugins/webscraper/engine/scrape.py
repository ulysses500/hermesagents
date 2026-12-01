"""Scrape orchestration: preview, deterministic extraction, smart extraction, pagination."""

from __future__ import annotations

import dataclasses
import json
import random
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse, urlunparse

from .config import Settings, runs_dir, safe_child, safe_component
from .export import write_json, write_records
from .extract import (
    detect_collections,
    extract_records,
    page_overview,
    parse_html,
    select_elements,
)
from .fetch import fetch
from .security import ScrapeError, audit, clip, redact_url, same_site
from .llm import extract_with_llm, infer_schema

Event = Callable[[dict[str, Any]], None]

_NEXT_FALLBACKS = (
    'a[rel="next"]',
    'link[rel="next"]',
    "li.next a",
    "a.next",
    ".pagination a.next",
    ".pagination-next a",
    'a[aria-label="Next"]',
    'a[aria-label="Next page"]',
)

_FORMATS = ("csv", "json", "jsonl")


def _emit(on_event: Event | None, event: dict[str, Any]) -> None:
    if on_event:
        try:
            on_event(event)
        except Exception:
            pass


def _sleep(seconds: float, should_cancel) -> None:
    end = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < end:
        if should_cancel and should_cancel():
            raise ScrapeError("Scrape cancelled.", "cancelled", 499)
        time.sleep(min(0.1, end - time.monotonic()))


def _run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _apply_options(settings: Settings, request: dict[str, Any]) -> Settings:
    options = request.get("options") if isinstance(request.get("options"), dict) else {}
    changes: dict[str, Any] = {}
    if bool(options.get("allow_private", False)):
        changes["allow_private"] = True
    browser = str(request.get("browser") or options.get("browser") or "").strip().lower()
    if browser in {"http", "browser", "auto"}:
        changes["browser_mode"] = browser
    engine = str(request.get("engine") or options.get("engine") or "").strip().lower()
    if engine and engine != "auto":
        changes["browser_engine"] = engine
    if options.get("respect_robots") is False:
        changes["respect_robots"] = False
    if options.get("proxy"):
        changes["proxy"] = str(options["proxy"])
    if request.get("max_bytes"):
        try:
            changes["max_bytes"] = max(64 * 1024, min(64 * 1024 * 1024, int(request["max_bytes"])))
        except (TypeError, ValueError):
            pass
    return dataclasses.replace(settings, **changes) if changes else settings


def _normalize_fields(fields: Any) -> list[dict[str, Any]]:
    if not isinstance(fields, list):
        return []
    normalized = []
    for index, raw in enumerate(fields):
        if isinstance(raw, str):
            normalized.append({"name": f"field_{index + 1}", "selector": raw, "attr": "text", "all": False})
        elif isinstance(raw, dict):
            name = re.sub(r"[^A-Za-z0-9_]+", "_", str(raw.get("name") or f"field_{index + 1}")).strip("_").lower()
            selector = str(raw.get("selector") or "").strip()
            if not name or not selector:
                continue
            normalized.append(
                {
                    "name": name,
                    "selector": selector,
                    "attr": str(raw.get("attr") or "text").strip() or "text",
                    "all": bool(raw.get("all", False)),
                }
            )
    return normalized


def _pagination(request: dict[str, Any], settings: Settings) -> dict[str, Any]:
    raw = request.get("pagination") if isinstance(request.get("pagination"), dict) else {}
    enabled = bool(raw.get("enabled", request.get("max_pages", 1) not in (None, 1)))
    try:
        max_pages = int(raw.get("maxPages") or raw.get("max_pages") or request.get("max_pages") or (settings.max_pages if enabled else 1))
    except (TypeError, ValueError):
        max_pages = 1
    max_pages = max(1, min(settings.max_pages, max_pages))
    try:
        delay_ms = int(raw.get("delayMs", raw.get("delay_ms", request.get("delay_ms", settings.delay_ms))))
    except (TypeError, ValueError):
        delay_ms = settings.delay_ms
    return {
        "enabled": enabled and max_pages > 1,
        "nextSelector": str(raw.get("nextSelector") or raw.get("next_selector") or request.get("next_selector") or "").strip(),
        "maxPages": max_pages,
        "delayMs": max(0, delay_ms),
        "sameSite": bool(raw.get("sameSite", True)),
    }


def _find_next(html_text: str, current_url: str, selector: str) -> tuple[str, str]:
    doc = parse_html(html_text)
    selectors = [selector] if selector else list(_NEXT_FALLBACKS)
    for candidate in selectors:
        try:
            nodes = select_elements(doc, candidate)
        except ScrapeError:
            if selector:
                raise
            continue
        for node in nodes:
            href = node.get("href") if hasattr(node, "get") else None
            if href:
                return href.strip(), candidate
    return "", selector


def _absolute(current_url: str, href: str) -> str:
    from urllib.parse import urljoin

    url = urljoin(current_url, href)
    parsed = urlparse(url)._replace(fragment="")
    return urlunparse(parsed)


def _trim_records(records: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    return records[: max(0, limit)]


def scrape(
    request: dict[str, Any],
    *,
    settings: Settings | None = None,
    ctx: Any = None,
    on_event: Event | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run a scrape. Returns a JSON-serializable result envelope."""
    started = time.monotonic()
    settings = _apply_options(settings or Settings.from_env(ctx), request)
    url = str(request.get("url") or "").strip()
    if not url:
        raise ScrapeError("A URL is required.", "invalid_url", 400)
    mode = str(request.get("mode") or "preview").strip().lower()
    if mode not in {"preview", "extract", "smart"}:
        raise ScrapeError("mode must be preview, extract, or smart.", "invalid_mode", 400)
    if mode == "extract" and not _normalize_fields(request.get("fields")):
        raise ScrapeError("scrape_extract needs at least one field with a CSS selector.", "invalid_field", 400)
    if mode == "smart" and not str(request.get("instruction") or "").strip():
        raise ScrapeError("scrape_smart needs a plain-English instruction.", "missing_instruction", 400)

    pagination = _pagination(request, settings)
    max_records = settings.max_records
    if request.get("limit"):
        try:
            max_records = min(max_records, max(1, int(request["limit"])))
        except (TypeError, ValueError):
            pass
    export_formats = [f for f in (request.get("formats") or _FORMATS) if str(f).lower() in {"csv", "json", "jsonl", "md"}]
    run_id = safe_component(str(request.get("run_id") or _run_id()), "run")
    run_dir = safe_child(runs_dir(), run_id)
    run_dir.mkdir(parents=True, exist_ok=True)

    _emit(on_event, {"type": "status", "message": "Checking the target and robots.txt…", "url": redact_url(url)})
    result: dict[str, Any] = {
        "ok": True,
        "mode": mode,
        "url": redact_url(url),
        "runId": run_id,
        "runDir": str(run_dir),
        "pages": 0,
        "recordCount": 0,
        "records": [],
        "overview": None,
        "collections": [],
        "inference": None,
        "artifacts": {},
        "haltReason": "",
    }

    fields = _normalize_fields(request.get("fields"))
    container = str(request.get("container") or "").strip()
    instruction = str(request.get("instruction") or "").strip()
    records: list[dict[str, Any]] = []
    visited: set[str] = set()
    current_url = url
    first_fetch = None
    page = 1
    inferred_pagination = ""
    smart_strategy = "css"

    while current_url and page <= pagination["maxPages"]:
        if should_cancel and should_cancel():
            raise ScrapeError("Scrape cancelled.", "cancelled", 499)
        if current_url in visited:
            result["haltReason"] = "Pagination loop detected."
            break
        visited.add(current_url)
        _emit(
            on_event,
            {"type": "status", "message": f"Fetching page {page}…", "url": redact_url(current_url), "page": page},
        )
        fetched = fetch(current_url, settings, should_cancel=should_cancel, referer=url if page > 1 else "")
        if first_fetch is None:
            first_fetch = fetched
        if fetched.status >= 400 and page == 1:
            raise ScrapeError(
                f"The server returned HTTP {fetched.status}.",
                "http_error",
                502 if fetched.status >= 500 else 400,
            )

        if mode == "preview":
            overview = page_overview(fetched.text, fetched.final_url)
            collections = detect_collections(fetched.text, fetched.final_url)
            result["overview"] = overview
            result["collections"] = collections
            result["pages"] = 1
            break

        if mode == "smart" and page == 1:
            _emit(on_event, {"type": "status", "message": "Inferring an extraction schema with the active model…"})
            inference = infer_schema(ctx, fetched.text, fetched.final_url, instruction, max_records=max_records)
            container = inference["container"]
            fields = inference["fields"]
            inferred_pagination = inference.get("paginationSelector") or ""
            smart_strategy = str(inference.get("strategy") or "css")
            if not pagination["nextSelector"] and inferred_pagination and pagination["enabled"]:
                pagination["nextSelector"] = inferred_pagination
            records.extend(inference.get("records") or [])
            result["inference"] = {
                key: inference.get(key)
                for key in ("container", "fields", "paginationSelector", "confidence", "strategy", "coverage", "notes", "pageError")
            }
        else:
            if mode == "smart" and smart_strategy == "llm":
                page_records = extract_with_llm(
                    ctx,
                    fetched.text,
                    fetched.final_url,
                    instruction,
                    fields,
                    max_records=max(1, max_records - len(records)),
                )
            else:
                page_records = extract_records(
                    fetched.text,
                    container=container,
                    fields=fields,
                    base_url=fetched.final_url,
                    max_records=max_records - len(records),
                )
            records.extend(page_records)
            if page == 1:
                result["overview"] = page_overview(fetched.text, fetched.final_url)
                result["collections"] = detect_collections(fetched.text, fetched.final_url, limit=3)

        result["pages"] = page
        _emit(
            on_event,
            {
                "type": "page",
                "page": page,
                "url": redact_url(fetched.final_url),
                "found": len(records),
                "total": len(records),
            },
        )
        if len(records) >= max_records:
            result["haltReason"] = f"Record cap reached ({max_records})."
            break

        if not pagination["enabled"] or page >= pagination["maxPages"]:
            break
        try:
            href, used_selector = _find_next(fetched.text, fetched.final_url, pagination["nextSelector"])
        except ScrapeError:
            href = ""
            used_selector = ""
        if not href:
            break
        next_url = _absolute(fetched.final_url, href)
        if not same_site(next_url, url) and pagination["sameSite"]:
            result["haltReason"] = "Next page is on a different host; pagination stopped."
            break
        current_url = next_url
        pagination["nextSelector"] = used_selector or pagination["nextSelector"]
        page += 1
        delay = (pagination["delayMs"] / 1000.0) * random.uniform(0.8, 1.35)
        if delay:
            _emit(on_event, {"type": "status", "message": f"Waiting {delay:.1f}s before page {page}…"})
            _sleep(delay, should_cancel)

    records = records[:max_records]
    result["recordCount"] = len(records)
    result["records"] = _trim_records(records, max(1, int(request.get("preview_limit") or 25)))
    result["truncated"] = len(records) > len(result["records"])
    result["pages"] = result["pages"] or 1
    result["elapsedMs"] = int((time.monotonic() - started) * 1000)
    if first_fetch is not None:
        result["fetch"] = first_fetch.meta()
    result["pagination"] = {
        "enabled": pagination["enabled"],
        "maxPages": pagination["maxPages"],
        "nextSelector": pagination["nextSelector"] or inferred_pagination,
    }

    meta = {
        "url": redact_url(url),
        "finalUrl": result.get("fetch", {}).get("finalUrl", ""),
        "mode": mode,
        "pages": result["pages"],
        "count": len(records),
        "instruction": clip(instruction, 500),
        "inference": result.get("inference"),
    }
    artifacts: dict[str, str] = {}
    if mode in {"extract", "smart"}:
        artifacts = write_records(run_dir, records, formats=export_formats, basename="results", meta=meta)
    summary_path = write_json(run_dir / "summary.json", {**result, "records": records[:20]})
    artifacts["summary"] = summary_path
    result["artifacts"] = artifacts

    audit(
        {
            "event": "scrape",
            "url": redact_url(url),
            "mode": mode,
            "pages": result["pages"],
            "records": len(records),
            "engine": result.get("fetch", {}).get("engine", ""),
            "run": run_id,
            "ok": True,
        }
    )
    _emit(on_event, {"type": "done", "records": len(records), "pages": result["pages"], "runId": run_id})
    return result
