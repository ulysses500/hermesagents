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

For an interactive setup, run the bundled [config service](#config-service):

```sh
./config-service        # http://127.0.0.1:9120 — responsive local web UI
```

It creates `.env` from `.env.example` when missing, then lets you edit shared
variables, create **multiple named agents** from profile templates (Assistant,
Finance, Lawyer, Marketing, Developer, Industry, Research, Creative) with their
own skills and Telegram bots, and adjust each agent's `config.yaml` — no
hand-editing required. The built-in **Admin** profile always exists and has no
Telegram bot account.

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
```

Everything below is run from this folder, on the host — never inside the
container.

### 2. Configure `.env` and the agent

#### Option A — config service (recommended)

```sh
./config-service        # open http://127.0.0.1:9120
```

The service needs only Python 3.10+ (standard library, nothing to install). On
startup it copies `.env.example` to `.env` if `.env` does not exist yet, then
shows a responsive web UI on `127.0.0.1` for:

- **Environment variables** — every shared key in `.env.example`, grouped by
  section, with secret fields masked, optional commented keys activated only
  when filled, and an "Add variable" form for custom keys. Provider keys sync
  automatically to every named agent's `.env`. Telegram bots are configured per
  agent instead. Comments, ordering, and untouched optional lines are preserved.
- **Agent profiles** — the **Active agents** panel always shows **Admin**
  (default Hermes profile, no Telegram bot account) plus every named agent you
  create. Click a template (Assistant, Finance, Lawyer, Marketing, Developer,
  Industry, Research, Creative), then **Apply to &lt;agent&gt;** to change the
  selected agent's persona/`SOUL.md`, `agent.system_prompt`, and recommended
  `skills.disabled`, or **Add new agent** to create another Hermes home under
  `seed/profiles/<id>/` with its own Telegram bot token and allowed users.
- **Agent config** — model provider/model/base URL/API mode, reasoning effort,
  approvals mode, search backend, and display/telemetry toggles for the selected
  agent, edited in place in its `config.yaml` without stripping comments.
- **Skills** — search and toggle all 62 bundled skills for the selected agent,
  load a profile's recommended set, and review the `find-skills` helper.

Press **Save .env**, **Apply to &lt;agent&gt;**, **Save agent**, **Save config**,
or **Save skills** in each view. The UI repeats the exact next commands
(`docker compose up -d --build`, `docker compose up -d --force-recreate`,
`./update.sh`) with copy buttons. See [Config service](#config-service) for
profiles, agents, the HTTP API, and notes about existing volumes.

#### Option B — edit the files directly

```sh
cp .env.example .env
nano .env           # DEEPINFRA_API_KEY, dashboard login, optional Telegram
```

**This file is authoritative.** It is gitignored, and on every start the
container copies its values over `/opt/data/.env`, so it beats anything the
dashboard saved in the volume. Empty means "not set": the key is then left to
the volume, or the feature stays off and the log says so.

The dashboard login also comes from here by default:

```sh
HERMES_DASHBOARD_BASIC_AUTH_USERNAME=admin
HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=change-me
```

Leave the password empty to keep the seeded `admin`/`admin` fallback. If you
want a different persona, profile definition files live in
`configservice/profiles/`; the config service applies them for you.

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

## Config service

`./config-service` starts a small local web service for configuring the repo
before you build (or before a fresh volume's first boot). It uses only the
Python standard library and writes the same files you would edit by hand.

```sh
./config-service                     # http://127.0.0.1:9120
./config-service --port 9130         # different port
./config-service --root /path/to/repo
./config-service --host 0.0.0.0      # LAN access — set a firewall rule first
```

### Startup behaviour

- If `.env` is missing, it is created from `.env.example` (mode `0600`) on
  startup and on the first request.
- If `.env` already exists, it is left as-is.
- **Admin** is the built-in default Hermes profile (`seed/` → `/opt/data`). It
  always exists and has **no Telegram bot account**. If an older `.env` still
  contains Admin Telegram credentials, the Profiles panel offers a one-click
  **Move bot to a new agent** migration.
- Each named agent gets its own Hermes home at `seed/profiles/<id>/` with
  `config.yaml`, `.env`, `SOUL.md`, and `profile.yaml` (plus `agent.json` for
  config-service metadata). Only that agent's `.env` holds its
  `TELEGRAM_BOT_TOKEN` / `TELEGRAM_ALLOWED_USERS`. One bot per agent.
- The UI is responsive: sidebar navigation on desktop, a compact top tab strip
  and single-column cards on phones/tablets.
- All edits are textual: comments, section headings, ordering, and untouched
  optional (`# KEY=`) lines survive. No YAML round-trip strips comments.
- The service only edits host files (`./.env`, `seed/config.yaml`,
  `seed/SOUL.md`, `seed/profiles/...`); it never calls Docker. The UI shows the
  exact commands to apply changes.
- It binds `127.0.0.1:9120` by default with no authentication. Keep it on
  loopback; do not expose it to the internet.

### What it edits

| UI view | Writes to | Notes |
|---|---|---|
| Environment | `./.env` + shared keys in every `seed/profiles/*/.env` | All shared keys from `.env.example` grouped by section, secret fields masked, optional commented keys activated only when filled, custom `KEY=value` rows. Provider keys sync to named agents; bot/dashboard/channel keys stay per-agent/admin. |
| Profiles → Active agents | `seed/profiles/<id>/` | Create/delete named agents; edit display name and per-agent `TELEGRAM_BOT_TOKEN` / `TELEGRAM_ALLOWED_USERS`. Admin is always present and locked with no bot. |
| Profiles → Templates | `seed/SOUL.md` + `seed/config.yaml` (Admin) or `seed/profiles/<id>/` | **Apply to `<agent>`** replaces the selected agent's persona, `agent.system_prompt` block, and `skills.disabled`. **Add new agent** creates a separate profile home from that template. |
| Agent config | selected agent's `config.yaml` | `model.provider`, `model.default`, `model.base_url`, `model.api_mode`, `agent.reasoning_effort`, `approvals.mode`, `web.search_backend`, `web.keyless_fallback`, and display/telemetry booleans; named agents also have `platforms.telegram.enabled`. |
| Skills | selected agent's `config.yaml` | Search/toggle all bundled skills, load a profile's recommendation, write `skills.disabled`. |

Fresh volumes get everything copied from `seed/` on first boot. Existing
volumes keep their live `/opt/data/config.yaml`, `SOUL.md`, `.env`, sessions,
and workspace; new `seed/profiles/<id>/` directories are added without
overwriting existing agent folders by `seed-and-run.sh` on container start (and
by `./update.sh`). To reset an existing profile/agent, copy the changed files
into the volume or start from a fresh volume (`docker compose down -v` destroys
the volume). `.env` is the exception: it syncs to the volume live via `envsync`,
and new values apply with `docker compose up -d --force-recreate`.

### Profiles and agent templates

Each template ships a tailored `SOUL.md` (in `configservice/profiles/`), an
always-on system prompt, and a recommended skill set:

| Profile | Focus | Skills | Example skills |
|---|---|---|---|
| **Assistant** | Office operations | 33 | `email-inbox-triage`, `microsoft-office`, `pdf`, `meeting-action-items`, `architecture-diagram` |
| **Finance** | Models & valuation | 27 | `3-statement-model`, `dcf-model`, `comps-analysis`, `lbo-model`, `excel-author` |
| **Lawyer** | Legal & compliance | 20 | `grounded-citations`, `document-to-action-items`, `pdf`, `simple-english`, `email-inbox-triage` |
| **Marketing** | Campaigns & growth | 22 | `humanizer`, `popular-web-designs`, `claude-design`, `youtube-content`, `xurl` |
| **Developer** | Software engineering | 30 | `codebase-inspection`, `test-driven-development`, `systematic-debugging`, `github`, `requesting-code-review` |
| **Industry** | Operations & supply chain | 26 | `excel-author`, `maps`, `product-price-monitor`, `live-dashboard`, `meeting-action-items` |
| **Research** | Cited briefs & monitoring | 18 | `arxiv`, `grounded-citations`, `searxng-search`, `rss-feeds`, `competitor-news-monitor` |
| **Creative** | Design, visuals & media | 20 | `claude-design`, `baoyu-infographic`, `manim-video`, `p5js`, `popular-web-designs` |

Every template includes **`find-skills`**, the skill-discovery helper installed
with:

```sh
npx skills add https://github.com/vercel-labs/skills --skill find-skills
```

A copy is bundled at `seed/skills/productivity/find-skills/SKILL.md` so the
agent can discover and install additional skills with `npx skills find <query>`
and `npx skills add <owner/repo@skill>`. To make another installed skill
available to Hermes, place it under `seed/skills/<category>/<name>/SKILL.md`
and run `./update.sh` (or rebuild on a fresh volume). The Skills view lets you
enable/disable any of the 62 bundled skills per selected agent too.

### Active agents and Telegram bots

- **Admin** (id `admin`) is the built-in default Hermes profile. It is always
  listed in the Active agents panel, cannot be deleted, and has **no Telegram
  bot account**. Apply a template to Admin to set its persona and skills.
- **Named agents** are created from a template with **Add new agent** or
  **Create agent**. Each gets a unique id/folder under `seed/profiles/<id>/`
  containing its own `SOUL.md`, `config.yaml`, `.env`, `profile.yaml`, memory,
  sessions, and skills. Rename it or set its Telegram bot in the selected-agent
  panel; **Delete agent** removes its folder (Admin cannot be deleted).
- Each named agent's `.env` keeps its own `TELEGRAM_BOT_TOKEN` and
  `TELEGRAM_ALLOWED_USERS`; one bot per agent. Shared provider keys such as
  `DEEPINFRA_API_KEY` are mirrored from the root `.env` whenever you save the
  Environment view. Hermes' multiplexed gateway serves all active agents.
- If you upgraded from the single-agent setup and root `.env` still has
  Telegram credentials, Admin shows a **Move bot to a new agent** button that
  copies them into a new named agent and clears them from Admin.

### HTTP API (optional, for scripts)

The UI is a thin client over these JSON routes on the same port:

| Method | Route | Body |
|---|---|---|
| `GET` | `/api/health` | — |
| `GET` | `/api/state` | — (env schema/values, config settings, profiles, active agents, skills) |
| `POST` | `/api/env` | `{"values": {"KEY": "value"}, "remove": ["OLD_KEY"]}` — syncs shared keys to agents |
| `POST` | `/api/config` | `{"agent": "admin"\|"<id>", "settings": {"agent.reasoning_effort": "medium"}}` |
| `POST` | `/api/skills` | `{"agent": "admin"\|"<id>", "enabled": ["pdf", "find-skills"]}` (or `"disabled"`) |
| `POST` | `/api/profile` | `{"id": "finance", "agent": "admin"\|"<id>"}` — apply a template |
| `POST` | `/api/agents` | `{"template": "finance", "name": "Finance Bot", "telegram_bot_token": "…", "telegram_allowed_users": "123"}` — create a named agent |
| `POST` | `/api/agents/update` | `{"id": "<id>", "name": "…", "telegram_bot_token": "…", "telegram_allowed_users": "…"}` |
| `POST` | `/api/agents/delete` | `{"id": "<id>"}` — Admin cannot be deleted |
| `POST` | `/api/agents/migrate-bot` | `{"template": "industry", "name": "Industry Agent"}` — move legacy Admin Telegram creds to a new agent |

Errors return `{"ok": false, "error": "..."}` with HTTP 400. For tests or
isolated runs, set `HERMES_CONFIG_ROOT` (or `--root`) plus optional
`HERMES_ENV_FILE`, `HERMES_CONFIG_PATH`, `HERMES_SOUL_PATH`,
`HERMES_SKILLS_DIR`, and `HERMES_PROFILES_DIR` overrides.

---

## Where everything is stored

There are two places: your **repo folder** (files you edit and commit) and the
**Docker volume** (your live data, which survives rebuilds and updates). They
are deliberately separate so an update can never wipe your setup.

### On your machine — the repo folder

| Path | What it is | In git? |
|---|---|---|
| `.env` | **Your local config**: model key, Telegram, dashboard login | no — created by `./config-service` or copied from `.env.example` |
| `.env.example` | The template, every value empty | yes |
| `config-service` | Launcher for the local config web UI | yes |
| `configservice/` | Config UI, templates (`profiles.json`, `profiles/*.md`), agent/env/YAML editors | yes |
| `docker-compose.yml` | One service, the named volume, the dashboard port | yes |
| `Dockerfile` | Hermes base + SearXNG + office toolchain | yes |
| `seed/` | Admin profile + starter data copied into the volume **on first boot only** | yes |
| `seed/config.yaml` | Admin model, agent settings, MCP servers, skills, approvals | yes |
| `seed/SOUL.md` | Admin persona and standing instructions | yes |
| `seed/profiles/` | Named agent homes created by the config service (`<id>/config.yaml`, `.env`, `SOUL.md`, `profile.yaml`) | yes |
| `seed/skills/` | 62 bundled skills (including `find-skills`) | yes |
| `seed/workspace/AGENTS.md` | The full operating manual the agent reads | yes |
| `plugins/onboarding/` | The first-run popup (backend route + injected UI) | yes |
| `plugins/webscraper/` | Web scraper plugin: 6 tools + `/scrape` (bundled, enabled) | yes |
| `env-sync.py`, `envsync/` | Keeps `./.env` and `/opt/data/.env` identical | yes |
| `watch-env.sh` | Optional: recreates the container when `.env` changes | yes |
| `seed-and-run.sh` | First-boot seeder, run inside the container | yes |
| `update.sh` | One command: Hermes stable + profile update | yes |
| `backups/` | Volume tarballs made by `--backup` / `--force` | no (gitignored) |
| `SETUP.md` | Per-OS install and troubleshooting | yes |

### Inside the container — the `office-agent-data` volume

The volume is mounted at `/opt/data`. Docker prefixes its name with the project
folder, so a clone into `hermesagents/` creates **`hermesagents_office-agent-data`**.

| Path inside the container | What it holds | How it gets there |
|---|---|---|
| `/opt/data/config.yaml` | **Admin live settings**: model, agent, approvals, `mcp_servers`, `skills.enabled`, `dashboard.basic_auth` (username + scrypt hash), `onboarding.seen` | copied from `seed/` once, then edited by you and the popup |
| `/opt/data/.env` | **Shared live keys**, including the model key and dashboard login | kept identical to the host `.env` by `envsync` |
| `/opt/data/SOUL.md` | The Admin persona, as it currently is | copied once from `seed/` |
| `/opt/data/profiles/<id>/` | **Named agent homes**: their own `config.yaml`, `.env` (with that agent's Telegram bot), `SOUL.md`, memory, sessions, skills | copied once from `seed/profiles/`; new profile folders are added on start without overwriting existing ones |
| `/opt/data/workspace/` | Your working files: `inbox/`, `work/`, `output/`, `templates/`, `archive/` | created by the seeder on every boot |
| `/opt/data/workspace/AGENTS.md` | The operating manual (file naming, intake, approvals) | copied once from `seed/` |
| `/opt/data/skills/` | Installed skills, one directory per skill | copied once; extended by `update.sh` |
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
nothing on a machine that is already running.** Use `./update.sh` to add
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
volume, then copies missing skills, new named agent profiles, and workspace
folders into `/opt/data`. It reports the Hermes version before and after, plus
the skill and new-agent counts.

Nothing is reinstalled: `.env`, the dashboard login, sessions, workspace,
SearXNG settings and plugin data stay in the volume.

| Flag | Effect |
|---|---|
| `--backup` | tarball the volume to `backups/` first |
| `--force` | overwrite existing skill files (implies `--backup`) |
| `--no-build` | files only; no rebuild and no restart |
| `--no-backup` | with `--force`, skip the automatic tarball |

Pin a specific release with, for example:

```sh
HERMES_BASE=nousresearch/hermes-agent:v0.24.0 ./update.sh
```

There is no separate Hermes-only or profile-only command; `update.sh` is the
single entry point. `--no-build` is the files-only mode.

If you cloned before `update.sh` existed, or just want the files:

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

**Skills:** all 62 shipped skills are seeded into the volume and enabled by
default — no toggles to flip unless you pick a profile in the config service. On
Linux the list shows 57: the four Apple/macOS skills (`apple-notes`,
`apple-reminders`, `findmy`, `imessage`) are platform-gated, and `sdlc-review`
only appears when the kanban toolset is on. `find-skills` is included in every
config-service profile and can discover/install more skills from the open agent
skills ecosystem (`npx skills find <query>`). Everything loads on demand when a
task matches its description; nothing is pinned into every prompt, so they cost
no tokens until used.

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

Both tiers work out of the box. Rendered fetches reuse the Chromium Hermes
already ships for its browser tool (`/opt/hermes/tools/chromium-*`), so
JavaScript-only pages render without adding a browser to the image. Firefox is
optional and needs `playwright install firefox`; the plugin falls back to
Chromium when it is absent. Plugin data and exports live under
`/opt/data/plugin-data/webscraper`.

To update the bundled copy, replace `plugins/webscraper/` in the repo and run
`./update.sh`.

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
missing file would become an empty directory). Run `./config-service` (it
creates `.env` from `.env.example` on startup) or `cp .env.example .env`.

**Config service port is already in use**
Pick another port: `./config-service --port 9130` (or set
`HERMES_CONFIG_PORT=9130`).

**Applied a profile or created an agent but the running volume looks unchanged**
Admin edits write to `seed/` (`seed/SOUL.md`, `seed/config.yaml`), which is
copied into `/opt/data` only on a fresh volume. Named agents live in
`seed/profiles/<id>/`; new agent folders are copied into `/opt/data/profiles/`
on container start (and by `./update.sh`), but existing agent folders are never
overwritten. Copy changed files into the volume or reset it with
`docker compose down -v`.

**Admin still has a Telegram bot after upgrading**
Admin is the default profile and must have no bot. If root `.env` still has
Telegram credentials, open Profiles and click **Move bot to a new agent** (or
clear `TELEGRAM_BOT_TOKEN` / `TELEGRAM_ALLOWED_USERS` from `.env`). Set each
named agent's bot token and allowed users in its Active agent card.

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
- Scraped pages are treated as untrusted data: the WebScraper plugin fences page
  text, reports instruction-shaped content, and sanitises raw HTML. This is a
  mitigation, not a sandbox — a hostile page can still try to influence the
  model. Prefer `browser_mode: http` and an `allowed_domains` list for sites you
  do not trust.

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
