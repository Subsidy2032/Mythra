# Mythra

Mythra makes short films and commercials from a premise: a script, reference images, voices, music, sound effects and video clips made by AI models, put together scene by scene. A person can review and edit each step.

## Layout

- `server/`: Python. Includes the HTTP API (`api/`, FastAPI), the production pipeline (`production/`: steps, jobs, the worker, the editor's timing), one client per model provider (`clients/`), the database (`db/`, SQLAlchemy and Alembic), costs (`costs/`), and what a deployment sets for itself (`deployment/`: providers' keys, its prices and limits on the settings page, and a public demo's guests).
- `client/`: the web client, Next.js and React. It talks to the API from server actions (`src/lib/api.ts`). The editor's rules live in `src/lib/timeline.ts`.
- `docs/`: how it works. `api.md` (the API, jobs, errors), `client.md`, `editor.md`, `workflows.md`, `model-catalog.md`, `local-models.md`, `demo.md` (a public demo on the mock models), `releases.md` (the ready-made images, and making a release), and `backlog.md` for what's deliberately left for later.
- `compose.yaml`, `compose.dev.yaml`, `compose.gpu.yaml`, `compose.demo.yaml` (a public demo), `compose.release.yaml` (a release's ready-made images; it stands alone, so it repeats what it needs of `compose.yaml`): everything runs in Docker.
- `scripts/`: helper scripts, such as `server-tests.sh`.

## Running it

```sh
docker compose up -d --build
```

with `COMPOSE_FILE` in `.env` saying which compose files to use (`compose.yaml:compose.dev.yaml`, plus `compose.gpu.yaml` for local models; see `.env.example`). Don't pass `-f` to commands that build: `.env`'s `COMPOSE_FILE` is then ignored. The image's extras come from `MYTHRA_SERVER_EXTRAS` in `.env` whatever the files, so a build still keeps the GPU models' libraries, but the services lose whatever the left-out files add.

In development the client hot-reloads, but **the server doesn't**. After changing server code, run `docker compose restart api worker`, or the running app keeps the old code. A field that the API doesn't know yet is refused with a 422. Migrations and dependency changes are covered at the top of `compose.dev.yaml`.

## Tests

- **Server:** in Docker, never in the host's `.venv`. Run `scripts/server-tests.sh` (see the `server-tests` skill). The full run takes some minutes (it's split over the machine's cores), so run it in the background and keep working. Tests make a scene through `produce()` in `server/tests/conftest.py`, never by calling `run_all` for it, so a new rule about what the user does between runs goes there, in one place.
- **Client:** on the host, from `client/`: `npm test` (Vitest), `npm run lint`, `npm run typecheck`, and `npx playwright test` for the end-to-end tests against a fake API (`e2e/fake-api.mts`).

GitHub Actions runs both on every pull request and push to `main` (`.github/workflows/checks.yml`), on an image without the GPU extras; a new check goes there too. `release.yml` runs them again before publishing a version's images.

Tests are deterministic. Never assert on random output: replace the randomness (seeds, references) and assert on what it was given.

## Conventions

- **Keep the docs up to date with the code.** A change to behaviour updates the doc that describes it. Work deliberately left out goes in `docs/backlog.md`.
- **Comments and docs are plain prose** that say what something is and why, in the domain's words (shot, take, line, scene). Match the style of the file you're in.
- **No code formatter.** The client has no Prettier setup, and its lines run up to about 120 characters: don't run `prettier` (its defaults rewrap whole files), and format new code like the code around it. The server uses Ruff's lint only (`line-length = 120`), not `ruff format`.
- **The client gets server values from the API**, not from generated TypeScript or copied constants. Limits and rules come with the API's answers.
- **Tunable values live in one tracked file per set**, not in per-model code fields. The file holds the defaults a new deployment starts with; a deployment's own values are set on the settings page and stored in the database over it (`server/deployment/settings.py`), not in an environment override. Examples: `server/model_prices.toml`, `server/model_limits.toml`.
- **`server/paths.py` is only for paths the code reads from disk.**
- **Edits belong to a shot's video take.** "A shot's take" means its video take. What the editor changes follows the picture on screen.
- **Failures:** providers' errors are sorted by kind in `server/clients/errors.py`. What the person is told and what goes to the log is decided in `server/production/failures.py` (see Errors in `docs/api.md`). Don't show a provider's raw error text to the user.
- **Point out refactoring opportunities** you notice, rather than leaving them unmentioned.
- **Commit only when asked.**
