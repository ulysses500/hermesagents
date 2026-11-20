# hermesagents

**A self-hosted office agent in one Docker container.** Hermes (the agent),
its web dashboard, and a private SearXNG metasearch instance run side by side on
your own machine. No account with this project, no cloud dependency beyond the
model API you choose.

```
container
├── hermes gateway      Telegram / WhatsApp
├── dashboard           :9119, basic auth
└── searxng (granian)   127.0.0.1:8888, loopback only
```

This file is the operating guide: what to do, in order, and exactly where every
setting and file ends up. For per-OS install detail (Windows paths, Docker
Desktop setup, moving data between machines) see [SETUP.md](SETUP.md).

---

## What you need

| | |
|---|---|
| Docker | Docker Desktop (macOS / Windows) or Docker Engine + compose plugin (Ubuntu) |
| Disk | ~6 GB free (image is ~4 GB, plus volume and build cache) |
| RAM | ~2 GB free |
| Model key | A DeepInfra API key — <https://deepinfra.com/dash/api_keys> |
| Telegram (optional) | A bot token from [@BotFather](https://t.me/BotFather) and your numeric ID from [@userinfobot](https://t.me/userinfobot) |

The repo is private, so cloning needs a GitHub token with `repo` scope (or an
SSH remote). See [SETUP.md § 2](SETUP.md).

---

## Setup, in order

### 1. Get the code

```sh
git clone https://github.com/ulysses500/hermesagents.git
cd hermesagents
cp .env.example .env
nano .env           # DEEPINFRA_API_KEY, dashboard login, optional Telegram
```

Everything below is run from this folder, on the host — never inside the
container.

### 2. Fill in `.env`

**This file is authoritative.** It is gitignored, and on every start the
container copies its values over `/opt/data/.env`, so it beats anything the
dashboard saved in the volume. Empty means "not set": the key is then left to
the volume, or the feature stays off and the log says so.

The dashboard login also comes from here by default:

```sh
HERMES_DASHBOARD_BASIC_AUTH_USERNAME=admin
HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=change-me
```

Leave the password empty to keep the seeded `admin`/`admin` fallback.

### 3. Build and start

```sh
docker compose up -d --build
docker compose logs -f
```

The first build downloads the Hermes base image and installs LibreOffice and
friends, so expect several minutes and a few GB of traffic. `Ctrl-C` leaves the
container running; the logs are only a viewer.

`docker compose up -d` on later runs reuses the built image. It does **not**
pick up a new Hermes version — see [Updating](#updating).

### 4. Open the dashboard

<http://localhost:9119>

First-boot login is **`admin` / `admin`**. Nothing off this machine can reach
the port (it is bound to `127.0.0.1`), which is why that default is acceptable
for the first few minutes.

### 5. Finish setup in the popup

The popup appears only when something is still missing, and it shows **only the
fields that are missing**:

| What is already configured | What the popup asks for |
|---|---|
| nothing | model key + dashboard username/password |
| model key present | username + password only |
| login already changed | model key only |
| login pinned in `.env` | model key only (never the login) |
| both | nothing — no popup |

Where a value is written depends on what you chose in step 2:

| Field | Saved to |
|---|---|
| Model API key | `/opt/data/.env` as `DEEPINFRA_API_KEY`, then synced back to `./.env` |
| Dashboard username + password | `./.env` is authoritative; if it does not pin the login, `/opt/data/config.yaml` → `dashboard.basic_auth` (scrypt hash) |

A key is never re-asked once it exists anywhere. If `./.env` contains
`HERMES_DASHBOARD_BASIC_AUTH_USERNAME` / `_PASSWORD`, the login section is not
shown at all — only editing `.env` changes it.

Press **Save**. If the password was written to `config.yaml`, the dashboard
restarts to apply it — about a minute, then the page reloads and you may be
sent to `/login`. The popup does not come back, because it records
`onboarding.seen` in `config.yaml`.

**Later** dismisses it only for the current browser session.

Change a `config.yaml` password without the popup:

```sh
docker exec -it office-agent set-dashboard-password
```

If the login is pinned in `.env`, that command refuses and tells you to edit
`.env` instead — env values beat `config.yaml` at runtime.

### 6. Optional: Telegram

Create a **dedicated** bot with [@BotFather](https://t.me/BotFather) (`/newbot`)
and enter the token on the dashboard's **Channels → Telegram** page (there is a
Test button), or put it in `.env` before starting.

Also set the allowed user list — your numeric ID from
[@userinfobot](https://t.me/userinfobot), comma-separated for several people.
Without it the bot denies every sender and logs
`No env user allowlists configured`.

A bot can only be polled by one process at a time. If another Hermes gateway on
your network uses the same token, messages land on whichever wins the race —
the classic "it answered twice, then went silent". Use a second bot, or stop the
other gateway.

### 7. Check that it works

```sh
# agent is up
docker exec office-agent hermes --version

# dashboard answers (302 = redirect to the login page)
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9119/

# search works
docker exec office-agent curl -s \
  'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200

# document toolchain is present
docker exec office-agent sh -c 'soffice --version; himalaya --version;
  python3 -c "import pandas, matplotlib"'
```

Then message the bot. It should answer with search-backed replies.

---

## Where everything is stored

There are two places: your **repo folder** (files you edit and commit) and the
**Docker volume** (your live data, which survives rebuilds and updates). They
are deliberately separate so an update can never wipe your setup.

### On your machine — the repo folder

| Path | What it is | In git? |
|---|---|---|
| `.env` | **Your local config**: model key, Telegram, dashboard login | no — copy from `.env.example` |
| `.env.example` | The template, every value empty | yes |
| `docker-compose.yml` | One service, the named volume, the dashboard port | yes |
| `Dockerfile` | Hermes base + SearXNG + office toolchain | yes |
| `seed/` | The starter profile copied into the volume **on first boot only** | yes |
| `seed/config.yaml` | Model, agent settings, MCP servers, skills, approvals | yes |
| `seed/SOUL.md` | The agent's persona and standing instructions | yes |
| `seed/skills/` | 61 bundled skills | yes |
| `seed/workspace/AGENTS.md` | The full operating manual the agent reads | yes |
| `plugins/onboarding/` | The first-run popup (backend route + injected UI) | yes |
| `plugins/webscraper/` | Web scraper plugin: 6 tools + `/scrape` (bundled, enabled) | yes |
| `env-sync.py`, `envsync/` | Keeps `./.env` and `/opt/data/.env` identical | yes |
| `watch-env.sh` | Optional: recreates the container when `.env` changes | yes |
| `seed-and-run.sh` | First-boot seeder, run inside the container | yes |
| `update-hermes.sh` | Updates Hermes from the published image | yes |
| `update-profile.sh` | Pulls the repo and adds missing profile files | yes |
| `update.sh` | One command: Hermes stable + profile update | yes |
| `backups/` | Volume tarballs made by `--backup` / `--force` | no (gitignored) |
| `SETUP.md` | Per-OS install and troubleshooting | yes |

### Inside the container — the `office-agent-data` volume

The volume is mounted at `/opt/data`. Docker prefixes its name with the project
folder, so a clone into `hermesagents/` creates **`hermesagents_office-agent-data`**.

| Path inside the container | What it holds | How it gets there |
|---|---|---|
| `/opt/data/config.yaml` | **Live settings**: model, agent, approvals, `mcp_servers`, `skills.enabled`, `dashboard.basic_auth` (username + scrypt hash), `onboarding.seen` | copied from `seed/` once, then edited by you and the popup |
| `/opt/data/.env` | **Live keys**, including the model key and dashboard login | kept identical to the host `.env` by `envsync` |
| `/opt/data/SOUL.md` | The agent's persona, as it currently is | copied once from `seed/` |
| `/opt/data/workspace/` | Your working files: `inbox/`, `work/`, `output/`, `templates/`, `archive/` | created by the seeder on every boot |
| `/opt/data/workspace/AGENTS.md` | The operating manual (file naming, intake, approvals) | copied once from `seed/` |
| `/opt/data/skills/` | Installed skills, one directory per skill | copied once; extended by `update-profile.sh` |
| `/opt/data/sessions/` | Conversation history | written at runtime |
| `/opt/data/memories/` | Long-term memory the agent has stored | written at runtime |
| `/opt/data/state.db` | Gateway/dashboard state | written at runtime |
| `/opt/data/auth.json`, `cron/`, `cache/` | OAuth tokens, scheduled jobs, caches | written at runtime |
| `/opt/data/searxng/settings.yml` | SearXNG engines and a generated `secret_key` | created once, on first boot |
| `/opt/data/searxng/limiter.toml` | Upstream limiter defaults | copied once |

### The two `.env` files stay in sync

There are two copies for one reason: the host bind mount is how you edit it
from outside, and `/opt/data/.env` is how the container's processes reach it.

| | `./.env` on the host | `/opt/data/.env` in the volume |
|---|---|---|
| Edited by | you, in an editor | the dashboard (Env page / popup) |
| Mounted at | `/opt/host.env` | native volume path |
| Survives `docker compose down -v` | yes, it lives on your disk | **no** — the volume is deleted |
| Kept in sync | by the `envsync` service, every 2 seconds | same |

The `envsync` service merges the two **key by key** — comments and unrelated
lines survive — and works in both directions:

- edit a value on the host → the volume copy gets it
- save a value in the dashboard → the host file gets it
- if both sides changed the same key, **the host wins**
- deleting a line on one side deletes it on the other
- an empty value on the host (`KEY=`) does not override — delete the line
  instead, so an unfilled template can never wipe your volume
- a user-facing key that exists only in the volume is copied **into** the host
  file, so an existing volume is adopted on first run and dashboard saves made
  while the file was empty are not lost

`.env.example` doubles as that allowlist: only the keys it declares can move
from the volume into your file on their own. Hermes' internal keys
(`TERMINAL_*`, `BROWSER*`, `API_SERVER_KEY`) stay out. Add a key to both files
if you want it managed this way.

Syncing files does not change a running process's environment, so apply a change
with:

```sh
docker compose restart office-agent    # ~10s, changed/added values
docker compose up -d --force-recreate  # only for a brand-new key
```

Watch it happen:

```sh
docker compose logs -f office-agent | grep envsync
# [envsync] host -> volume: DEEPINFRA_API_KEY
```

On a fresh volume the seeder also applies host values before the agent starts,
so the first boot uses what you wrote in `.env` even before the watcher's first
tick.

### Making changes apply automatically

The sync above is automatic; applying values to the running agent is not,
because a process reads its environment at startup. If you edit `.env` often,
opt in to a host-side watcher:

```sh
./watch-env.sh              # recreate the container whenever .env changes
./watch-env.sh --restart    # faster restart, but cannot introduce a new key
./watch-env.sh --once       # apply the current file once and exit
```

It polls every 2 seconds, debounces editor double-writes, and prints what it
did. `Ctrl-C` stops it. Because `--force-recreate` is the default, adding a new
key works without thinking about it; `--restart` is the lighter option when you
only change existing values.

Two things to know before leaving it running:

- a recreate interrupts in-flight conversations and takes a few seconds
- saving a value on the dashboard updates `./.env`, so the watcher will also
  recreate the container after a dashboard save

### Why `seed/` does not overwrite your volume

The seeder only installs the profile when `/opt/data/SOUL.md` is **absent** —
that is, on a genuinely fresh volume. Every later boot prints
`existing profile found ... leaving it untouched`. This is what makes updates
and rebuilds non-destructive.

The practical consequence: **editing `seed/config.yaml` and rebuilding changes
nothing on a machine that is already running.** Use `./update-profile.sh` to add
new skills and create folders, and copy config changes by hand from the diff it
prints.

---

## Working with files

Put documents the agent should read into the inbox:

```sh
docker cp ~/Downloads/brief.docx office-agent:/opt/data/workspace/inbox/
```

Read what it produced:

```sh
docker cp office-agent:/opt/data/workspace/output/ ./delivered/
```

Or browse the volume directly (container stopped is safer for writes):

```sh
docker compose run --rm --no-deps --entrypoint sh office-agent \
  -c 'ls -l /opt/data/workspace/output'
```

The agent is instructed to write deliverables to `output/` and never leave the
only copy in `work/`.

---

## Backup, restore, reset

The volume holds everything that matters. Back it up before risky changes —
`./update.sh --backup` takes one; `--force` does so automatically. A normal
update only adds missing files and does not replace anything.

```sh
# backup (safe while running; stop first for a byte-exact copy)
docker compose stop office-agent
docker compose run --rm -T --no-deps --entrypoint sh office-agent \
  -c 'tar czf - -C /opt/data .' > office-agent-data-$(date +%F).tgz
docker compose start office-agent

# restore
docker compose stop office-agent
docker compose run --rm -T --no-deps --entrypoint sh office-agent \
  -c 'tar xzf - -C /opt/data' < office-agent-data-YYYY-MM-DD.tgz
docker compose up -d

# reset — destroys sessions, files, memories, credentials
docker compose down -v
```

Restoring a volume that predates a Hermes upgrade can mismatch config
migrations. When in doubt, dump the current volume first and compare.

---

## Updating

One command updates both: Hermes to **stable** and the profile's missing files.

```sh
cd hermesagents && ./update.sh
```

It pulls the repo, rebuilds with `--pull` from
`nousresearch/hermes-agent:stable`, recreates the container around the same
volume, then copies missing skills and workspace folders into `/opt/data`. It
reports the Hermes version before and after, plus the skill count.

Nothing is reinstalled: `.env`, the dashboard login, sessions, workspace,
SearXNG settings and plugin data stay in the volume.

| Flag | Effect |
|---|---|
| `--backup` | tarball the volume to `backups/` first |
| `--force` | overwrite existing skill files (implies `--backup`) |
| `--no-build` | files only; no rebuild and no restart |
| `--no-backup` | with `--force`, skip the automatic tarball |

Pin a different base with `HERMES_BASE=... ./update.sh`.

The granular paths still exist:

```sh
./update-hermes.sh              # Hermes from Docker Hub (stable)
./update-hermes.sh v0.24.0      # or pin a release
```

Runs `docker compose build --pull` (the only thing that moves the base image),
recreates the container, and prints the version before and after. `/opt/data` is
never touched.

```sh
./update-profile.sh             # pull repo + rebuild + add new skills
./update-profile.sh --force     # also overwrite existing skill files
./update-profile.sh --no-build  # fast: skills and folders only
```

Pulls `--ff-only`, rebuilds **without** `--pull` (Hermes version unchanged),
adds missing skills and workspace folders, then prints diffs for `config.yaml`,
`SOUL.md`, and `AGENTS.md` without applying them. A backup is opt-in via
`--backup`; `--force` takes one automatically because it can replace edits.

If you cloned before these scripts existed, or just want the files:

```sh
git pull --ff-only
```

`.env` is ignored by git, so a populated file never blocks a pull and can never
be committed.

Hermes' own `hermes update` refuses inside a container by design; the host is
the only place an image can be rebuilt.

---

## Model access

`deepseek-ai/DeepSeek-V4.1-Flash-1017` via DeepInfra's OpenAI-compatible
endpoint. Set `DEEPINFRA_API_KEY` in the popup, on the dashboard's **Env** page,
or in `.env` before starting.

The model id is pinned to a dated snapshot so an alias update cannot silently
change behaviour. `agent.reasoning_effort: high` is set in `seed/config.yaml`
because DeepSeek V4.x defaults to reasoning off; use `medium` for lower latency
or `none` for the cheapest responses.

---

## Search

SearXNG runs from a pinned upstream commit (the `SEARXNG_REF` build arg) and is
wired in through `SEARXNG_URL=http://127.0.0.1:8888`. The profile sets
`web.search_backend: searxng`, so search does not fall through to third-party
keyless tiers.

Settings live on the volume at `/opt/data/searxng/settings.yml`, created on
first boot with a random `secret_key`. Edit it to disable engines that block
datacenter IPs — Google and Startpage frequently do; Bing, DuckDuckGo and
Wikipedia are more reliable.

SearXNG is intentionally not published to the host. Exposing `8888` would hand
the internet an open metasearch proxy.

To upgrade SearXNG, change `SEARXNG_REF` to a newer commit and rebuild.

---

## Skills and MCP servers

**Skills:** all 61 shipped skills are seeded into the volume and enabled — no
toggles to flip. On Linux the list shows 56: the four Apple/macOS skills
(`apple-notes`, `apple-reminders`, `findmy`, `imessage`) are platform-gated, and
`sdlc-review` only appears when the kanban toolset is on. Everything else loads
on demand when a task matches its description; nothing is pinned into every
prompt, so they cost no tokens until used.

**MCP servers:** eight free, vendor-hosted servers are enabled by default. They
need no account or API key, and Hermes connects to them at startup:

| Server | What it adds | Tools |
|---|---|---|
| `context7` | version-specific library docs | 2 |
| `deepwiki` | Q&A over any public GitHub repo | 3 |
| `microsoft-learn` | Microsoft/Azure/.NET docs | 3 |
| `aws-knowledge` | AWS docs and API references | 4 (1 excluded) |
| `wolfram` | Wolfram\|Alpha computation | 3 |
| `trivago` | hotel price comparison | 3 |
| `kiwi` | flight search | 1 (feedback tool opt-in) |
| `twilio-docs` | Twilio documentation search | 2 |

All are declared in `seed/config.yaml` under `mcp_servers`, so a fresh volume
picks them up. Manage them with:

```sh
docker exec -it office-agent hermes mcp list
docker exec -it office-agent hermes mcp add notion        # 66 curated entries
docker exec -it office-agent hermes mcp remove trivago
```

Two catalog entries are deliberately left off: `alltrails` (free, but its
schemas are ~24K tokens — enable only while hiking) and `unreal-engine` (needs
a local Unreal Editor, which this container does not have). The other 56
catalog entries need OAuth or an API key and are installed on demand.

### Plugins

The image bundles the **Web Scraper** plugin and enables it on first boot
(`plugins.enabled` in `seed/config.yaml`). It adds six tools and a `/scrape`
command for turning pages into structured data:

| Tool | Purpose |
|---|---|
| `scrape_page` | preview a page, detect repeated lists, suggest fields |
| `scrape_extract` | deterministic CSS extraction, pagination, CSV/JSON export |
| `scrape_smart` | infer a schema from plain English, then extract |
| `scrape_job_start` / `_status` / `_cancel` | background jobs |

```sh
docker exec -it office-agent hermes plugins list
docker exec -it office-agent hermes plugins doctor webscraper
```

Try it in Telegram:

```text
/scrape https://books.toscrape.com/
/scrape https://books.toscrape.com/ | every book: title, price, rating, url
```

The HTTP tier works out of the box. The optional Patchright/Chrome tier is for
JavaScript-only pages; the image has no Chrome, so those pages fall back with an
error until a browser is added to the image. Plugin data and exports live under
`/opt/data/plugin-data/webscraper`.

To update the bundled copy, replace `plugins/webscraper/` in the repo and run
`docker compose up -d --build`.

---

## Document toolchain

The image ships the tools the office skills actually call, so authoring does not
fail halfway:

| Tool | Used for |
|---|---|
| `libreoffice` (`soffice`) | docx/pptx/xlsx → PDF, xlsx recalculation, slide renders |
| `poppler-utils` (`pdftoppm`) | PDF and slide page images |
| `pandas`, `numpy`, `matplotlib` | finance models, charts |
| `himalaya` (v1.2.0) | the IMAP/SMTP email skill |
| `pygount` | `codebase-inspection` line counts |
| python-docx, openpyxl, python-pptx, pypdf, reportlab | docx/xlsx/pptx/pdf writing |

`himalaya` is pinned to v1.2.0 because the skill documents that command surface.
The email skill still needs your own IMAP/SMTP credentials before it can do
anything.

---

## Troubleshooting

**Build fails on a missing path**
Run from the repo root: the compose file has a `build:` context of `.`.

**Dashboard will not start**
It fails closed without an auth provider. Check
`docker logs office-agent | grep -i dashboard`; the seeder should have created
`dashboard.basic_auth` in `/opt/data/config.yaml`.

**Changed the password but `admin`/`admin` still works**
The login is pinned in `.env`. Hermes resolves
`HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` (and `_PASSWORD_HASH`, `_USERNAME`)
before `config.yaml`, so those lines win. Edit or remove them in `.env`, then
`docker compose up -d --force-recreate`.

**`.env` changes do nothing**
Files sync automatically, but the process environment is read at start:
`docker compose restart office-agent`, and use `--force-recreate` when the key
did not exist before. Check the sync ran with
`docker compose logs office-agent | grep envsync`.

**Values are in the dashboard but not in my `.env`**
They are in `/opt/data/.env`. The sync copies keys declared in `.env.example`
back into the host file on its next tick — look for
`volume -> host (backfill)` in the logs. A key that `.env.example` does not
declare is not copied; add the line to `.env` yourself if you want it there.

**Compose refuses to start: `.env` not found**
The host `.env` is a bind mount, and compose is told not to create it (a
missing file would become an empty directory). Run `cp .env.example .env`.

**`./run: bad interpreter` or CRLF errors**
The checkout got Windows line endings. `.gitattributes` forces LF; re-clone
rather than converting in place.

**Bot answers nothing**
`docker logs office-agent 2>&1 | grep -i telegram`. `No bot token configured`
means the token reached neither `.env` nor the dashboard's Channels page;
`No env user allowlists configured` means the allowed-user list is empty. After
saving a token in the dashboard, `docker compose restart`.

**`docker compose pull` does nothing useful**
The image is built locally as `office-agent:local`. Only
`docker compose build --pull` moves the Hermes version.

More in [SETUP.md](SETUP.md).

---

## Platform notes

- **macOS / Windows:** use Docker Desktop. The compose file uses a *named
  volume* rather than a bind mount, which avoids Windows path and permission
  problems and keeps `/opt/data` owned correctly.
- **Ubuntu:** Docker Engine plus the compose plugin.
- **Line endings:** `.gitattributes` forces LF for shell scripts, and the
  Dockerfile strips CR as a second line of defence.

## Security

- The dashboard is published on `127.0.0.1:9119` only, and its first-boot
  login is `admin`/`admin` — defensible precisely because nothing off-machine
  can reach it. Set a real password before changing the port to `9119:9119` for
  LAN access, and never expose it to the internet without TLS.
- Keep `TELEGRAM_ALLOWED_USERS` set. The agent has shell and file access to the
  volume; anyone who can message it can use those tools within the approval
  policy.
- Approvals are `smart`: edits, deletions, sends, and calendar changes require
  confirmation in the conversation.

## Multi-arch and registry (optional)

The default workflow needs no registry: each machine clones the repo and builds
for its own architecture. Publishing to a registry only saves the build step
when you have several machines.

```sh
echo "$GITHUB_TOKEN" | docker login ghcr.io -u <user> --password-stdin
docker buildx build --platform linux/amd64,linux/arm64 \
  -t ghcr.io/<user>/hermesagents:1.0 --push .
```

Then on any host:

```sh
OFFICE_AGENT_IMAGE=ghcr.io/<user>/hermesagents:1.0 docker compose up -d --no-build
```

`buildx` uses QEMU to build the non-native architecture, so the image you never
boot is the one you cannot vouch for. `--no-build` matters: the compose file
carries a `build:` section, and `up -d` alone may try to build instead of pull.

## Deploying to Railway (legacy)

The Dockerfile still works there: mount a volume at `/opt/data`, set the same
variables, and point the service at port `9119` only if you want the dashboard.
Telegram needs no public networking.
