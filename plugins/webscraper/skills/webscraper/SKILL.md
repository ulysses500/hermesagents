---
name: webscraper
description: Scrape web pages into structured records inside Hermes. Use when the user asks to extract data from a site, monitor a page, turn a listing into CSV/JSON, or scrape many pages with pagination.
version: 1.0.0
metadata:
  hermes:
    tags: [scraping, web, extraction, csv, json, browser]
    category: web
---

# Web scraper

Use the `webscraper` tools instead of writing ad-hoc requests or launching a
browser yourself. The tools share an SSRF guard, robots.txt checks, per-domain
rate limits, response caps, and an audit log.

## Choose the tool

| Task | Tool |
|---|---|
| Inspect a page, find selectors, see repeated lists | `scrape_page` |
| Extract with known CSS selectors / many pages | `scrape_extract` |
| Extract from a plain-English description | `scrape_smart` |
| Long or browser-heavy run | `scrape_job_start` + `scrape_job_status` |
| Quick chat command | `/scrape <url> [| instruction]` |

## Recommended flow

1. `scrape_page` with the URL.
2. Read `collections` — each has a `selector`, `count`, `sample`, and suggested `fields`.
3. Call `scrape_extract` with one collection's `selector` as `container` and
   its `fields`, or write your own.
4. If selectors are unclear, call `scrape_smart` with an instruction such as
   `"every product: name, price, rating, and URL"`.
5. Read the returned `artifacts` paths for the complete CSV/JSON/JSONL.

## Field shape

```json
{
  "container": "article.product",
  "fields": [
    {"name": "title", "selector": "h2 a", "attr": "text"},
    {"name": "url", "selector": "h2 a", "attr": "href"},
    {"name": "image", "selector": "img", "attr": "src"},
    {"name": "price", "selector": ".price", "attr": "text"},
    {"name": "tags", "selector": ".tags a", "attr": "text", "all": true}
  ]
}
```

Selectors are relative to the container. `attr` may be `text`, `html`, `href`,
`src`, `srcset`, `content`, or any HTML attribute. URLs are resolved against
the page.

## Pagination

```json
{
  "pagination": {
    "enabled": true,
    "nextSelector": "li.next a",
    "maxPages": 5,
    "delayMs": 800,
    "sameSite": true
  }
}
```

Pagination only follows same-host links by default, detects loops, honors the
record cap, and paces requests. Use `scrape_job_start` for more than a few pages.

## Safety and limits

- Public `http`/`https` pages only. Localhost, private ranges, link-local,
  metadata endpoints, and `.local`/`.internal` hosts are blocked.
- Robots.txt is checked by default. Leave `respect_robots` on unless the user
  owns the site and asks otherwise.
- No login, paywall, or CAPTCHA bypass. Do not ask the tools to defeat access
  controls; say plainly that this is out of scope.
- `scrape_smart` sends a minimized, redacted page sample to the active Hermes
  model. Do not use it on pages with credentials or secret tokens; prefer
  `scrape_extract` with explicit selectors there.
- Outputs go under the webscraper data directory (`runs/<id>/`). Read the
  artifact paths from the tool result instead of guessing.
- Stealth is best-effort: a real Chrome user agent, TLS fingerprint, persistent
  profile, and humanized pacing. No scraper is truly undetectable.

## Background jobs

`scrape_job_start` returns a `jobId`. Poll with `scrape_job_status`; cancel with
`scrape_job_cancel`. Jobs survive Hermes restarts as on-disk `job.json` files.
