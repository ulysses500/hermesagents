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

## 3. Configure

```sh
cd hermesagents
$EDITOR .env
```

`.env` ships with the repo, so there is nothing to copy. Fill in:

| Variable | Where it comes from |
|---|---|
| `DEEPINFRA_API_KEY` | <https://deepinfra.com/dash/api_keys> |
| `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `TELEGRAM_ALLOWED_USERS` | your numeric ID, from [@userinfobot](https://t.me/userinfobot) |

Leave anything empty and the matching feature stays off, with a warning in the
log. The dashboard does **not** use `.env` — see step 5.

## 4. Build and start

```sh
docker compose up -d --build
docker compose logs -f
```

Look for these lines in the log:

```
[seed] first boot: installing office-agent profile into /opt/data
[seed] creating /opt/data/searxng/settings.yml
[seed] dashboard login: admin/admin (change it with: docker exec ...)
s6-rc: info: service searxng successfully started
HERMES_DASHBOARD_READY port=9119
```

Then open <http://localhost:9119>. The port is published on `127.0.0.1`, so it
is reachable from this machine only — use `ssh -L 9119:127.0.0.1:9119` from
another host, or change the `ports:` line for LAN access.

The container restarts on crash and on reboot (`restart: unless-stopped`). A
plain `docker compose up -d` on later boots reuses the cached image; only
`--build` rebuilds it.

## 5. Dashboard login

First boot creates `admin` / `admin` in the volume's `config.yaml`. Change it
immediately:

```sh
docker exec -it office-agent set-dashboard-password
```

That hashes the new password with scrypt, stores only the hash, rotates the
session-signing key (so old browser sessions are logged out), and restarts just
the dashboard. The gateway keeps running.

Hermes has no in-browser password change, and the credentials are deliberately
not in `.env` — an env value would silently override the stored hash and make
your change appear to do nothing.

## 6. Verify

```sh
# search works inside the container
docker exec office-agent curl -s \
  'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200

# first-boot state landed on the volume
docker exec office-agent ls /opt/data/searxng/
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
| Dashboard password | — | per volume; set it on each machine |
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

```sh
git pull
docker compose up -d --build
```

The seeder only writes to `/opt/data` when `SOUL.md` is absent, so an upgrade
keeps your sessions, files and `settings.yml`.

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
configured` means `.env` is not being read; `No env user allowlists
configured` means `TELEGRAM_ALLOWED_USERS` is empty — the gateway denies every
sender by default.
