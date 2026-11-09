# hermesagents

A deployable build of the **office-agent** Hermes profile: an office operator
that reads and produces documents, spreadsheets, decks, diagrams, PDFs and
meeting notes.

This repo builds a Docker image on top of `nousresearch/hermes-agent:stable`
and seeds a sanitized profile into a persistent volume on first boot.

## What is in here

```
Dockerfile          image definition (Dockerfile builder, not Railpack)
seed-and-run.sh     first-boot seeder, then hands off to the image entrypoint
railway.toml        Railway build/deploy settings
seed/               sanitized profile: SOUL, config, 60 skills, workspace
.env.example        every variable the agent understands
```

`seed/` deliberately contains **no** sessions, memories, `state.db`, API keys,
Google tokens, or platform credentials. All of those live in the volume at
runtime and never enter git.

### Plugins

`office-desk` and `pdf-surgeon` are intentionally absent. The published image
ships `python-docx` / `python-pptx` / `openpyxl`, and office-desk's `paper-*`
forks shadow those import names. `pdf-surgeon` needs PyMuPDF, and the runtime
image contains neither `pip` nor `uv` to install it. Core document, spreadsheet
and PDF work uses the bundled libraries and the built-in skills.

## Deploy on Railway

1. Push this repo.
2. Railway → **New Project → Deploy from GitHub repo** → pick it.
   Railway sees the `Dockerfile` and switches off Railpack automatically.
3. **Add a volume** and mount it at `/opt/data`.
   Without this, every redeploy wipes sessions, the workspace, and credentials.
4. Add service variables from `.env.example`:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_ALLOWED_USERS` (comma-separated numeric IDs)
   - `DEEPINFRA_API_KEY`
5. Deploy.

### Model access

The profile runs `deepseek-ai/DeepSeek-V4.1-Flash-1017` through DeepInfra's
OpenAI-compatible endpoint. Set `DEEPINFRA_API_KEY` from
[deepinfra.com/dash/api_keys](https://deepinfra.com/dash/api_keys). The key is
read at startup; changing it requires a redeploy.

The model id is pinned to a dated snapshot so a DeepInfra alias update cannot
silently change behaviour mid-deployment. To move to a newer snapshot, edit
`model.default` in `/opt/data/config.yaml` and restart.

`agent.reasoning_effort: high` is set because DeepSeek V4.x defaults to
reasoning **off** when the request carries no effort. Use `medium` for lower
latency, or `none` for the cheapest responses.

## Web dashboard (optional)

The dashboard is **off by default**. Telegram needs no public port, so leaving it
off also leaves nothing exposed to the internet.

To turn it on, set these Railway variables and point the public domain at
**port 9119** (not 8642 — nothing listens there unless the API server is
enabled):

```
HERMES_DASHBOARD=1
HERMES_DASHBOARD_BASIC_AUTH_USERNAME=admin
HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=<long random password>
HERMES_DASHBOARD_BASIC_AUTH_SECRET=<openssl rand -base64 32>
```

The image already sets `HERMES_DASHBOARD_HOST=0.0.0.0` and
`HERMES_DASHBOARD_PORT=9119`. A non-loopback bind **fails closed** without an
auth provider, so all three auth variables are required.

Basic auth is the zero-setup path. For a long-lived public deployment prefer
OAuth (`HERMES_DASHBOARD_OAUTH_CLIENT_ID`) or set the provider to loopback and
reach it through a tunnel. The dashboard is an admin console for an agent with
shell and file access to the volume — treat its credentials accordingly.

### OpenAI-compatible API (optional)

Only if another application needs to call the agent over HTTP:

```
API_SERVER_ENABLED=true
API_SERVER_KEY=<long random string>
```

Target port **8642**. Root `/` returns 404 by design; use `/health`,
`/v1/models`, `/v1/chat/completions` with `Authorization: Bearer <key>`.
The seeder warns at boot if this is enabled without a key.

## Telegram

Create a bot with [@BotFather](https://t.me/BotFather), put the token in
`TELEGRAM_BOT_TOKEN`, and message the bot. Telegram uses long polling, so no
public domain or exposed port is required.

Get your numeric user ID from [@userinfobot](https://t.me/userinfobot) and put
it in `TELEGRAM_ALLOWED_USERS`, otherwise anyone who finds the bot can use it.

## WhatsApp

Two options:

- **Baileys bridge** (unofficial). Run `hermes whatsapp` in a Railway shell and
  scan the QR. The session lands in `/opt/data` and survives redeploys. Fine for
  personal use; carries a small ban risk.
- **Cloud API** (official, recommended for customers). Requires a Meta Business
  account, a dedicated number, a public HTTPS domain, and the
  `WHATSAPP_CLOUD_*` variables. Replies outside the 24-hour window need
  pre-approved templates.

## Local test

```sh
docker build -t office-agent .
docker run --rm -it -v office-agent-data:/opt/data \
  -e TELEGRAM_BOT_TOKEN=... \
  office-agent chat
```

To inspect the seeded profile without starting the gateway:

```sh
docker run --rm -v office-agent-data:/opt/data office-agent ls /opt/data
```

## Persistence and updates

`/opt/data` is the single source of truth: `config.yaml`, `SOUL.md`, `.env`,
`sessions/`, `memories/`, `workspace/`, `skills/`, `state.db`.

The seeder only writes when `/opt/data/SOUL.md` is absent. To ship a profile
update, either edit the volume directly or wipe the volume and redeploy (which
loses history).

## Security notes

- The repo is private. Do not make it public with the old `office-agent.tar.gz`
  still in history — it contains session history and memories.
- `TELEGRAM_ALLOWED_USERS` is what stops strangers from driving the bot. Without
  it the gateway logs `No env user allowlists configured` and denies senders.
- Rotate `TELEGRAM_BOT_TOKEN` and any model key that has been committed or
  shared.
- A public Railway domain is scanned within hours. Keep it off unless you need
  the dashboard or API, and never expose either without auth.
- The agent's workspace is the only place it writes by default. Approvals are
  `smart`: edits, deletions and outbound actions require confirmation.
