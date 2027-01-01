# Model catalog

The platforms and models that projects can choose live in the database, in the `platforms` and `models` tables. The code reads them as a `Catalog` (`server/catalog.py`).

**The clients are the source of truth.** Each client in `server/clients/` lists the models it runs, with their capabilities, and `server/catalog_sync.py` brings the tables in line with them. The tables stay in the database because projects refer to their models, and because the database decides what code doesn't: which model of each type new projects use.

The sync runs after the migrations, in one command:

```
python -m server.db.upgrade      # from the venv: ../.venv/bin/python -m server.db.upgrade in server/
```

Docker Compose's `migrate` service runs it before the API and workers start. With `compose.dev.yaml` (which runs the mounted `server/` folder), apply a change to a client with the command below; `run` waits for the sync to finish, so the API and workers only restart once it has succeeded:

```
docker compose run --rm migrate && docker compose restart api worker
```

## Add a client
A client needs nothing outside its own files but its prices (see What a model costs). Put a platform's clients in a package of their own, such as `server/clients/google_client/` (every module under `server/clients/` is imported, so its classes register themselves):

```python
# google_client.py: the platform's shared base
class GoogleClient(BaseClient[InputT, OutputT], KeyCheck, platform="google", api_key=ApiKey("Google")):
    """Shared base for clients of Google's models."""

    @classmethod
    def check_key(cls, key: str) -> None:
        gemini_api.list_models(key)   # a call that makes nothing and costs nothing

# google_video_client.py: one client per model type
class GoogleVideoClient(GoogleClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    MODELS = (
        Model("google", "gemini-omni-1.1-flash", ModelType.VIDEO, max_reference_images=6, supports_first_frame=True,
              clip_seconds=tuple(range(3, 11)), aspect_ratios=("16:9", "9:16"), supports_seed=True,
              notes="Verified against https://... on 2026-10-27. ..."),
    )

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        ...  # self.api_key() is the key set for google on the settings page
```

- **Platform details** are keywords next to `platform=`: `api_key`, that the platform takes an API key (`ApiKey` in `server/clients/api_keys.py`, with the provider's name for the settings page and, where it helps, what kind of key), and `default_voice`, the voice for speakers without one (see below). The key is set on the settings page and kept in the database, encrypted (`server/deployment/keys.py`); `self.api_key()` asks for it when it's called, so a key changed there is used from the next call on, and fails without one, telling the person to add it in Settings. A platform's models can't be chosen until its key is set (`GET /models` says why in `unavailable`).
- **Checking a key.** A shared base that's also a `KeyCheck` gives `check_key(key)`: a call to the provider that makes nothing and costs nothing (listing models, reading the account), raising the provider's error, of kind `setup` for a key it refuses. It can return a note for the person about a key the provider took (a permission it lacks, and what that means). The settings page's Test button, and saving a key, use it.
- **A refused key.** When the provider refuses the key itself, on any call, give the error `api_key="refused"` (`server/clients/errors.py`): the person is told to check the key in Settings, in place of "needs attention" and a `ref`. Go by the provider's own code. `http_refused_key`, which goes by a 401, is only for a provider whose 401 means nothing else. A permission the key lacks, an IP allowlist or a model that isn't activated isn't a refused key, and when an answer doesn't say which it is, leave `api_key` out: a wrong "refused" has a good key replaced.
- **An answer that's cut off.** On every request, one that submits too, catch `NO_ANSWER` (`server/clients/errors.py`), not only `OSError`, which an answer that stops partway isn't, and read a refusal's body with `error_answer`, since it can be cut off as well. The error is `busy`, with no `rate_limit`, since what was asked for may have been made, and charged for, all the same (a refusal is still sorted by its HTTP status, a 429 as a rate limit, except Claude's, whose SDK doesn't give the status of one that's cut off). A provider's SDK can let its HTTP library's errors through once a streamed reply has begun: `NO_REPLY` in `anthropic_client.py` has Claude's.
- **Rate limits.** The client says what a 429 means, and the worker and the client itself wait it out (A provider's own limits in `docs/api.md`):
  - Give the error its `rate_limit` (`rate_limit_of` in `server/clients/rate_limits.py`), with `nothing_made=True` **only for the request that asks for something to be made**. The worker starts that target over, so a wrong `True`, on a status request, say, pays for the same thing twice. `test_rate_limits.py` lists every function of the clients on one side or the other: add the new ones.
  - Ask about a submitted task (its status, its file) through `asked_again`, which waits and asks again in place, so a task that's paid for isn't lost. It does the same after a failure that passes (A provider that fails for a moment in `docs/api.md`), which the client marks: give the error its `passing`, from `passes` for a request that got no answer and `http_passes` for an HTTP status. **Never send a request that submits through it.** `test_rate_limits.py` lists the statuses, the downloads and the requests that submit: add the new ones. A provider's SDK that asks about tasks needs its own retries turned off, so they don't multiply.
  - Sort a 429 about the account (no credit left, a spending limit reached) as `setup` by the provider's code: only a `busy` error keeps its `rate_limit`.
  - Make a provider's SDK leave a 429 alone (as `claude()` in `anthropic_client.py` does): one that sleeps and tries again by itself holds the job with no reason shown and no way to cancel.
- **`MODELS`** lists each model the client runs, with the capabilities in the table below. A model's platform and type must be the client's, and its ID unique on the platform. Leave `retired` and `is_default` unset: the database decides those.
- **Optional libraries.** A client whose libraries are an optional extra of the server (the Local platform's `local`, in `server/pyproject.toml`) imports them only inside the functions that run its models, and lists their top-level module names in `LIBRARIES`, leaving out those the server always has. Where one can't be imported (`importlib.util.find_spec`, once per process), its models are still listed, with `unavailable` saying `WITHOUT_LIBRARIES` (`unavailable_kind` `not_installed`), and can't be chosen or run. The tests count every client's libraries as installed (`missing_libraries` in `server/tests/conftest.py`), and a test adds a name to make it missing. A test keeps the list in step (`server/tests/test_client_libraries.py`): it reads the imports of the client's module and of the modules of its package that it imports, directly or through one another, and fails when one imports a library that isn't one of the server's main dependencies and isn't listed, or when `LIBRARIES` lists one that none of them imports. It goes by whole modules, so what a shared module imports counts for every client that uses it.
- **A service beside Mythra.** A client whose models run on one (the local text model's Ollama) overrides `service_missing(model)` to say, in words for the person, why it can't run the model, or None when it can. Its models are then listed and refused like those without their libraries (`not_installed`), but only where models are listed and chosen. It isn't asked when a client is made, since clients are made for more than calls (each output's cost estimate makes one), and an answer that's a few seconds old would fail steps that could run; a call has its own errors. When the client knows how to fix one of kind `setup`, it gives the error `advice`, whole sentences in Mythra's own words, which the person is told in place of "needs attention" and a `ref`; share its words with `service_missing`, as `ollama_text.py` does (`NOT_ANSWERING`, `not_pulled`). Advice can also go with `busy`, when trying again may not be enough (`TOO_SLOW`, `PROXY_WAITED`). Sort a refusal by whether it's in the service's own form (`_refusal`), since another server or a proxy can answer at its address. Keep `service_missing` quick, with a short timeout and the answer kept a few seconds (`PulledModels` in `ollama_text.py`), since the pages that list models wait for it.
- **What each model needs.** A client that keeps something for each model itself (the Local clients' Hugging Face repository or Ollama tag, by the model's ID) overrides `still_runs(model_id)` to say whether it still has it. A project keeps a model that was taken off `MODELS`, and its steps go on calling it, so keep its entry for as long as a project may have the model. Where it's gone, the project's page says no client runs the model any more (`Pipeline.cant_run`), and a test checks that every listed model has its entry.
- **A model's ID** is the provider's own, which can have slashes in it (OpenRouter's `alibaba/happywan`, so the model is `openrouter/alibaba/happywan`): whatever takes `platform/id` apart splits at the first slash only, and a route with a model's ID in its path takes it as `{model_id:path}`.
- **Libraries** go in a `requirements.txt` in the package. The Docker image installs every client's, so add `--build` when you add or change one (`docker compose up -d --build`). In the venv, install them with:

  ```
  .venv/bin/pip install -e "server[dev]" $(find server/clients -name requirements.txt -printf '-r %p ')
  ```

  A missing one fails `server/tests/test_imports.py`.

## How much a model may be used
`server/model_limits.toml` limits how much each model is used, across every worker:

- **`at_once`**: how many requests run at the same time (1 when not set).
- **`per_minute`**: how many start in any minute (a rolling 60 seconds). More wait for the minute to pass.
- **`per_day`**: how many start in any 24 hours (rolling, not the calendar day). More aren't waited for: the target fails with when the limit frees up ("… takes 10 a day, all used in the last 24 hours; more from 2026-10-31 14:05 UTC"), so a job doesn't run for hours, holding up edits to its project. The output shows up as failed, to run again later, except when the job was a change of one of its takes, which leaves it as it was.

A model that isn't listed runs one request at a time, with no limit per minute or day. List a model with its limits (a plain number is `at_once`), or put it in a group whose models share one limit, set once for the group:

```toml
[groups.sync]
# An account's concurrent generations, across its models: 1 on the Free plan, 3 on Creator (https://...).
at_once = 1
models = ["sync/lipsync-2-pro", "sync/lipsync-2"]

[groups.claude-opus]
# Claude Opus 5.6 and 5.5 share one limit: 4,000 requests a minute on the Start tier (https://...).
per_minute = 4000
models = ["anthropic/claude-opus-5-6", "anthropic/claude-opus-5-5"]

[models]
"elevenlabs/eleven_v4" = 2
```

- **Limits count across workers**, every generation of the model or group (`JobQueue.start_generation`), so they hold however many workers run. What a run makes without calling its step's model (a project's track copied in, a cropped keyframe) doesn't count, except for a staged keyframe with no one in it, and a run can only call the model it was counted for (`ModelUse` in `server/production/context.py`). Per minute and per day count when generations started, failed ones too, as providers do, and each start of a target its provider refused for a rate limit; those uses (`limit_uses`) are kept for a day.
- **Use the provider's documented limits for its entry plan**, and say where they're from in a comment. Providers usually limit an account (all its keys), sometimes across its models, which is what a group is for. Limits on tokens, or on spending, aren't modelled.
- **The local GPU models are the `local-gpu` group**, with `at_once = 1`: two of them at once run out of VRAM (`docs/local-models.md`).
- **Each deployment sets its own** on the client's settings page, for its accounts' plans: any group's or model's `at_once`, `per_minute` and `per_day`, over the file's, which it keeps for what it doesn't set (a model in a group is set through its group). They're kept in the database (`server/deployment/settings.py`), and workers use a change from their next start of a generation, within a couple of seconds, without restarting (Settings in `docs/api.md`).
- **Why a job waits** is on the job while it runs (`waiting` in `docs/api.md`), such as "Waits for openai/gpt-image-2.5-flare, which starts 5 a minute", and the client's jobs bar says so.
- The API and workers refuse to start with an invalid file (a limit below 1, an unknown kind of limit, a model listed twice), and a test checks the file names only models clients declare. A deployment's own limit that the file no longer allows (a group it dropped, a model it put in a group) is kept but not used, and the settings page says so.

## What a model costs
Every call of a model is recorded with what it used and what it cost (`server/costs/`, and Costs in `docs/api.md`). The client measures; the list prices are in `server/model_prices.toml`, and a deployment's own on the settings page.

- **What a client reports.** A call's usage is meters by name, in the units its provider charges by. By default they're its model type's (`DEFAULT_METERS` in `server/clients/usage.py`): seconds of video, music, sound or lip-synced video, characters spoken, images, or a text model's input and output tokens, worked out from the request. A client whose provider charges by something else lists its own `METERS` (OpenAI's tokens in and out, ElevenLabs' `credits`, sync.so's `frames`, ModelArk's `tokens`). A client whose provider says what a call used sets `self.usage` in `generate()`, before returning, and before raising when the provider bills a failure (Claude bills a refusal's tokens); otherwise a successful call used what its request asks for, and a failed one nothing.
- **Estimates.** `expected_usage(size)` says what a call will use before it's made, from a `Size` (the prompt's or line's characters, how long what it makes is, how many images go with it); by default in the model type's units. Override it when the client charges otherwise (OpenAI's output tokens for the size and quality it asks for). Leave out what the request can't tell, such as a text model's reply: estimates then take it from the user's earlier calls.
- **The price.** Give each model a rate per unit of every meter its client lists, under `[models."platform/id"]`, and say how its platform is billed under `[platforms.<name>]`: `per_use` (rates in dollars; a subscription paid as well isn't counted), `allowance` (rates in the plan's units, each worth the plan's price over what it allows), `free` or `fake`. An allowance needs `plan_prices` (by the plan name the provider reports, for a client that implements `SubscriptionInfo`, which is asked at most once an hour) or `plan_price`, and `allowance` for a client that can't say (an allowance or a last day given is used over the report, and the report's are used when none is given). A client's `subscription()` returns the plan's name and allowance, and where the provider says, how much is used and when it renews or ends, which the settings page shows (ElevenLabs' credits; Kling's packages in use, as one plan). Use the provider's list prices for its entry plan, with the source in a comment. A test checks every model of a priced platform has a rate for each of its client's meters.
- **Each deployment sets its own** on the client's settings page (Settings in `docs/api.md`), kept in the database over the file's (`server/deployment/settings.py`): a platform's billing and plan, which replace the file's entry whole, and a model's rates. Rates are in dollars per use and in the plan's units by allowance, so a deployment's own rates are kept by billing and only those of the billing in use count, and the file's count only while the platform is billed as the file says: a platform switched to another billing prices nothing until its models have rates for it, rather than charging dollars as plan units. Free and fake platforms can't be changed. The API and workers refuse to start with an invalid file; a deployment's own price that can't be used is kept but not used, and the page says so.
- A call whose price isn't set is recorded without a cost, shown as unpriced. Changing a price doesn't change what earlier calls cost; what's expected follows it at once.

## Changing models
- **Fix a model's capabilities**: change its entry in `MODELS`. The next sync updates the row.
- **Add a capability**: add a field to `Model` (`server/constants/ai_platforms.py`), defaulting to "not supported", and a row to the table below. The catalog keeps a model's capabilities as one JSON object (`models.capabilities`, from `Model.capabilities()`), and the API shows every field of `Model` (`ModelOut`), so neither needs a change and there's no migration; the client adds the field to its `Model` type in `client/src/lib/api.ts` only if it reads it. Until the next sync, models in the catalog don't have it, so they read as not supporting it.
- **Retire a model**: remove it from `MODELS`. The sync retires the row instead of deleting it: retired models are no longer offered, but projects that already use them keep them until they choose another model, and the database refuses to delete a model that a project still uses. Listing it again brings it back. The default model of its type is kept unretired, with a warning in the log, until another model is the default and the sync runs again. Meanwhile it's told as one that can't run, "No client runs … any more" (`no_client`, see Models in `docs/api.md`), on the settings page and in a new project's form, and it can't be chosen; projects that use it keep it and still run it (a Local model, for as long as its client keeps what it needs: What each model needs, under Add a client).
- **A model's type** can't change: projects use it as the type it was. Give the new one another ID.

## Change the default model
New projects use the model marked `is_default` for each type (one per type, never a retired one). It's the database's choice, so the sync never changes it. Choose it on the client's settings page (`PUT /settings/default-models/{type}`, see Settings in `docs/api.md`), which offers only models that can run; on a real deployment, this is how projects stop starting on Mock. To ship a new default with the code instead, write a data migration that clears the old default and sets the new one, in that order.

Write migration rows as literal values with a table defined inside the migration. **Don't import app code** (such as `server.db.tables` or `server.constants`): a migration must keep doing exactly what it did when it was written, even after that code changes. Create one from the `server` folder with `../.venv/bin/alembic revision -m "..."`.

## A platform's default voice
`default_voice` (in the database, `platforms.default_voice`) is used for any speaker without a voice set on that platform. Leave it unset (as for every real platform today) to require a voice per character and for the narrator; the voice step then stops with "Set a voice for … on …" before calling the provider.

## Add a model type
A type is more than data: it needs code (a `ModelType` value in `server/constants/ai_platforms.py`, its input and output in `server/clients/payloads.py`, and the steps and clients that use it). Add the code and a migration inserting the type's name into `model_types` in the same change. A test fails if the two don't match, and the database rejects models whose type isn't in `model_types`.

## Capabilities

| Field | Meaning |
|---|---|
| `type` | `text`, `image`, `video`, `speech`, `music`, `lipsync` or `sound` (sound effects and ambience) |
| `max_reference_images` | How many reference images the model accepts (0 if none); for a text model, how many images it reads with a prompt (`TextInput.images`), such as a location's reference images for its set, which a model that reads none builds from the words alone |
| `supports_first_frame` | Whether a video model can start from a given image |
| `supports_references_with_first_frame` | Whether a video model takes reference images in the same request as a first frame; without it, a clip that starts from a keyframe is sent no reference images, which its take lists as left out (the keyframe already shows them) |
| `supports_last_frame` | Whether a video model can end on a given image (a shot's end frame) after starting from a first frame; without it, the end frame is left out of the request, which its take lists. A request with a last frame is sent no reference images, since no provider is known to take both |
| `clip_seconds` | Clip lengths a video model can generate, shortest first |
| `max_change_seconds` | Longest video a video model can change as described (`VideoInput.video`, given the clip with the words and reference images, it makes the clip again with the change, as long as it was); 0 when it can't, so its takes can't be changed. A longer take, such as one another model made, is refused before the provider is called |
| `aspect_ratios` | Shapes an image or video model can produce, such as `16:9`; image and video steps check the project's ratio against it before calling the provider |
| `max_seconds` | Longest clip a sound or music model can make; a sound effect, or music for a scene, longer than this fails before the provider is called, and ambience is made at most this long and looped. Generating a project's track in the new project form can't ask for more either |
| `supports_audio_reference` | Whether a music model can be given a track to make a variation on (`MusicInput.reference_audio`), for music a script asks for as a variation on a project track; without it, the variation is made from the track's description only |
| `supports_sound` | Whether a video model can make its clip's soundtrack from a description (`VideoInput.sound`), for workflows that make lines, sound effects, ambience or music with the picture (`docs/workflows.md`); without it, such a workflow's video step fails before the provider is called. A client given a sound keeps the clip's audio, and given none, asks for silence and drops it |
| `max_voices` | How many speakers' voices a video model that speaks lines takes, each a voice of its platform (`SpokenLine.voice`), so a character sounds the same in every clip; its client lists them by implementing `Voices` (`server/clients/voices.py`) |
| `supports_seed` | Whether the model takes a seed, which makes a result repeatable: runs give it the output's, entry's or project's seed (see Seeds in `docs/api.md`) or a new one, recorded on the take; its client's `generate()` must pass `seed` on |
| `supports_voice_cloning` | Whether a speech model can make a new voice from a recording of a speaker; its client must also implement `VoiceCloning` (`server/clients/voices.py`) |
| `supports_delivery` | Whether a speech model can be told how a line is said (`SpeechInput.delivery`, a few words from the script) without saying it aloud; without it, the note isn't sent, and changing it leaves the voice takes current |
| `min_face_pixels` | The smallest face a lip sync model can follow, in pixels of width and of height (0 when it doesn't say): frames where the speaker's face is smaller are sent without a box, so they're left as they are, and a speaker never that large fails before the provider is called |
| `is_default` | The model new projects use for its type (set in the database, not in `MODELS`) |
| `notes` | Where and when the values were verified |

Leave capabilities at their "not supported" defaults until they're checked against the provider's documentation, and record the source in `notes`.

## Send a model something new

What a step sends its model goes through four places, and only these need to change:

1. **The step's plan** (`plan()` in `server/production/steps/`). Put the value in `Plan.params` (or `files`, for another output's take). The plan is hashed, so a take made without the value goes stale once it changes. A take made before the value existed would go stale too, so add what the plan was before to the step's `older_plans()` (lip sync's and the script step's are examples), saying what changed and when: a take made from an older plan counts as made from the new one (`StepContext.made_from`), until what it names changes. `plan()` then says only what the step does now, and `server/tests/test_plan_hashes.py`, which pins the hashes existing takes recorded, fails if a change misses it.
2. **The payload** (`server/clients/payloads.py`): a field on the step's input, such as `LipSyncInput.speaker_boxes`, with a default so other clients ignore it. `produce()` copies it from the plan, or works it out from what the plan names (lip sync finds the speaker's boxes in the video it's given).
3. **The clients that can use it** send it in their provider's terms (`options()` in `sync_lipsync_client.py` turns the speaker's boxes into sync.so's `bounding_boxes`). A capability in the table above says which models can, when not all of a type's clients can.
4. **The docs**: `docs/api.md`, for what users and clients see.

When the user sets the value on each output, add it to the step's `SETTINGS` model (lip sync's `LipSyncSettings`), and refuse what doesn't fit in `check_settings()`. The slot keeps it (`Slot.settings`), one route sets it for every step (`PUT .../slots/{step}/settings`), and `GET /project-rules` lists it on the step, so none of that changes. When the step can't run without it, say so from `needs()`: one place (`Pipeline._blockers`) keeps the output from running and tells the status, runs and workers why. The client needs a control for the new setting in the take panel (`take-drawer.tsx`, shown when the step lists it).
