# Setting up a new machine

Every machine builds its own image from this repo. Nothing is pulled from a
registry, so there is no cross-compilation and no multi-arch manifest to get
wrong: an Ubuntu amd64 box builds amd64, an Apple Silicon Mac builds arm64.

Budget roughly 3.5 GB of disk and 2 GB of free RAM per machine, and a few
minutes for the first build.

## 1. Install Docker

- **Windows** — Docker Desktop with the WSL2 backend. Without WSL2 the Linux
  container will not start.
- **macOS** — Docker Desktop (Apple Silicon or Intel).
- **Ubuntu** —

  ```sh
  curl -fsSL https://get.docker.com | sh
  sudo usermod -aG docker "$USER"
  ```

  Log out and back in so the group change applies, then check with
  `docker run --rm hello-world`.

## 2. Clone the repository

The repository is private, so the clone needs credentials. A GitHub password
will not work — use a personal access token with **`repo`** scope as the
password, or authenticate `gh` first.

```sh
# option A: token
git clone https://github.com/ulysses500/hermesagents.git
#   Username: <your-github-username>
#   Password: <personal access token>

# option B: gh cli
gh auth login
gh repo clone ulysses500/hermesagents
```

## 3. Fill in `.env`, then build and start

```sh
cd hermesagents
./config-service            # optional web UI: creates .env from .env.example
# or, manually:
cp .env.example .env        # required: .env is a bind mount, not tracked
nano .env                   # model key, dashboard login, optional Telegram
docker compose up -d --build
docker compose logs -f
```

The config service opens <http://127.0.0.1:9120> with a responsive UI for
editing the shared `.env`, creating multiple named agents from profile
templates (Assistant, Finance, Lawyer, Marketing, Developer, Industry,
Research, Creative) with their own skills and Telegram bots, and adjusting each
agent's `config.yaml`. The built-in Admin profile always exists and has no
Telegram bot account. It creates `.env` from `.env.example` on startup when
missing. Stop it with `Ctrl-C` once you have saved your values, then run the
compose commands above. See [README.md](README.md#config-service) for details
and the HTTP API.

`.env` is local to this machine and gitignored. On every start the container
merges its values into `/opt/data/.env`, so what you write here wins. A file
that is missing entirely stops compose with an error instead of silently
starting without it (the config service creates it automatically).

Look for these lines:

```
[seed] first boot: installing office-agent profile into /opt/data
[seed] creating /opt/data/searxng/settings.yml
[seed] dashboard login created: admin/admin
[envsync] watching /opt/host.env <-> /opt/data/.env every 2s
s6-rc: info: service searxng successfully started
```

`[seed] dashboard login created` only appears when `HERMES_DASHBOARD_BASIC_AUTH_*`
is empty in `.env`; otherwise the seeded value is reported as a fallback.
Warnings about `TELEGRAM_BOT_TOKEN` / `DEEPINFRA_API_KEY` mean those keys are
still empty — fill them and restart. SearXNG works either way.

Then open <http://localhost:9119>. The port is published on `127.0.0.1`, so it
is reachable from this machine only — use `ssh -L 9119:127.0.0.1:9119` from
another host, or change the `ports:` line for LAN access.

Give the dashboard **about a minute** on first start. It answers nothing until
its process finishes coming up, which is normal, not a failure.

The container restarts on crash and on reboot (`restart: unless-stopped`). A
plain `docker compose up -d` on later boots reuses the cached image; only
`--build` rebuilds it.

## 4. Log in and finish setup

If `.env` sets `HERMES_DASHBOARD_BASIC_AUTH_USERNAME` / `_PASSWORD`, log in with
those. Otherwise first boot created `admin` / `admin` in the volume's
`config.yaml`. A **Finish setting up** popup then asks only for what is missing:

| Already configured | Popup asks for |
|---|---|
| nothing | model key + username/password |
| model key | username/password only |
| login (changed, or pinned in `.env`) | model key only |
| both | nothing |

| Field | Saved to |
|---|---|
| Model API key | `/opt/data/.env`, then synced to `./.env` |
| Username + password | `config.yaml` → `dashboard.basic_auth`, unless `.env` pins it |

The password is hashed with scrypt before it is written, the session-signing
key is rotated (so other browser sessions are logged out), and the dashboard
restarts once — about a minute — to apply it. The login section is not shown
when `.env` pins it, so edit `.env` in that case.

**Later** dismisses it for the current browser session only; it reappears next
time until the missing values are set. For a `config.yaml` login you can also
change the password from a shell:

```sh
docker exec -it office-agent set-dashboard-password
```

For a `config.yaml` login, that command works. When `.env` pins the login it
refuses and tells you to edit `.env` instead, because env values beat the stored
hash at runtime.

## 5. Configure the agent

`./.env` is the source of truth; the dashboard is the convenient editor. Both
write the same values, because the `envsync` service keeps `./.env` and
`/opt/data/.env` identical in both directions.

### Option A — in `.env` on the host

```sh
nano .env
docker compose restart office-agent        # changed / added values
docker compose up -d --force-recreate      # only for a brand-new key
```

Or leave `./watch-env.sh` running and it re-creates the container within a few
seconds of every save (see README, "Making changes apply automatically").

| Variable | Where it comes from |
|---|---|
| `DEEPINFRA_API_KEY` | <https://deepinfra.com/dash/api_keys> |
| `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `TELEGRAM_ALLOWED_USERS` | your numeric ID, from [@userinfobot](https://t.me/userinfobot) |
| `HERMES_DASHBOARD_BASIC_AUTH_USERNAME` / `_PASSWORD` | your choice |

### Option B — in the dashboard (no file editing)

| Page | What to set |
|---|---|
| **Env** | `DEEPINFRA_API_KEY` |
| **Channels → Telegram** | the bot token, and who may use it |

Both write into the data volume, and `envsync` copies the change back into
`./.env` within a couple of seconds. The gateway still reads its environment at
start, so restart it after a change: `docker compose restart office-agent`.
The Channels page has a **Test** button that validates the token first.

Skills and eight free MCP servers (docs lookup, Wolfram, travel search) are
already enabled — see [README.md](README.md#skills-and-mcp-servers). Add more
with `docker exec -it office-agent hermes mcp add <name>`.

## 6. Verify

```sh
# search works inside the container
docker exec office-agent curl -s \
  'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200

# first-boot state landed on the volume
docker exec office-agent ls /opt/data/searxng/

# office toolchain present
docker exec office-agent sh -c 'soffice --version; pdftoppm -v 2>&1 | head -1;
  himalaya --version; python3 -c "import pandas, matplotlib"'
```

Then message the bot on Telegram — it should reply with search-backed answers.

Some engines will report `unresponsive` in the JSON (`duckduckgo: CAPTCHA`,
`brave: too many requests`). That is normal from a local or datacenter IP;
results still come back from the remaining engines.

## What is per machine

| | Shared | Per machine |
|---|---|---|
| Image | same Dockerfile | built locally for its own architecture |
| `.env` | DeepInfra key | its own local file (**bot token**, dashboard login) |
| Dashboard-configured values | — | stored in that machine's volume, mirrored into its `.env` |
| Storage | — | its own `office-agent-data` volume |
| Data | — | sessions, files and memories do not sync |

The volume backup commands below use `-v office-agent-data`, which is only the
volume name when the clone directory is `office-agent`. With `hermesagents/` it
is `hermesagents_office-agent-data`; `docker compose run` resolves it for you
(see the README).

### Telegram is single-poller

A bot token can only be polled by one process at a time. Two machines running
with the same `TELEGRAM_BOT_TOKEN` race for each update, and the symptom looks
like the bot going randomly silent. Either run one machine at a time, or create
a separate bot per machine.

### Moving data between machines

The volume is portable. Export on the source machine:

```sh
docker run --rm -v office-agent-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/office-agent.tar.gz -C /data .
```

Copy `office-agent.tar.gz` over, then import on the target **before** first
start (or stop the container first):

```sh
docker run --rm -v office-agent-data:/data -v "$PWD":/backup alpine \
  tar xzf /backup/office-agent.tar.gz -C /data
```

## Updating a machine

One command updates both Hermes and the profile:

```sh
cd hermesagents && ./update.sh
```

Pulls the repo, rebuilds with a fresh **stable** base (`build --pull`), recreates
the container around the same volume, and adds missing skills and
`workspace/{inbox,work,output,archive}`. `/opt/data`, `.env`, the dashboard
login, sessions and workspace files are not replaced.

Add `--backup` for a volume tarball, `--force` to overwrite skill files (implies
a backup), or `--no-build` for files only.

Pin a release with:

```sh
HERMES_BASE=nousresearch/hermes-agent:v0.24.0 ./update.sh
```

There is no separate Hermes-only or profile-only command; `update.sh` is the
single entry point. `--no-build` copies missing files without rebuilding.

`hermes update` inside the container is refused by design ("NOT updatable in
place") — the host is the only place an image can be rebuilt.

The seeder only writes to `/opt/data` when `SOUL.md` is absent, so the update
keeps your sessions, files, dashboard login, and `searxng/settings.yml`.

## Troubleshooting

**`docker compose up` tries to build and fails on a missing path**
The compose file has a `build:` section. From the repo root this is fine; if
you copied only some files, use the image tag instead.

**Dashboard will not start**
It binds `0.0.0.0` and fails closed without an auth provider. Check
`docker logs office-agent | grep -i dashboard` — the seeder should have created
`dashboard.basic_auth` in `/opt/data/config.yaml`.

**Changed the password but `admin`/`admin` still works**
The login is pinned in `.env`. Hermes resolves
`HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` (and `_PASSWORD_HASH`, `_USERNAME`)
*before* `config.yaml`, so those lines win. Edit or remove them, then
`docker compose up -d --force-recreate`.

**Edited `.env` and nothing happened**
Files sync within ~2s (`docker compose logs office-agent | grep envsync`), but a
process's environment is fixed at start: `docker compose restart office-agent`.
Use `--force-recreate` for a key that did not exist before.

**Set a value in the dashboard but it is not in my `.env`**
It lives in `/opt/data/.env`. The sync backfills keys declared in
`.env.example` on its next tick (`volume -> host (backfill)` in
`docker compose logs office-agent`). Custom keys are not copied automatically —
add the line to `.env` yourself.

**Compose error: bind source path does not exist**
`.env` is bind-mounted and compose will not create it. Run `./config-service`
(it creates `.env` from `.env.example` on startup) or `cp .env.example .env`.

**`./run: bad interpreter` or CRLF errors**
The checkout got Windows line endings. `.gitattributes` forces LF; re-clone
rather than converting in place, or run
`git rm --cached -r . && git reset --hard`.

**Bot answers nothing**
Check `docker logs office-agent 2>&1 | grep -i telegram`. `No bot token
configured` means the token reached neither `.env` nor the dashboard's Channels
page; `No env user allowlists configured` means the allowed-user list is empty
— the gateway denies every sender by default. After saving a token in the
dashboard, `docker compose restart` so the gateway picks it up.
