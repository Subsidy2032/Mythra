# Public demo

A deployment can be a public demo: a website where anyone can try Mythra without an account or API keys. Visitors start as guests and make projects as anyone would, from the premise to the finished scene and the editor, but only the mock models run, which make placeholders (plain colours, silence, a moving square, one of three canned scripts, narrated with no dialogue, since there's no face in a mock picture to lip sync, and for a suggestion one of a few canned values for its field). There's no settings page, and what each guest makes is theirs alone and deleted after a while.

`MYTHRA_DEMO=true` turns it on, for the API and the workers (`server/config.py`); `compose.demo.yaml` sets it, along with serving the client publicly. The code is in `server/deployment/demo.py`.

## What a guest can do

- **Start.** The login page says what the demo is, links to where to get Mythra to run it with real providers (`source_url`), and offers "Try the demo", which makes a guest (`POST /auth/guest`, see `docs/api.md`) and logs them in until they expire. The usual login form is folded under "Log in with an account", for whoever runs the demo.
- **Make projects.** Everything the app does, on the mock models: the project form with its suggestions and uploads, scenes, takes, changes, the editor and the whole film. The real models are listed in the model selects, disabled, saying they're not in the demo, so visitors see what Mythra works with (a project made before the deployment was a demo keeps its own as an option in its edit form, saying the same). Local models count as real ones here.
- **Only their own.** A guest sees only the projects they created: anyone else's is 404, as if it weren't there, whether it's asked for by its page, its files, its jobs or a suggestion. A job of anyone else's project is answered as a job that isn't there, so the answer doesn't name the project. A guest's project ID ends with a random suffix (`my-film-3f9a1c`), so two guests' titles never clash, and a guest can't choose it (the API refuses any ID they send, taken or not), so no answer says that one is taken. Whoever logs in with an account sees every project, to look at what guests make.
- **No trash for their projects.** A project a guest made is deleted for good at once, by them or by an account, with its files, so it takes none of the demo's room (a scene of one goes to the project's trash, as anyone's). An account's own goes to the trash (see Trash under Projects in `docs/api.md`).
- **Not the settings.** The settings page and its routes, and the orphaned media routes (which name every project's files), aren't there (404). The app bar shows a "Demo" mark instead of the gear, whose title says when the guest's projects go, and beside it "Run it yourself", the same link as the login page's.

## What a guest may use

`server/demo.toml` holds the demo's values. A demo has no settings page, so they're used as the file gives them: change them there and restart the API and the workers.

| Value | Default | What it limits |
|---|---|---|
| `source_url` | Mythra's GitHub page | Not a limit: where the login page and the app bar send visitors who want to run Mythra with real providers |
| `guest_hours` | 24 | How long a guest, and everything they made, lasts from when they start; 8760 (a year) at most |
| `max_guests` | 300 | Guests at once; past it, "Try the demo" says the demo is full (503) |
| `guests_per_address_per_hour` | 5 | Guests one visitor's address can start in an hour (429 past it) |
| `max_projects` | 3 | Projects a guest keeps at once |
| `max_scenes` | 5 | Scenes in one of their projects |
| `max_project_mb` | 200 | One project's media files, uploaded and generated; uploads past it are refused |

Uploads keep their usual limits too (a graphic up to 10 MB, a track up to 30 MB, a take up to 150 MB), so a project goes past `max_project_mb` by one file at most. The limits apply to guests only.

Each number is a whole number from 1. `guest_hours` also has a most, since a guest is a visitor: what should be kept is made with an account, whose projects no sweep deletes. A file with a value it can't take stops the API from starting, naming the file and the value (`demo.toml: guest_hours: ...`); so does one that can't be read as TOML, naming the file and where the reading stopped (`demo.toml: Expected newline or end of document after a statement (at line 2, column 18)`).

**The address.** Caddy sets `X-Forwarded-For` to the visitor's address itself, ignoring one the visitor sends. The client's "Try the demo" action gives its first entry to the API, which counts it in the API process's memory (`GuestThrottle`) and never stores it. Behind a CDN or another proxy, list the proxy's addresses in `trusted_proxies` in `caddy/Caddyfile.demo`, or every visitor counts as the proxy.

## Expired guests

Each worker deletes expired guests every 10 minutes, and when it starts, as any deployment's worker does with the projects and scenes whose time in the trash is up (`Worker.sweep`; see Trash in `docs/api.md`). It deletes the guests (`sweep_guests`) holding a Postgres advisory lock so two workers don't sweep at once. For each guest whose time is up, it cancels their unfinished jobs. A guest with a job still running is left for the next sweep, since a model call can't be stopped. Then it deletes their projects for good (rows and media files, the scenes in their trash too), the record of their model calls, and the guest with their sessions. It also deletes orphaned media files, since the demo has no route for them. A guest's session ends when they expire, before the sweep, and their cookie with it, so they're sent back to the login page (a page that's following jobs says first that the session has ended, see Jobs in `docs/client.md`).

## Running it publicly

On a machine with Docker Compose, a domain whose DNS points at it, and ports 80 and 443 open:

```sh
cp .env.example .env    # change the database password
# in .env:
#   COMPOSE_FILE=compose.yaml:compose.demo.yaml
#   MYTHRA_CLIENT_HOSTNAME=demo.example.com
docker compose up -d --build
```

Caddy (`caddy/Caddyfile.demo`) gets the certificate from Let's Encrypt and serves the client on the domain; the API and the database stay on localhost. Start a demo on a database of its own: a new one's default models are the mock ones, which the demo has no page to change. The `mythra` user is still made on the first start (`docker compose logs api | grep "first user"`), to log in with an account.

## Trying it locally

Add `MYTHRA_DEMO=true` to `.env` with the usual compose files, and recreate the API and the worker (`docker compose up -d`, after `docker compose run --rm migrate` when the schema changed). https://localhost:9743 then shows the demo's login page. To see a sweep, expire a guest by hand and restart the worker, which sweeps when it starts:

```sh
docker compose exec postgres psql -U mythra -c "UPDATE users SET expires_at = now() WHERE username LIKE 'guest-%'"
docker compose restart worker
```
