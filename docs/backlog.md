# Backlog

Work deliberately left out of the first version of the scene production pipeline (`server/production/`).

## Next

### Logging
Nothing is logged yet; the only trace of a run is the error saved on a failed slot. Once real providers run, log every model call (step, target, model, how long it took, whether it failed) and pipeline actions, so problems and slow or expensive calls can be traced.

### Deleting projects and scenes
There's no way to delete a project or a scene, or the media files that belong to them, other than SQL. Add deletes to `Pipeline` that remove the rows and the media together.

### Sound effects and ambience
A scene only has voice and music, so a rainy rooftop is silent apart from dialogue. Add a step for sound effects and background ambience per shot or scene (a new model type and provider), or keep the native audio that some video models generate.

### Subtitles
The script holds every line and the voice takes hold their timing, so a subtitle file (SRT or WebVTT) per scene is cheap to produce. Useful for reviewing scenes and for accessibility.

## Later

### Scene assembly
Join a scene's shots into one playable file: each shot's lip-synced clip (or its video, when the shot has no dialogue), its voice line, and the scene's music underneath. Likely done with ffmpeg. The mock clients will need to output real (tiny) media files so assembly can be tested end to end.

### Matching clip formats
Different video models produce different resolutions and frame rates, and assembly needs clips that match. Record resolution and frame rate in the model catalog, and give projects a target format that the video step checks, as it already does for aspect ratios.

### Real provider clients
Write clients for the real platforms in the model catalog, and fill in each model's capabilities (`clip_seconds`, `max_reference_images`, `supports_first_frame`, `aspect_ratios`) from the provider's documentation with a data migration (see `docs/model-catalog.md`). The seeded real models are marked unverified. Until a video model has `clip_seconds` and `aspect_ratios`, it can't run. Real speech platforms have no default voice, so characters and the narrator need voices set. API keys go in `.env` (the settings already read `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `ELEVENLABS_API_KEY`).

### Interface
An HTTP API or a CLI on top of `Pipeline`. The core library is complete enough to drive one. Since project state moved to PostgreSQL, scripts and other state can no longer be edited by hand on disk, so this is also how editing gets back outside of Python.

### Faster status for long projects
Every status check builds each step's request, and the script's request loads every earlier scene in full (with all their slots and takes) just to read one summary each. With many scenes that's a lot of database reads. Store each scene's script summary on the scene (updated when its script take changes) so earlier scenes don't have to be loaded.

### Background runs, cost estimates and limits
Video generation takes minutes and costs money. Steps should be able to run in the background, report progress, and show an estimated cost before running. Nothing limits cost yet either: a script with 40 shots would queue 40 videos. Add limits such as a maximum number of shots per scene and a spending cap per run.

### Characters that change over the story
Each character has one reference image, so a costume change, an injury or aging between scenes can't be shown. Allow several "looks" per character (each with its own reference image), with the script saying which look a character has in a scene.

### Visual continuity between shots
Use the last frame of a shot's video as the first frame of the next shot, so consecutive shots flow into each other.

### Keep later scenes in sync with earlier ones
A scene's script is written using the summaries of earlier scenes, but changing an earlier scene doesn't mark later scripts as stale yet.

### Concurrency for long runs
Saves are already safe: a save from an outdated copy of a project or scene fails with `ConcurrentEditError` instead of overwriting someone else's changes. What's missing is for long runs: a model call that takes minutes can end in a conflict, and its output is then discarded. Background runs need workers to claim work first (for example, job rows locked with `SELECT … FOR UPDATE SKIP LOCKED`), so two workers never run the same output and finished work is never thrown away.

### Object storage for media
Media files live on the server's disk (`MYTHRA_MEDIA_DIR`). Moving them to S3-compatible storage would let several servers share them; takes already store relative keys, so only `MediaStore` (`server/production/media.py`) needs a new implementation.

### Agents inside steps
Replace a step's single model call with a tool-using agent where it helps, for example a critic that checks a shot against the script and the bible and asks for a redo.

## Found while building

- **Uploaded voice takes need their duration typed in.** It should be read from the audio file instead.
- **Output file extensions are fixed per step** (`.mp3`, `.png`, `.mp4`), whatever format a provider actually returns.
