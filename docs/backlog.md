# Backlog

Work deliberately left out of the first version of the scene production pipeline (`server/production/`).

## Next

### Subtitles
The script holds every line and the voice takes hold their timing, so a subtitle file (SRT or WebVTT) per scene is cheap to produce. Useful for reviewing scenes and for accessibility.

## Later

### Scene assembly
Join a scene's shots into one playable file: each shot's lip-synced clip (or its video, when the shot has no dialogue), its voice line, its sound effects at their start times, and the scene's ambience (looped as needed) and music underneath. Likely done with ffmpeg. The mock clients will need to output real (tiny) media files so assembly can be tested end to end.

### Matching clip formats
Different video models produce different resolutions and frame rates, and assembly needs clips that match. Record resolution and frame rate in the model catalog, and give projects a target format that the video step checks, as it already does for aspect ratios.

### Real provider clients
Write clients for the real platforms in the model catalog (including a sound platform, which has no real models in the catalog yet), and fill in each model's capabilities (`clip_seconds`, `max_reference_images`, `supports_first_frame`, `aspect_ratios`, `max_seconds`) from the provider's documentation with a data migration (see `docs/model-catalog.md`). The seeded real models are marked unverified. Until a video model has `clip_seconds` and `aspect_ratios`, it can't run. Real speech platforms have no default voice, so characters and the narrator need voices set. API keys go in `.env` (the settings already read `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `ELEVENLABS_API_KEY`).

### Interface
An HTTP API or a CLI on top of `Pipeline`. The core library is complete enough to drive one. Since project state moved to PostgreSQL, scripts and other state can no longer be edited by hand on disk, so this is also how editing gets back outside of Python.

### Faster status for long projects
Every status check builds each step's request, and the script's request loads every earlier scene in full (with all their slots and takes) just to read one summary each. With many scenes that's a lot of database reads. Store each scene's script summary on the scene (updated when its script take changes) so earlier scenes don't have to be loaded.

### Background runs, cost estimates and limits
Video generation takes minutes and costs money. Steps should be able to run in the background, report progress, and show an estimated cost before running. Nothing limits cost yet either: a script with 40 shots would queue 40 videos. Add limits such as a maximum number of shots per scene and a spending cap per run.

### Characters that change over the story
Each character has one reference image, so a costume change, an injury or aging between scenes can't be shown. Allow several "looks" per character (each with its own reference image), with the script saying which look a character has in a scene.

### Native video audio
Some video models generate sound along with the picture. Offer it as an alternative to the separate sound effect and ambience steps: a capability on video models, and a choice per project. Native audio can't be edited or redone separately and may contain unwanted speech, so the separate steps stay the default.

### Sync effects to the finished video
Sound effect times come from the script, written before any video exists, so they're estimates: a door may slam on screen at 2.8 s while its effect starts at 2.0 s. Fixing a time is a script edit and doesn't regenerate the effect. Later, times could be suggested from the finished video (for example by a model that watches the clip).

### Visual continuity between shots
Use the last frame of a shot's video as the first frame of the next shot, so consecutive shots flow into each other.

### Keep later scenes in sync with earlier ones
A scene's script is written using the summaries of earlier scenes, but changing an earlier scene doesn't mark later scripts as stale yet.

### Reordering scenes
Scenes are ordered by their number, which never changes, so the story order can't be changed and deleting a scene leaves a gap. Give scenes a separate position that can be changed, keeping the number as a fixed ID so media files don't have to move. A script's "story so far" should follow the new order, and reordering should mark scripts that relied on the old order as stale.

### Trash for deletions
Deleting a project or scene is permanent, including generated media that was paid for. Move deleted projects and scenes to a trash first, restorable for a grace period (for example 30 days), and purge them, rows and media files together, after that.

### Concurrency for long runs
Saves are already safe: a save from an outdated copy of a project or scene fails with `ConcurrentEditError` instead of overwriting someone else's changes. What's missing is for long runs: a model call that takes minutes can end in a conflict, and its output is then discarded. Background runs need workers to claim work first (for example, job rows locked with `SELECT … FOR UPDATE SKIP LOCKED`), so two workers never run the same output and finished work is never thrown away.

### Object storage for media
Media files live on the server's disk (`MYTHRA_MEDIA_DIR`). Moving them to S3-compatible storage would let several servers share them; takes already store relative keys, so only `MediaStore` (`server/production/media.py`) needs a new implementation.

### Agents inside steps
Replace a step's single model call with a tool-using agent where it helps, for example a critic that checks a shot against the script and the bible and asks for a redo.

## Found while building

- **Uploaded voice takes need their duration typed in.** It should be read from the audio file instead.
- **Output file extensions are fixed per step** (`.mp3`, `.png`, `.mp4`), whatever format a provider actually returns.
