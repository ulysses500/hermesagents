# hermesagents

**Hermes office-agent + SearXNG in a single Docker image.** One container, three
supervised processes: the agent gateway, the web dashboard, and a private
metasearch instance. Works on macOS (arm64), Windows and Ubuntu (amd64).

```
container
├── hermes gateway      Telegram / WhatsApp
├── dashboard           :9119, basic auth
└── searxng (granian)   127.0.0.1:8888, loopback only
```

## Quick start

```sh
git clone https://github.com/ulysses500/hermesagents.git
cd hermesagents
docker compose up -d --build
docker compose logs -f
```

Dashboard: <http://localhost:9119> — login `admin` / `admin` on first boot.
A **Finish setting up** popup then asks for the model key and a new dashboard
username/password, and says where each one is stored:

| Field | Saved to |
|---|---|
| Model API key | `/opt/data/.env` as `DEEPINFRA_API_KEY` |
| Username + password | `/opt/data/config.yaml` → `dashboard.basic_auth` (scrypt hash) |

Both live in the data volume and survive restarts. The popup stops appearing
once both are set. **Later** dismisses it for the current browser session.
Telegram (or anything else) is configured afterwards on the dashboard's
**Channels** and **Env** pages.

Change the password later without the popup:

```sh
docker exec -it office-agent set-dashboard-password
```

`.env` is committed with empty values, so it is there if you prefer to set the
keys before starting (`$EDITOR .env`, then `docker compose up -d --force-recreate`).

**Setting up another machine?** See [SETUP.md](SETUP.md) for the per-OS steps,
the private-clone credentials, verification commands, and moving data between
hosts.

## Contents

```
SETUP.md                per-machine install guide (macOS, Windows, Ubuntu)
Dockerfile              Hermes base + SearXNG builder stage + s6 wiring
docker-compose.yml      one service, named volume, dashboard port
seed/                   sanitized profile: SOUL, config, skills, workspace
seed-and-run.sh         seeds /opt/data on first boot, then execs the image
dashboard-auth.py       edits dashboard.basic_auth in config.yaml (no PyYAML)
plugins/onboarding/     first-run popup's backend route + injected UI assets
update-hermes.sh        update Hermes from the published image, data untouched
update-profile.sh       add new skills, back up the volume, report config diffs
set-dashboard-password  docker exec helper to rotate the dashboard password
searxng/                s6 service (run, finish, type, deps) + settings template
.gitattributes          LF for shell scripts (Windows checkouts)
.env                    tracked, all values empty: fill in before starting
railway.toml            legacy: still valid if deployed to Railway
```

`seed/` contains no sessions, memories, `state.db`, API keys, or platform
credentials. Those live in the volume at runtime.

## What runs where

| Process | Listens | Reachable from |
|---|---|---|
| gateway | — (outbound long polling) | nowhere |
| dashboard | `0.0.0.0:9119` | this machine only (`127.0.0.1:9119`) |
| SearXNG | `127.0.0.1:8888` | the gateway only |

SearXNG is intentionally not exposed. Publishing `8888` would hand the internet
an open metasearch proxy.

## Telegram

Create a **dedicated** bot with [@BotFather](https://t.me/BotFather) (`/newbot`)
and enter the token on the dashboard's **Channels → Telegram** page (which has
a Test button), or put it in `TELEGRAM_BOT_TOKEN` before starting.

A bot can only be polled by one process at a time. If your host already runs a
Hermes gateway with the same token, messages will land on whichever process wins
the race — the classic "it answered twice, then went silent". Use a second bot,
or stop the other gateway.

Get your numeric ID from [@userinfobot](https://t.me/userinfobot) and set it as
the allowed user (`TELEGRAM_ALLOWED_USERS`, comma-separated for several
people). Without it the bot denies every sender and logs `No env user
allowlists configured`.

## Model access

`deepseek-ai/DeepSeek-V4.1-Flash-1017` via DeepInfra's OpenAI-compatible
endpoint. Set `DEEPINFRA_API_KEY` on the dashboard's **Env** page, or in `.env`
before starting.

The model id is pinned to a dated snapshot so an alias update cannot silently
change behaviour. `agent.reasoning_effort: high` is set because DeepSeek V4.x
defaults to reasoning off; use `medium` for lower latency or `none` for the
cheapest responses.

## Search

SearXNG runs from a pinned upstream commit (the `SEARXNG_REF` build arg) and is
wired in through `SEARXNG_URL=http://127.0.0.1:8888`. The profile sets
`web.search_backend: searxng`, so search does not fall through to third-party
keyless tiers.

Settings live on the volume at `/opt/data/searxng/settings.yml`, created on
first boot with a random `secret_key`. Edit it to disable engines that block
datacenter IPs — Google and Startpage frequently do; Bing, DuckDuckGo and
Wikipedia are more reliable.

Verify from inside the container:

```sh
docker exec office-agent curl -s \
  'http://127.0.0.1:8888/search?q=test&format=json' | head -c 400
```

To upgrade SearXNG, change `SEARXNG_REF` to a newer commit and rebuild.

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

## Updating

There are two independent updates, because Hermes lives in the image while your
profile lives in the volume.

```sh
./update-hermes.sh              # Hermes itself, from Docker Hub (stable)
./update-hermes.sh v0.24.0      # or a specific release
```

Builds with `--pull` (the only flag that moves the base image) and recreates the
container. Your config, skills, workspace, and sessions are untouched.

```sh
./update-profile.sh             # new skills + workspace folders + config diffs
./update-profile.sh --force     # also overwrite existing skill files
./update-profile.sh --no-build  # skip the rebuild (fast)
```

Backs the volume up to `backups/`, pulls the repo, rebuilds **without** `--pull`
(Hermes version unchanged), adds missing skills and workspace folders, then
prints a diff for `config.yaml`, `SOUL.md`, and `AGENTS.md`. It never overwrites
those three, your dashboard login, `.env`, or anything in the workspace — a
profile update cannot wipe your setup.

Hermes' own `hermes update` refuses inside a container by design; the host is
the only place that can update the image.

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

## Data and persistence

Everything lives in the `office-agent-data` volume, mounted at `/opt/data`:
config, `SOUL.md`, `.env`, sessions, memories, workspace, skills, `state.db`,
and SearXNG settings.

```sh
# backup
docker run --rm -v office-agent-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/office-agent-$(date +%F).tar.gz -C /data .

# restore
docker run --rm -v office-agent-data:/data -v "$PWD":/backup alpine \
  sh -c 'tar xzf /backup/office-agent-YYYY-MM-DD.tar.gz -C /data'

# reset (destroys sessions, files, credentials)
docker compose down -v
```

The seeder only writes when `/opt/data/SOUL.md` is absent, so redeploys and
image upgrades keep your data.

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
booted is the one you cannot vouch for. `--no-build` matters: the compose file
carries a `build:` section, and `up -d` alone may try to build instead of pull.

## Platform notes

- **macOS / Windows:** use Docker Desktop. The compose file uses a *named
  volume* rather than a bind mount, which avoids Windows path and permission
  problems and keeps `/opt/data` owned correctly.
- **Ubuntu:** Docker Engine plus the compose plugin. The host needs roughly
  **2 GB RAM** free; SearXNG adds 150–250 MB on top of the agent.
- **Line endings:** `.gitattributes` forces LF for shell scripts, and the
  Dockerfile strips CR as a second line of defence. Without this, a Windows
  checkout breaks the s6 scripts.

## Security

- The dashboard is published on `127.0.0.1:9119` only, and its first-boot
  login is `admin`/`admin` — defensible precisely because nothing off-machine
  can reach it. The first-run popup asks for a new password; if you skip it
  with **Later**, rotate it with `docker exec -it office-agent
  set-dashboard-password` before switching the port to `9119:9119` for LAN
  access, and never expose it to the internet without TLS.
- Keep `TELEGRAM_ALLOWED_USERS` set. The agent has shell and file access to the
  volume; anyone who can message it can use those tools within the approval
  policy.
- Approvals are `smart`: edits, deletions, sends, and calendar changes require
  confirmation in the conversation.

## Deploying to Railway (legacy)

The Dockerfile still works there: mount a volume at `/opt/data`, set the same
variables, and point the service at port `9119` only if you want the dashboard.
Telegram needs no public networking.
