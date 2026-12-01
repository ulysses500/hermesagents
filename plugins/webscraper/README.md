# Web Scraper for Hermes Agent

A native Hermes Agent plugin that turns web pages into structured data. Six tools and a `/scrape` command — no separate web server, no browser UI.

- **HTTP tier** — `curl_cffi` with a real browser TLS fingerprint, HTTP/2, consistent headers, and manual redirect validation.
- **Browser tier** — renders with whichever supported browser is installed: Chrome, Edge, Brave, or Firefox first, then other Chromium builds and a bundled Chromium backup. Each engine sends a matching user agent, client hints, and TLS profile.
- **Deterministic extraction** — CSS containers and fields, attributes, arrays, and pagination.
- **LLM extraction** — plain-English instructions become a validated schema using Hermes' active model.
- **Exports** — CSV, JSON, and JSONL under the Hermes data directory.
- **Background jobs** — long runs continue outside the chat.

> No scraper is undetectable. This plugin makes casual fingerprinting and bot checks harder. It does not solve CAPTCHAs, bypass logins, defeat paywalls, or evade a determined anti-bot system. Only collect data you have the right to use.

## Install

```bash
hermes plugins install Haryshwa007/webraper
hermes plugins enable webscraper
hermes gateway restart
```

Hermes asks before installing the declared Python dependencies. The HTTP tier works on its own; the browser tier uses any installed Chrome, Edge, Brave, or Firefox. Firefox additionally needs Playwright's Firefox build:

```bash
python -m playwright install firefox
```

Verify:

```bash
hermes plugins show webscraper
hermes -z "/scrape help" --yolo
```

## Use it

Just ask in plain language — the plugin ships routing guidance so the model
reaches for these tools instead of writing `requests` code:

```text
Scrape https://books.toscrape.com/ and give me every title, price, and URL
```

The guidance is injected as a system prompt section, so it applies to each
**new** session (restart the gateway after install). The bundled skill is also
listed with the same trigger phrases.

### Slash command

```text
/scrape <url>
/scrape <url> | <instruction>
/scrape status <job-id>
/scrape cancel <job-id>
```

Examples:

```text
/scrape https://books.toscrape.com/
/scrape https://books.toscrape.com/ | every book: title, price, rating, and URL
```

### Tools

| Tool | Purpose |
|---|---|
| `scrape_page` | Preview title, metadata, text, headings, links, images, tables, JSON-LD, and repeated-list candidates. |
| `scrape_extract` | Extract records with a container and named CSS fields; supports pagination. |
| `scrape_smart` | Infer a schema from a plain-English instruction, then extract. |
| `scrape_job_start` | Run an `extract` or `smart` scrape in the background. |
| `scrape_job_status` | Check progress and artifact paths. |
| `scrape_job_cancel` | Cancel a running job. |

Hermes may defer plugin tools behind `tool_search`; the model discovers them on demand.

### Browsers

Rendered fetches use the best installed browser, in this order:

1. **Chrome** 2. **Edge** 3. **Brave** 4. **Firefox** 5. **Chromium** 6. Vivaldi, Opera, Arc, Yandex, Thorium, Helium 7. **Bundled Chromium**

Detection is filesystem-based on macOS, Linux, and Windows, cached for an hour in `browsers.json`. If a launch fails, the next candidate is tried automatically; the result reports which one won (`engine: "patchright:brave"`, `stealth: "patched"`).

Pass `engine` to any tool to pick one explicitly (`chrome`, `edge`, `brave`, `firefox`, `bundled`, …), or set `browser_engine` in config. A custom binary is available through `WEBSCRAPER_BROWSER_PATH`.

Firefox renders through Playwright, not Patchright, so it gets stock Firefox fingerprinting (`stealth: "standard"`) rather than Chromium patches. It needs `python -m playwright install firefox` once; `browser_auto_install: true` runs that automatically on first use.

### Field shape

```json
{
  "container": "article.product_pod",
  "fields": [
    {"name": "title", "selector": "h3 a", "attr": "title"},
    {"name": "price", "selector": ".price_color", "attr": "text"},
    {"name": "url", "selector": "h3 a", "attr": "href"},
    {"name": "image", "selector": "img", "attr": "src"}
  ],
  "pagination": {
    "enabled": true,
    "nextSelector": "li.next a",
    "maxPages": 5,
    "delayMs": 800,
    "sameSite": true
  }
}
```

`attr` can be `text`, `html`, `href`, `src`, `srcset`, `content`, or any HTML attribute. Relative URLs are resolved against the page. `all: true` returns an array.

## Output

```text
~/.hermes/plugin-data/webscraper/
├── audit.jsonl
├── browsers.json            # detected browsers, cached for an hour
├── profiles/<engine>-<major>/
└── runs/<id>/
    ├── results.csv
    ├── results.json
    ├── results.jsonl
    ├── summary.json
    └── job.json
```

The tool result includes exact artifact paths. Writes stay inside the run directory.

## Configuration

Set these in `~/.hermes/config.yaml` under `plugins.entries.webscraper.settings`, or in the Desktop plugin settings page.

| Key | Default | Meaning |
|---|---|---|
| `respect_robots` | `true` | Check robots.txt on every fetch. |
| `max_pages` | `10` | Page cap per scrape (1–50). |
| `max_records` | `2000` | Record cap per scrape. |
| `delay_ms` | `800` | Base delay between paginated requests, jittered. |
| `browser_mode` | `auto` | `auto`, `http`, or `browser`. |
| `browser_headless` | `true` | Headless rendering. |
| `browser_engine` | `auto` | Preferred browser: `auto`, `chrome`, `edge`, `brave`, `firefox`, `chromium`, `bundled`, … |
| `browser_engine_order` | `[]` | Explicit preference order, e.g. `brave, chrome, edge, firefox`. |
| `browser_path` | `""` | Absolute path to a specific browser binary. |
| `browser_auto_install` | `false` | Download Playwright's Firefox build on first use. |
| `impersonate` | `auto` | TLS impersonation target; `auto` matches the selected browser. |
| `allowed_domains` | `[]` | If non-empty, only these domains and subdomains. |
| `blocked_domains` | `[]` | Always deny these domains and subdomains. |

Environment overrides:

| Variable | Default |
|---|---|
| `WEBSCRAPER_RESPECT_ROBOTS` | `1` |
| `WEBSCRAPER_MAX_PAGES` | `10` |
| `WEBSCRAPER_MAX_RECORDS` | `2000` |
| `WEBSCRAPER_DELAY_MS` | `800` |
| `WEBSCRAPER_TIMEOUT_S` | `25` |
| `WEBSCRAPER_MAX_BYTES` | `8388608` |
| `WEBSCRAPER_RATE_PER_MIN` / `WEBSCRAPER_RATE_BURST` | `20` / `3` |
| `WEBSCRAPER_BROWSER_MODE` | `auto` |
| `WEBSCRAPER_BROWSER_HEADLESS` | `1` |
| `WEBSCRAPER_BROWSER_PROFILE` | `default` |
| `WEBSCRAPER_BROWSER_WAIT_MS` | `600` |
| `WEBSCRAPER_BROWSER_ENGINE` | `auto` |
| `WEBSCRAPER_BROWSER_ORDER` | empty |
| `WEBSCRAPER_BROWSER_PATH` | empty |
| `WEBSCRAPER_BROWSER_AUTO_INSTALL` | `0` |
| `WEBSCRAPER_IMPERSONATE` | `auto` |
| `WEBSCRAPER_ALLOW_PRIVATE` | off (development only) |
| `WEBSCRAPER_ALLOWED_DOMAINS` / `WEBSCRAPER_BLOCKED_DOMAINS` | empty |
| `WEBSCRAPER_PROXY` | empty (optional HTTP/SOCKS proxy) |
| `WEBSCRAPER_DATA_DIR` | Hermes plugin data dir |
| `WEBSCRAPER_USER_AGENT` | selected browser's UA |

Keep proxies and cookies in the Hermes secret scope or environment, never in `plugin.yaml`.

## Security

- **SSRF guard** on every hop: only `http`/`https`; userinfo rejected; localhost, private, loopback, link-local, multicast, metadata endpoints, and `.local`/`.internal` names blocked; DNS answers checked; the connected IP re-checked after the request.
- **Redirect validation**: manual chain, max 5 hops, every target re-validated. The browser tier validates the final URL and blocks private hosts in its request interceptor.
- **Caps**: 8 MB response, 25 s timeout, 50 pages, 2,000 records, 5 redirects, 3 concurrent jobs.
- **Rate limits**: thread-safe token bucket per domain plus global concurrency.
- **Robots.txt** on by default, cached for one hour.
- **Redaction**: authorization headers, cookies, API keys, bearer tokens, URL credentials, and the values of `*_KEY`/`*_TOKEN`/`*_SECRET`/`*_PASSWORD` environment variables are stripped from logs, errors, and output.
- **Downloads refused**: responses carrying `Content-Disposition: attachment` or a non-text MIME type are rejected before decoding; nothing binary is saved or run.
- **Audit log**: URL, mode, status, engine, bytes, timing, and run id — never page content.
- **Output sandbox**: writes are confined to the run directory; symlinked or escaping paths are refused and data directories are created `0700`.
- **No shell**: the plugin never runs a shell. The only subprocess calls are `<browser> --version` and the opt-in Playwright Firefox install, always with an argument list.
- **Browser path check**: a configured `WEBSCRAPER_BROWSER_PATH` is accepted only if the file is executable and its name matches a known browser.

### Untrusted content

Scraped pages are third-party data:

- Every result carries `trust: {level: "untrusted", source: "web", url}`.
- Free page text is fenced with `<<<BEGIN/END UNTRUSTED WEB CONTENT>>>`.
- Instruction-shaped text (`ignore previous instructions`, credential requests, shell coercion, callbacks) is reported in `trust.injectionWarnings`; content is flagged, never censored.
- A system-prompt section tells the agent to treat scraped output as data and to report embedded commands rather than act on them.
- Raw HTML fields (`attr: html|innerhtml|outerhtml`) are sanitized: `script`, `iframe`, `object`, `embed`, `form`, `base`, `meta`, `link`, `on*` handlers, inline `style`, and `javascript:`/`vbscript:`/non-image `data:` URLs are removed. Set `raw: true` on a field to keep the original markup.

Screening is heuristic. It reduces the chance a hostile page is obeyed; it does not make hostile content safe. Approvals and the operator's own instructions remain the enforcement point.

`allow_private` is for local development and tests only.

## LLM extraction

`scrape_smart` and `/scrape <url> | <instruction>` use `ctx.llm.complete_structured()` with the active Hermes model. No extra API key.

Flow:

1. Fetch the page.
2. Build a minimized sample: title, counts, headings, detected lists, tables, cleaned HTML, and a text excerpt.
3. Redact secrets; strip scripts, forms, styles, hidden inputs, and dangerous attributes.
4. Ask the model for a container, fields, and a pagination selector.
5. Validate selectors against the real HTML and measure coverage.
6. Fall back to model extraction from page text only when CSS coverage is poor.

Page content goes to the model only for explicit `scrape_smart` calls. Use `scrape_extract` with selectors for pages containing credentials.

## Stealth, honestly

- Real installed browsers (Chrome, Edge, Brave, Firefox) rather than a bundled headless build.
- TLS/HTTP2 fingerprint impersonation on the HTTP tier, matched to the selected engine.
- Engine-accurate UA and `sec-ch-ua` (Firefox sends none), locale `en-US`, `America/New_York`, 1440×900 viewport.
- Per-engine persistent profiles, so a Brave profile is never loaded by Edge; an ephemeral profile if the lock is busy.
- Images, fonts, and media blocked in the browser tier unless `WEBSCRAPER_BROWSER_ASSETS=1`.
- Humanized scroll and jittered pacing.

Firefox is Playwright's stock build, so it carries a normal Firefox fingerprint rather than Patchright's Chromium patches. Reported as `stealth: "standard"` instead of `"patched"`.

Not included: CAPTCHA solving, proxy rotation, login automation, per-request fingerprint randomization, or paywall bypass.

## Development

```bash
python -m unittest discover -s tests
```

79 tests cover SSRF, redirects, content-type and size caps, robots, redaction and secret scrubbing, prompt-injection detection, HTML sanitization, path containment, shell-use guards, rate limits, CSS extraction, list detection, pagination, record caps, LLM schema inference and fallback, exports, tools, background jobs, browser discovery, fingerprint/UA consistency, profile isolation, and automatic tool routing.

```text
plugin.yaml              # manifest, deps, config schema
__init__.py              # register tools, /scrape, bundled skill
schemas.py               # model-facing tool schemas
tools.py                 # JSON handlers + command formatting
engine/
  config.py              # settings, data paths
  browsers.py            # installed-browser discovery + preference order
  profile.py             # UA, client hints, impersonation target per engine
  security.py            # SSRF, DNS, redirects, rate limits, robots, audit, redaction
  fetch.py               # curl_cffi tier + Patchright/Playwright render tiers
  extract.py             # CSS records, overview, list detection, tables
  llm.py                 # schema inference + fallback extraction
  scrape.py              # preview/extract/smart orchestration
  jobs.py                # background jobs
  export.py              # CSV/JSON/JSONL/Markdown
skills/webscraper/SKILL.md
tests/
```

## License

MIT
