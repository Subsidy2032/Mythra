# HTTP API

The API (`server/api/`) is a thin layer over `Pipeline` (`server/production/pipeline.py`). Anything that calls a model runs as a **job**: the API queues it and returns at once, and a separate worker process runs it. The one exception is **suggestions** (see below), which save nothing.

## Running it

With Docker Compose (copy `.env.example` to `.env` first):

```sh
docker compose up -d --build            # database, migrations, API and one worker
docker compose up -d --scale worker=3   # more workers (one runs several jobs at once already)
docker compose logs -f api worker
```

The API is on http://127.0.0.1:8000 (`MYTHRA_API_PORT` changes the port), with interactive docs at `/docs`. The `migrate` service brings the schema up to date, syncs the model catalog with the clients (`docs/model-catalog.md`) and exits, and the API and workers only start once it has succeeded. Generated media lives in the `media` volume, which the workers write and the API serves.

To run models on this machine's GPU (the Local platform), add `compose.gpu.yaml`; see `docs/local-models.md`.

Stopping a worker (`docker compose stop worker`, or `down`) lets it finish the jobs it's running first, for up to 10 minutes (`stop_grace_period` in `compose.yaml`). A job still running after that is killed and later marked failed (see below).

From the venv instead, for development (the tests also use the venv):

```sh
docker compose up -d postgres
.venv/bin/python -m server.db.upgrade      # the migrations, then the catalog sync
.venv/bin/uvicorn --factory server.api.app:app_from_settings --port 8000   # --host and --port change where it listens
.venv/bin/python -m server.production.worker
```

Every route but `POST /auth/login` needs a logged-in user (see below). The API speaks plain HTTP, so it only listens on localhost, both ways; the client reaches it inside compose.

To call it yourself, log in and send the token with each request (in `/docs`, the Authorize button does the same):

```sh
TOKEN=$(curl -s localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"username": "mythra", "password": "..."}' | jq -r .token)
curl -s localhost:8000/projects -H "Authorization: Bearer $TOKEN"
```

## Users and logins

The web client (`client/`, see `docs/client.md`) logs in through the API; users and their sessions are saved in PostgreSQL (`server/auth/users.py`).

- **The first user.** When the API starts and there's no `mythra` user, it creates one with a generated password and logs it once, at WARNING: `docker compose logs api | grep "first user"`. That user has to choose a new password after logging in (`must_change_password`).
- `POST /auth/login` with `{"username", "password"}` returns `{"token", "user"}`. Send the token as `Authorization: Bearer <token>`; it's valid for 14 days. Only its SHA-256 is stored.
- `GET /auth/me` returns the logged-in user, `POST /auth/logout` ends the session (204).
- `POST /auth/password` with `{"current_password", "new_password"}` sets a new password of at least 12 characters and clears `must_change_password`. The user's other sessions end; this one stays logged in.

Passwords are hashed with scrypt. A wrong username or password, or a missing or expired session, is **401**. A user who still has the generated password gets **403** from everything but `/auth` until they change it.

## Projects

- `GET /projects` lists every project, newest first, as `{"id", "title", "premise", "aspect_ratio", "created_at"}`, without loading the rest of each. `GET /projects/{id}` returns one with its whole bible, its `model_choices` (by step) and its `version`, which every change to it increments.
- `POST /projects` creates one (see Models). `PATCH /projects/{id}` changes its `title`, `premise`, `style`, `aspect_ratio` or `loudness`, and `DELETE` deletes it with its scenes, takes, media and queued jobs.
- Characters, locations and props are added with `POST .../characters` (`/locations`, `/props`), changed with `PATCH .../characters/{id}` and deleted with `DELETE`, which deletes their reference images (takes and files) and a character's voice recording too. Their tracks become the whole project's.
- **Deleting what scripts use.** The bible is only context for a script, so changing it doesn't outdate one, but a script that uses something since deleted (a character, location or prop its shots show or that speaks, an extra image a shot chose, a track) goes stale, saying what (`The script uses character 'mara', which was deleted`), and so does one that uses a track as a kind it isn't any more. A scene run then writes it again before the shots that wait on it. Accepting such a script doesn't make it done (`Step.outdated` in `server/production/steps/base_step.py`).
- **What scripts use.** `GET /projects/{id}/script-uses` lists what the scenes' selected scripts use, as `[{"kind", "id", "image", "as_kind", "scenes"}]`: `kind` is `character`, `location`, `prop` or `track`, `image` an extra image of the entry (null for the entry itself), `as_kind` the kind a track is used as, and `scenes` the scenes whose script uses it. A client can say which scripts deleting something puts out of date before it does.
- **Which reference images shots send.** `POST /projects/{id}/shot-references` with `{"shots": [{"location", "characters", "props", "images"}]}` (each as a script's shot has them, all optional) says which reference images those shots would send, such as a script's while it's edited; it saves nothing. It returns `{"limits": [{"step", "label", "max_reference_images"}], "shots": [[{"kind", "id", "image", "steps"}]]}`: `limits` has each step that sends reference images (the keyframe and the video) with how many its model takes, and `shots` each shot's reference images in the reference order (see Props, documents and tracks), each with the steps whose models take it, so one with fewer `steps` than `limits` is left out of the others.

## Scenes

- `POST /projects/{id}/scenes` with `{"direction", "target_seconds"}` (both optional: without a direction the script carries the story on, and without a target length the story decides how long the scene runs) adds a scene after the last, as `{"number"}`. `PUT .../scenes/{n}/direction` and `PUT .../scenes/{n}/target-length` with `{"target_seconds": <seconds or null>}` change them, which makes the script stale, and `DELETE .../scenes/{n}` deletes the scene with its takes, media and queued jobs.
- The script plans each shot's length (`seconds` on a shot, optional) to add up to the scene's target length, within the clip lengths the video model makes. A shot's clip is the shortest the model makes that fits both its planned seconds (capped at the longest clip) and its voice line, up to where the line ends; without `seconds`, the line alone decides. A line starts with its shot unless `line_start_seconds` on the shot says how many seconds later, for action before it. Changing that moves the line in the captions and the mix and remakes its lip sync (the model gets the voice with silence before it), and only asks for a new video when the clip has to get longer. `GET .../scenes/{n}/length` says how long the scene runs as planned, as `{"seconds", "target_seconds", "shots": {"shot_01": 4, ...}}`, from each shot's voice take once there is one, with its transitions and black counted in `seconds` (see Editing). It's 409 while the scene has no script, or while a transition doesn't fit.
- **Editing.** How the shots are put together is the scene's `editing` (in `GET .../scenes/{n}`), chosen after the script and changing only the subtitles and the assembled scene, never what a model makes. `PUT .../scenes/{n}/cuts/{shot}` with `{"kind", "seconds"}` sets how a shot begins after the one before it: `cut` (the default; it removes the choice), `dissolve` (the two shots overlap by `seconds`, so the scene gets shorter) or `fade_black` (the one fades out to black and the next in, `seconds` in all, half each, keeping the length). The first shot has none (400) and a shot not in the script is 404. `PUT .../scenes/{n}/edges` with `{"opening", "ending"}`, each `{"fade_seconds", "black_seconds"}`, sets the fade from and to black over the first and last shot and the black held before and after the scene, which adds to its length; a scene ends on a 1 s fade to black unless it's changed. Transitions and fades are up to 3 s and black up to 5 s (`max_transition_seconds`, `max_black_seconds` in `GET /project-rules`). Each takes at most half of each shot it touches, and a dissolve can't start before the line of the shot it leaves ends; one that doesn't fit leaves the subtitles and the scene stale with the reason. Cuts of shots no longer in the script are ignored. Music and ambience are still made as long as the clips back to back, so editing never makes them stale.
- `GET /projects/{id}/scenes` lists the scenes in order, as `[{"number", "direction", "summary", "shots", "cover_shot", "states"}]`: the script's summary and number of shots (null and 0 without a script), the first shot with a keyframe (to show the scene by), and how many of the scene's outputs are in each state (`{"done": 12, "stale": 1}`). It builds every scene's status, so it reads as much as asking for each one's.
- `GET .../scenes/{n}/status` lists every output of the scene in step order, as `[{"step", "target", "state", "ready", "takes", "selected", "message", "needs"}]`: `state` is `pending`, `done`, `skipped`, `failed` or `stale`, `ready` says what it's made from is done and nothing is asked of the user, `message` why it failed, is stale, can't be made yet, or isn't needed, and `needs` what the user has to do before it can be made (such as marking the speaker's face, see Lip sync), or null. An output the script makes unnecessary (the voice of a shot without a line, lip sync for narration, music or ambience the script doesn't ask for) is `skipped` from the start, without a run; if a take of it was in use, it's `stale` until a run clears it. Before the scene has a script, only the script and the scene's own outputs are there.
- **Assembly.** The last step, `assembly` ("Scene"), puts the scene together as one MP4 without calling a model (`server/production/assembly.py`), once every shot's voice, video and lip sync, every sound effect, and the ambience and music are done or not needed. Each shot shows its lip-synced clip, or its video without one, for as long as its clip runs (`GET .../length`), back to back except where they dissolve, after the black held before the scene: the timeline the subtitles use. A clip that runs longer is cut, and a shorter one holds its last frame. Dissolves blend one clip into the next, fades go to and from black, and black holds are black and silent. Clips of another size are scaled to fit the largest and letterboxed, at the fastest clip's frame rate up to 30. The sound is mixed from the voice, effect, ambience and music takes, not the clips' own sound: lines and effects at their times, ambience looped under the whole picture, and music under it that drops by 10 dB during lines; both fade in and out with the picture (over the scene's opening and ending fades). Then the mix is brought to the project's `loudness` standard (`server/production/loudness.py`): `web` (−14 LUFS, the default, what web platforms play at), `ebu_r128` (−23 LUFS, European broadcast) or `atsc_a85` (−24 LKFS, US broadcast), measured as ITU-R BS.1770 describes, with true peaks limited to 0.5 dB under the standard's ceiling (−1 dBTP, or −2 for ATSC) so the encoded file stays under it; changing it makes only the scene stale. The levels are fixed (`assembly_step.py`). The subtitles' take goes in as a text track (`mov_text`), with overlapping captions shown together, so a downloaded scene carries its captions; browsers ignore the track, so a player in a page loads the subtitles' take as a separate file. A new take of anything it uses (an uploaded subtitles file too), choosing another one, or moving an effect makes it stale. It can't be uploaded.
- **Settings.** What the user sets on an output for its model is its `settings` (shown on the slot): `PUT .../scenes/{n}/slots/{step}/settings` (with `?shot=` and `?effect=` like the other slot routes) replaces them all with a JSON object, which the step reads with its own model (`SETTINGS` in `server/production/steps/`), so unknown names and wrong values are refused (400), as is a step without settings and an output that isn't needed whatever its settings are (lip sync for narration). A step lists the names it has as `settings` in `GET /project-rules`, and a status row has the output's as `settings`. The plan reads them, so a change makes a take made from others stale. Settings that make the output unneeded (lip sync turned off) take effect at once: it's `skipped`, with its takes kept, and the assembled scene goes stale. Needed again, the newest take made from what it's asked now is back in use; without one, it's pending.
- **Lip sync.** A model can't tell who speaks when a shot shows more than one face (sync.so takes the leftmost or most prominent one), so a dialogue shot's lip sync needs the speaker's face marked on the shot's keyframe first: its `speaker` setting, `{"speaker": {"x", "y", "keyframe"}}`. `x` and `y` are fractions (0 to 1) of the keyframe's width and height from its top left, and `keyframe` the number of the keyframe take in use, which the user marked (400 for another take, 409 before there's a keyframe; a mark already set can be sent back as it was, though the keyframe changed since). A shot whose speaker's mouth isn't seen (a voice off screen, a speaker turned away) has nothing to sync: `{"needed": false}` turns its lip sync off, `skipped` with the message "Turned off for this shot", so the assembled scene shows its video as it is, and `{"needed": true}` turns it back on; the speaker stays marked meanwhile. Until it's marked, and again once another keyframe take is chosen, the output's status has `needs` and isn't `ready`: a scene run stops before it (and the assembled scene), and running it is 409 or fails the job saying so. A take made before stays as it is, and marking or moving the speaker makes it stale. The model gets the point in the video's first frame, which is the keyframe, in the video's pixels (`active_speaker_detection` for sync.so).
- **The script.** `GET .../scenes/{n}/script` returns the selected script (409 without one), and `PUT` saves an edited one as a new take. Shots and sound effects keep their IDs (and with them their takes), and new ones get one. The music's and ambience's `caption` is what the subtitles call them, in a few words, since their `description` is a prompt for a model: without one, the captions say "Music" and don't mention the ambience. Changing it only makes the subtitles and the assembled scene stale.
- **Takes.** Each output is a slot, `.../scenes/{n}/slots/{step}` with `?shot=` (and `&effect=` for a sound effect): `GET` it for its takes, `PUT .../selected` with `{"take"}` to choose one, `POST .../accept` to keep the selected one although its inputs changed, `POST .../takes` (multipart `file`) to upload one, and `GET .../file` (`?take=`, the selected one by default) for its file. `?download=true` has a browser save it (`Content-Disposition: attachment`), named after the project and scene: `night-signal-scene-1.mp4` for the scene and `.vtt` for its captions, sharing a name as players expect, and other outputs add their shot, effect and step (`night-signal-scene-1-shot_02-voice.mp3`). `?format=srt` converts captions to SubRip (400 for any other take). An uploaded voice's length is read from the file unless `duration_seconds` is given.
- **What a take was made from.** A take made by running its step has `prompt` (what the model was asked), `inputs` (the takes of other outputs the model was given, in order, as `[{"output", "take"}]`: `output` is the output's key, such as `keyframe/shot_01` or `reference_image/character/mara/side_view`, and `take` its take's number) and `left_out` (what it could have been given but wasn't, as `[{"output", "reason"}]`, such as a reference image past how many the model takes, or the keyframe for a video model that can't start from a first frame). `inputs` is null for takes made before it was recorded, and for uploaded and edited ones.
- **Reference images.** `GET /projects/{id}/assets` lists the status of every reference image, each character's, then each location's and prop's, the main image before the extra ones.

## Jobs

Queue a scene run with `POST /projects/{id}/scenes/{n}/jobs`:

| Body | Runs |
|---|---|
| `{"action": "run_all"}` | everything that can run, until the scene is finished or a step fails |
| `{"step": "video"}` | one step, for every target that needs work |
| `{"step": "video", "shot": "shot_02"}` | one step for one shot (add `"effect"` for one sound effect) |
| `{"action": "redo", "step": "video"}` | new takes, even of targets that are done |

Reference images are queued with `POST /projects/{id}/assets/{character|location|prop}/{asset_id}/jobs`.

Then poll `GET /jobs/{job_id}` until `status` is `succeeded`, `failed` or `cancelled`. While a job runs, `current` lists the targets it's generating now, `progress` each target it finished (both as `{"step", ...the target's fields}`), and `waiting` the targets it waits to start, each with a `reason` ("Waits for kling/kling-4.0, which runs 1 at a time"); `error` says why a failed job failed. `GET /projects/{id}/jobs` lists a project's jobs, oldest first; `?status=` keeps those in a status, and can be given several times (`?status=queued&status=running` for the ones not finished).

- **Side by side.** Jobs run at the same time, in one project too, and so do a job's targets: two shots' videos, or sound effects while keyframes are made. A worker runs up to `MYTHRA_WORKER_THREADS` generations at once (8 by default), and each model only as its limits in `server/model_limits.toml` allow, across every worker: how many at once, and how many start in a minute or a day (see `docs/model-catalog.md`). The local GPU models share one limit of 1 at once, so an image and a video are never made together. A model whose limit for the day is used up fails the target, saying when it frees up, rather than keep the job waiting for hours.
- **What waits.** An output is made by one job at a time. A target waits while one of its dependencies is being made, or may still be remade by a job queued before its own: queue "new take of the keyframe" and then "video", and the video waits for the new keyframe. A target whose dependencies aren't done, with nothing earlier going to make them, fails the job, as running the step directly would. The script step changes the bible, so it waits until nothing else in the project is being made, and nothing else starts while it runs.
- **Shot IDs are checked when a job runs, not when it's queued,** so you can queue the script and then the voice of `shot_02` before the script exists.
- **Cancelling.** `POST /jobs/{job_id}/cancel` cancels a queued job straight away. A running job starts nothing more and stops once the targets it's working on finish, because a model call can't be interrupted.
- **Workers that stop.** A worker that crashes or is killed stops updating its job's heartbeat. After 5 minutes the job is marked failed, and what it was making can be made by another job. It's never retried automatically, so paid work isn't repeated without asking.

## Props, documents and tracks

Besides characters and locations, a project has three more kinds of material, for example for a commercial:

- **Props** (`POST /projects/{id}/props`, `PATCH .../props/{prop_id}`) are products, props and logos, with a name, a description and reference images (under `/assets/prop/...`, like characters). Scripts list the props visible in each shot (`shots[].props`) and can add new ones (`new_props`).
  - `"must_match": true` marks a real object, such as the advertised product. Its reference images have to be uploaded: queuing a reference image job for it is refused (400), a scene run that reaches it without an image fails with a message saying so, and suggestions won't draw one. The uploaded image stays done when the prop's description or the style changes. Props a script adds never have to match.
  - **Reference order.** Keyframes and videos get a shot's references in this order: must-match props, characters, the location, then other props. Each model takes only its `max_reference_images` (the keyframe's image model too): every entry's first image goes in before any entry's second, and the rest are dropped, so the product is the last thing to go. The prompt ends by saying what each reference shows, in order (`1. Mara, Side view`). A reference image that no keyframe or video model takes isn't one of the scene's outputs, so running the scene doesn't make it.
- **Extra reference images.** A character, location or prop has a main reference image and can have more, such as a side view or an open box: `POST /projects/{id}/assets/{kind}/{asset_id}/images` with `{"label"}` (and an optional `"id"`, otherwise made from the label; `main` is taken) adds one, and `PATCH .../images/{image_id}` relabels it, and `DELETE` deletes it with its takes (scripts whose shots chose it go stale). Entries list them as `extra_images`.
  - **Their takes.** Every route under `/assets/{kind}/{asset_id}` (status, `/jobs`, `/takes`, `/selected`, `/accept`, `/seed`, `/file`) takes `?image=<image id>` for an extra image, and works on the main image without it. A generated extra image is drawn as its label says, and relabelling it makes it stale. A must-match prop's extra images have to be uploaded too.
  - **In shots.** The script sees each entry's extra images and chooses, per shot, which images fit: `shots[].images` maps an entry ID in the shot to image IDs (`main` for the main image), such as `{"mara": ["side_view"]}`. An entry left out shows its main image. The script is told how many reference images are sure to reach a shot (the fewer that the keyframe and video models take). Only the chosen images go to the shot's keyframe and video, in the reference order, so a new take of one image makes only the shots that use it stale. A script choosing an image of an entry that isn't in the shot, or one it doesn't have, fails.
- **Documents** (`POST /projects/{id}/documents` with `{"name", "text"}`, `PATCH` and `DELETE .../documents/{document_id}`) are text the script step and text suggestions follow, such as a brief or brand guidelines: plain text or Markdown, up to 20,000 characters each and 60,000 in all. Changing one makes the scenes' scripts stale, like changing the premise.
- **Tracks** (`POST /projects/{id}/tracks`, multipart with `name`, `description`, `kind`, `owner_kind`, `owner_id` and `file`; `PATCH`, `DELETE`, and `GET .../tracks/{track_id}/file`) are the project's own audio, which scenes reuse: MP3, WAV, M4A, Ogg or FLAC, up to 30 MB, uploaded or generated (see Suggestions). The API reads the length from the file and refuses anything that isn't audio (400).
  - **Kind.** `kind` is `music` (the default: a jingle, a recurring theme), `effect` (a sound effect, such as a creature's signature whisper) or `ambience` (a place's background sound). `PATCH` can change it; scripts that use it as the old kind go stale (see Projects).
  - **Other audio.** `PUT .../tracks/{track_id}/file` (multipart with `file`) replaces a track's audio, keeping its ID, and deletes the old file. Scenes that copied the track in go stale, since their plans hold the file's hash.
  - **Owner.** `owner_kind` (`character`, `location` or `prop`) and `owner_id` make the track belong to an entry of the bible, such as the crypt's dripping ambience; give both or neither (400). Without them, it's the whole project's. `PATCH` with `{"owner": {"kind", "id"}}` or `{"owner": null}` changes it; leaving `owner` out keeps it. An owner that isn't in the bible is 404.
  - **In scripts.** The script step sees the tracks by kind, with their owners, and is told to reuse them, preferring those of the entries in the scene. A scene's music can be a music track as it is (`music.track`), or new music made as a variation on one (`music.variation_of`, such as a recurring theme), not both. Its ambience can be an ambience track (`ambience.track`), and a shot's sound effect an effect track (`sounds[].track`), which then lasts as long as the track (its `duration_seconds` is set from it). A track that isn't there, or isn't of that kind, fails the script.
  - **Copied in.** The music, ambience and sound effect steps copy a track the script uses in as their take (source `track`, in the track's own format) instead of calling a model. An effect still has to start within its shot's clip. Assembly fits them to the scene: ambience is looped, and music longer than the scene is faded out at its end.
  - **Variations.** Music made as a variation on a track is made by the music model from the track's name and description and the scene's cue; a model with `supports_audio_reference` is also sent the track's audio. Editing the track's description, or its file for such a model, makes the music stale.
  - Deleting a track deletes its file; scenes that already use it keep their copy, which turns stale. Track files count as used in the orphaned media scan.

## Models

`GET /models` lists the models that can run (with a client for their platform and type, not retired), optionally of one `type`. Speech models include their platform's `default_voice` (null when each speaker needs a voice), so a client knows whether a voice is required without listing the voices. `GET /models/unavailable` lists the ones that can't run yet.

- **On creation.** `POST /projects` takes `"models"`: a model for each type, as `{"<type>": {"platform", "model_id"}}`. Every step of that type uses it, so the `image` model makes both reference images and keyframes, and the `sound` model makes both sound effects and ambience. Types left out get the catalog's default model. A model of the wrong type, a retired one or one without a client is 400, and nothing is created.
- **Later.** `PUT /projects/{id}/models/{step}` with `{"platform", "model_id"}` changes the model of one step. To change a type's model, change it for each step of the type: `GET /project-rules` lists them (`model_steps`).
- **What it makes stale.** An output goes stale when its request changes: its prompt, parameters, the takes it's given or its seed. Choosing another model doesn't by itself, so takes the old model made stay in use, and the next run uses the new one. A new model that changes the request does make it stale: one that takes fewer reference images, makes other clip lengths or another aspect ratio, or (for speech) is on another platform, whose voices differ. Each take says which model made it (`takes[].model`, `"platform/id"`; null for takes no model made, and for those made before it was recorded). Takes made before the model was left out of this count as made from the current request too, whichever model of the step's type made them.

## Project rules

`GET /project-rules` returns what a project can hold, so a client can check a form before sending it: `max_seed`, the document limits (`max_document_chars`, `max_total_document_chars`), the file limits (`max_track_bytes`, `max_voice_sample_bytes`), the editing limits (`max_transition_seconds`, `max_black_seconds`), `audio_extensions`, the `model_types` a model is chosen for, the type each step that uses a model takes (`model_steps`, such as `{"keyframe": "image"}`), the `track_kinds`, the `steps` in the order a scene runs them, and the `loudness_standards` a project can choose, each with its `name`, a `label` ("Web and social"), its `lufs` and its `true_peak_db` ceiling. Each step has its `name`, a `label` ("Sound effects"), its `scope` (one output per `scene`, `shot`, sound `effect` or reference image, `asset`), its `model_type` (null for subtitles and assembly, made without a model), the `media` its output is (`script`, `image`, `audio`, `video` or `captions`) whether a take can be `uploadable` (all but the script, which is edited, and the assembled scene, which is made from the others), and the `settings` the user sets on its outputs, by name (`["speaker"]` for lip sync, `[]` for most). Each track kind has its `label`, its `phrase` in a sentence ("a sound effect"), the `model_type` that makes its audio, the `default_seconds` of a new one, and an `example_name` and `example_description`. They come from the step that makes the kind (its `TRACK`, see `server/production/steps/tracks.py`), so a new kind only needs its step, and the client lays out a scene from `steps`, so a new step needs no change there. The API checks everything again.

## Seeds

A model with `supports_seed` (see `GET /models`) is given a seed, so a result can be made again with the same request. Each output's seed is the first of these that's set:
1. **The output's own.** `PUT /projects/{id}/scenes/{n}/slots/{step}/seed` (with `?shot=` and `?effect=` like the other slot routes) and `PUT /projects/{id}/assets/{kind}/{asset_id}/seed` (with `?image=`) pin it. The slot shows it as `seed`. A step whose model doesn't take a seed refuses one (400).
2. **Its entry's**, for a reference image: `PUT /projects/{id}/characters/{id}/seed` (and `/locations/…`, `/props/…`) sets it for all of the entry's images, main and extra, but not for the keyframes and videos of shots it's in. The entry shows it as `seed`. A must-match prop refuses one (400), since its images are never generated.
3. **The project's**, for the model's type: `PUT /projects/{id}/seeds/{model_type}` (`image`, `text`…). The project shows them as `seeds` (`{"image": 42}`). `POST /projects` takes `"seeds"` by type; when it's left out, every type gets one at random, so a new project's outputs are repeatable from the start. Projects made before seeds have none. A type's seed is kept while its model doesn't take one, for when one that does is chosen.

Each route takes `{"seed": <0 to 2147483647>}`, or `{"seed": null}` to fall back to the next one. When none is set, each run gets a new seed. A status row (`GET …/status`, `GET /projects/{id}/assets`) has the seed the output's next run uses, as `seed`, and where it comes from, as `seed_from` (`output`, `entry` or `project`; both are null for a new seed each run).
- **A seed is an input.** Setting, changing or unsetting the seed an output uses makes it stale, and a seed picked at random never does. One exception: pinning the seed the selected take was made with keeps it done.
- **Another take of the same inputs** gets a new seed, since its seed would only make the same take again: when a generated take of the slot already has these inputs and this seed, made by the same model, the run picks a new one (another model makes another take with the same seed). It counts as made from the current inputs, like a take made with a seed picked at random. Once the inputs change, runs use the set seed again.
- **Each take** records the seed it was made with (`takes[].seed`). Takes the model didn't make (uploaded, edited, or a project track used as it is) have none. If the model is changed to one that doesn't take a seed, the seeds set are kept but not used.
- **Suggestions** take an optional `"seed"` (see Suggestions). The client sends the project's seed for the field's model (or the entry's, for an image) with the first suggestion, and none with "Suggest another".

## Voices

Each character, and the narrator, speaks in a voice of the project's speech model. Voice IDs belong to a platform, so they're stored per platform: `PUT /projects/{id}/characters/{character_id}/voices/{platform}` and `PUT /projects/{id}/narrator/voices/{platform}` with `{"voice_id"}`. A speaker without a voice on the platform uses the platform's default voice. Real platforms have none, so the voice step fails until one is set.

`GET /models/{platform}/{model_id}/voices` lists the voices a speech model offers (it may call the provider, so the web client only asks when a field asks to show them), as `[{"id", "name", "description", "sample_url", "is_default"}]`. `sample_url` is a recording of the voice when the provider has one, and `is_default` marks the platform's default voice. A model that isn't a speech model is 400.

`POST /models/{platform}/{model_id}/voices/{voice_id}/sample` speaks a short fixed line in the voice, to hear one without a `sample_url` before choosing it, as `{"audio_base64", "duration_seconds"}` (MP3). It runs the model, so it can cost what a line does, and saves nothing. A voice the model doesn't offer is 404, and a model that isn't a speech model is 400.

**Cloned voices.** `PUT /projects/{id}/characters/{character_id}/voice-sample` (and `PUT /projects/{id}/narrator/voice-sample`) takes a recording of the speaker: multipart with `file` (MP3, WAV, M4A, Ogg or FLAC, up to 10 MB) and `consent`.
- **Consent.** `consent` must be `true`, confirming that the user has the speaker's permission to clone their voice. Otherwise the request is 400 and nothing is cloned. The user's name and the time are saved with the recording (`voice_sample.consent_by` and `consent_at`).
- **Cloning.** The project's speech model clones the voice while the request waits, like a suggestion. The new voice becomes the speaker's voice on that model's platform, which makes their voice takes stale. A model without `supports_voice_cloning` (see `GET /models`) refuses the recording (400).
- **Response.** `{"platform", "voice_id", "duration_seconds"}`.
- **The recording** is kept with the speaker (`characters[].voice_sample`, `narrator_voice_sample`), so it could be cloned again on another platform. A new recording replaces it and its file. `GET .../voice-sample/file` returns it.

## Suggestions

`POST /suggestions` asks a model for a value for one field of a project while it's being created or edited (`server/production/suggestions.py`). The body carries the form as it is, since there may be no project yet:

```json
{
  "field": "description",
  "draft": {
    "title": "Night Signal", "premise": "...", "style": "Muted film look", "aspect_ratio": "16:9",
    "characters": [{"name": "Mara Voss", "description": ""}],
    "locations": [],
    "tracks": [{"name": "Theme", "description": "A slow music box waltz", "kind": "music", "seconds": 30}]
  },
  "entry": {"kind": "character", "index": 0}
}
```

- **Fields.** `title`, `premise` and `style` belong to the project and take no `entry`. `name`, `description` and `image` belong to the character, location or prop that `entry` points to (`kind` is `character`, `location` or `prop`), by its position in the draft's list (a new one has no ID yet). `voice` is a character's voice with an `entry` (a `character` only), and the narrator's without one. `audio`, and the `name` and `description` of a track, belong to the draft's track that `"track"` points to, by its position (an `entry` then is 422).
- **Seed.** `"seed"` gives the model that makes the suggestion (text, image or, for a voice, text) that seed, if it takes one; it's 400 for a model that doesn't. Without it, such a model gets a new seed. The response's `seed` is the one used: sent again with the same form, it makes the same suggestion.
- **Voices.** The text model chooses a voice from those the speech model offers (see Voices), from the whole draft. The draft's characters can carry the `voice` chosen so far, and the draft its `narrator_voice`, so that it picks one that sounds different from the others. The reply is the voice's ID. One that isn't offered is 409, and a speech model with no voices is 400.
- **What the model sees.** A text field is suggested by the text model from the whole draft, including the field's current value, which it improves if there is one, and the draft's `documents` (`{"name", "text"}`, with the same limits as a project's). Props in the draft carry `must_match`. An image is drawn from only its entry's name and description and the project's style, with the reference image step's prompt and aspect ratio; for an extra image, `"image_label"` says what it shows. It needs a name or a description, and isn't made for a must-match prop (400 otherwise).
- **Audio.** A track's audio is made from its `name` and `description`, `seconds` long: music by the music model, and a sound effect or ambience by the sound model (ambience made to loop). It needs a name or description and a length, and the length can't be over the model's `max_seconds` (400 otherwise). Draft tracks carry their `kind`, `seconds` and `owner` (an entry of the draft, as `{"kind", "index"}`, which must exist). A file the model makes that isn't audio is 409.
- **Models.** Without `project_id`, the models the draft chose so far, in `"models"` (by type, as when creating a project), and the catalog's default model for the other types. With `project_id`, the models that project chose for its script, reference image, voice, music, sound effect and ambience steps; `models` is then refused (422).
- **Response.** `{"field", "text", "image_base64", "voice", "audio_base64", "audio_extension", "duration_seconds"}`: the text for a text field (a voice's ID for `voice`, with `voice` as `{"id", "name", "description", "sample_url"}`, so it can be shown without listing every voice), the image file, base64-encoded, as the image model made it (usually PNG), or the audio file, base64-encoded, with its format (the extension to save it with, such as `.mp3`) and length. An empty reply from the model is 409.
- **Run in the request.** The model is called while the request waits, not as a job. Nothing is saved (the user decides whether to use the suggestion), so it doesn't wait behind the project's jobs and works while one runs. An image or audio can take a while.

## Editing while a job runs

While one of a project's jobs is running, requests that change the project or any of its scenes get **409** ("project is busy"). Otherwise the job's save would fail, and its output would be lost. (Jobs don't get in each other's way: a run saves only the output it made, and the script step, which changes more, runs alone.) Reading, queuing more jobs and cancelling still work. Edits are allowed while jobs are only queued, because a job reads the project when it starts.

## Orphaned media

A worker that's killed mid-run can leave media files that no take points to. `GET /media/orphans` lists them and `DELETE /media/orphans` deletes them, with the folders they leave empty. Both skip files newer than `min_age_hours` (default 1), since a run writes its file just before saving the take that points to it.

## Errors

Errors are returned as `{"detail": "..."}`.

| Status | Meaning |
|---|---|
| 400 | Invalid request for the project's state: a duplicate ID, a model of the wrong type, a shot that doesn't exist, a script take that has no file |
| 401 | Not logged in, the session expired, or a wrong username or password |
| 403 | The user still has to change their generated password |
| 404 | No such project, scene, character, take, model or job |
| 409 | The project is busy, a step isn't ready (missing script, voice, dependency or marked speaker), someone else saved first, or the job already finished |
| 422 | The request body or parameters don't match the schema (also unknown fields) |
