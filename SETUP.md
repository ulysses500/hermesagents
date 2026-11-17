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

## 3. Build and start

```sh
cd hermesagents
docker compose up -d --build
docker compose logs -f
```

Nothing needs configuring first: `.env` ships with the repo (values empty), and
the container boots without it being filled in. Look for these lines:

```
[seed] first boot: installing office-agent profile into /opt/data
[seed] creating /opt/data/searxng/settings.yml
[seed] dashboard login created: admin/admin
[seed] WARNING: TELEGRAM_BOT_TOKEN is empty — the Telegram bot will not start.
[seed] WARNING: DEEPINFRA_API_KEY is empty — the agent has no model access.
s6-rc: info: service searxng successfully started
```

Those two warnings are expected on a fresh install — you supply the values in
step 5. SearXNG is already working at this point.

Then open <http://localhost:9119>. The port is published on `127.0.0.1`, so it
is reachable from this machine only — use `ssh -L 9119:127.0.0.1:9119` from
another host, or change the `ports:` line for LAN access.

Give the dashboard **about a minute** on first start. It answers nothing until
its process finishes coming up, which is normal, not a failure.

The container restarts on crash and on reboot (`restart: unless-stopped`). A
plain `docker compose up -d` on later boots reuses the cached image; only
`--build` rebuilds it.

## 4. Log in and finish setup

First boot creates `admin` / `admin` in the volume's `config.yaml`. Log in at
<http://localhost:9119> and a **Finish setting up** popup asks for:

| Field | Saved to |
|---|---|
| Model API key | `/opt/data/.env` as `DEEPINFRA_API_KEY` |
| Username + password | `/opt/data/config.yaml` → `dashboard.basic_auth` |

The password is hashed with scrypt before it is written, the session-signing
key is rotated (so other browser sessions are logged out), and the dashboard
restarts once — about a minute — to apply it. The popup does not come back.

**Later** dismisses it for the current browser session only; it reappears next
time until both values are set. You can also change the password from a shell:

```sh
docker exec -it office-agent set-dashboard-password
```

The credentials are deliberately not in `.env` — an env value would silently
override the stored hash and make your change appear to do nothing.

## 5. Configure the agent

Two ways. The dashboard needs nothing but a browser.

### Option A — in the dashboard (no file editing)

| Page | What to set |
|---|---|
| **Env** | `DEEPINFRA_API_KEY` — get one at <https://deepinfra.com/dash/api_keys> |
| **Channels → Telegram** | the bot token from [@BotFather](https://t.me/BotFather), and who may use it |

Both write into the data volume (`/opt/data/.env` and the profile config), so
they survive restarts and redeploys. The Channels page has a **Test** button
that validates the token before you rely on it.

Skills and eight free MCP servers (docs lookup, Wolfram, travel search) are
already enabled — see [README.md](README.md#skills-and-mcp-servers). Add more
with `docker exec -it office-agent hermes mcp add <name>`.

If the Test button passes but the bot stays silent, restart the gateway so it
picks up the token: `docker compose restart`.

### Option B — in `.env`, before starting

```sh
$EDITOR .env
docker compose up -d --force-recreate
```

| Variable | Where it comes from |
|---|---|
| `DEEPINFRA_API_KEY` | <https://deepinfra.com/dash/api_keys> |
| `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `TELEGRAM_ALLOWED_USERS` | your numeric ID, from [@userinfobot](https://t.me/userinfobot) |

`.env` values are injected as container environment variables. Hermes reads its
own `/opt/data/.env` with `override=True`, so once you configure through the
dashboard, that volume copy wins over anything left in `.env`.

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
| `.env` | DeepInfra key | **bot token**, unless only one machine runs at a time |
| Dashboard-configured values | — | stored in that machine's volume, so each machine is set up separately |
| Storage | — | its own `office-agent-data` volume |
| Data | — | sessions, files and memories do not sync |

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

Two separate updates, because Hermes is in the image and your profile is in the
volume.

```sh
./update-hermes.sh              # Hermes itself, from Docker Hub (stable)
./update-hermes.sh v0.24.0      # or pin a release
```

Pulls a fresh base (`build --pull`), recreates the container, prints the old and
new version. Does not touch `/opt/data`.

```sh
./update-profile.sh             # new skills, workspace folders, config diffs
./update-profile.sh --force     # also overwrite existing skill files
./update-profile.sh --no-build  # fast: copy skills without rebuilding
```

Backs up the volume to `backups/` first, pulls the repo, rebuilds without
pulling a new Hermes base, adds missing skills and `workspace/{inbox,work,output,archive}`,
then prints diffs for `config.yaml`, `SOUL.md`, and `workspace/AGENTS.md`
without applying them.

`hermes update` inside the container is refused by design ("NOT updatable in
place") — the host is the only place an image can be rebuilt.

The seeder only writes to `/opt/data` when `SOUL.md` is absent, so both update
paths keep your sessions, files, dashboard login, and `searxng/settings.yml`.

## Troubleshooting

**`docker compose up` tries to build and fails on a missing path**
The compose file has a `build:` section. From the repo root this is fine; if
you copied only some files, use the image tag instead.

**Dashboard will not start**
It binds `0.0.0.0` and fails closed without an auth provider. Check
`docker logs office-agent | grep -i dashboard` — the seeder should have created
`dashboard.basic_auth` in `/opt/data/config.yaml`.

**Changed the password but `admin`/`admin` still works**
Something in the environment is overriding the stored hash. Hermes resolves
`HERMES_DASHBOARD_BASIC_AUTH_PASSWORD` (and `_PASSWORD_HASH`, `_USERNAME`)
*before* `config.yaml`, so a value in `.env` wins. Remove those keys from
`.env` and recreate the container.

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
