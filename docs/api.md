# HTTP API

The API (`server/api/`) is a thin layer over `Pipeline` (`server/production/pipeline.py`). Anything that calls a model runs as a **job**: the API queues it and returns at once, and a separate worker process runs it.

## Running it

With Docker Compose (copy `.env.example` to `.env` first):

```sh
docker compose up -d --build            # database, migrations, API and one worker
docker compose up -d --scale worker=3   # more workers, to run jobs of several projects at once
docker compose logs -f api worker
```

The API is on http://127.0.0.1:8000 (`MYTHRA_API_PORT` changes the port), with interactive docs at `/docs`. The `migrate` service brings the schema up to date and exits, and the API and workers only start once it has succeeded. Generated media lives in the `media` volume, which the workers write and the API serves.

Stopping a worker (`docker compose stop worker`, or `down`) lets it finish its current job first, for up to 10 minutes (`stop_grace_period` in `compose.yaml`). A job still running after that is killed and later marked failed (see below).

From the venv instead, for development (the tests also use the venv):

```sh
docker compose up -d postgres
.venv/bin/alembic -c server/alembic.ini upgrade head
.venv/bin/uvicorn --factory server.api.app:app_from_settings --port 8000   # --host and --port change where it listens
.venv/bin/python -m server.production.worker
```

There's no authentication yet, so the API only listens on localhost, both ways.

## Jobs

Queue a scene run with `POST /projects/{id}/scenes/{n}/jobs`:

| Body | Runs |
|---|---|
| `{"action": "run_all"}` | everything that can run, until the scene is finished or a step fails |
| `{"step": "video"}` | one step, for every target that needs work |
| `{"step": "video", "shot": "shot_02"}` | one step for one shot (add `"effect"` for one sound effect) |
| `{"action": "redo", "step": "video"}` | new takes, even of targets that are done |

Reference images are queued with `POST /projects/{id}/assets/{character|location}/{asset_id}/jobs`.

Then poll `GET /jobs/{job_id}` until `status` is `succeeded`, `failed` or `cancelled`. While a job runs, `progress` lists each target it finished, and `error` says why a failed job failed.

- **Order.** A project's jobs run one at a time, in the order they were queued. Different projects run in parallel, one per worker.
- **Shot IDs are checked when a job runs, not when it's queued,** so you can queue the script and then the voice of `shot_02` before the script exists.
- **Cancelling.** `POST /jobs/{job_id}/cancel` cancels a queued job straight away. A running job stops after the target it's working on, because a model call can't be interrupted.
- **Workers that stop.** A worker that crashes or is killed stops updating its job's heartbeat. After 5 minutes the job is marked failed, and the project's next job can start. It's never retried automatically, so paid work isn't repeated without asking.

## Editing while a job runs

While one of a project's jobs is running, requests that change the project or any of its scenes get **409** ("project is busy"). Otherwise the job's save would fail, and its output would be lost. Reading, queuing more jobs and cancelling still work. Edits are allowed while jobs are only queued, because a job reads the project when it starts.

## Orphaned media

A worker that's killed mid-run can leave media files that no take points to. `GET /media/orphans` lists them and `DELETE /media/orphans` deletes them, with the folders they leave empty. Both skip files newer than `min_age_hours` (default 1), since a run writes its file just before saving the take that points to it.

## Errors

Errors are returned as `{"detail": "..."}`.

| Status | Meaning |
|---|---|
| 400 | Invalid request for the project's state: a duplicate ID, a model of the wrong type, a shot that doesn't exist, a script take that has no file |
| 404 | No such project, scene, character, take, model or job |
| 409 | The project is busy, a step isn't ready (missing script, voice or dependency), someone else saved first, or the job already finished |
| 422 | The request body or parameters don't match the schema (also unknown fields) |
