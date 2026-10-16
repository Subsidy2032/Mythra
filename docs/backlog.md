# Backlog

Work deliberately left out of the first version of the scene production pipeline (`server/production/`).

## Planned

### Scene assembly
Join a scene's shots into one playable file: each shot's lip-synced clip (or its video, when the shot has no dialogue), its voice line, and the scene's music underneath. Likely done with ffmpeg. The mock clients will need to output real (tiny) media files so assembly can be tested end to end.

### Real provider clients
Write clients for the real platforms in `server/constants/ai_platforms.py`, and fill in each model's capabilities (`clip_seconds`, `max_reference_images`, `supports_first_frame`) from the provider's documentation. Until a video model has `clip_seconds`, its videos can't run. API keys go in `.env` (the settings already read `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and `ELEVENLABS_API_KEY`).

### Interface
An HTTP API or a CLI on top of `Pipeline`. The core library is complete enough to drive one. Since project state moved to PostgreSQL, scripts and other state can no longer be edited by hand on disk, so this is also how editing gets back outside of Python.

### Background runs and cost estimates
Video generation takes minutes and costs money. Steps should be able to run in the background, report progress, and show an estimated cost before running.

### Visual continuity between shots
Use the last frame of a shot's video as the first frame of the next shot, so consecutive shots flow into each other.

### Keep later scenes in sync with earlier ones
A scene's script is written using the summaries of earlier scenes, but changing an earlier scene doesn't mark later scripts as stale yet.

### Concurrency for long runs
Saves are already safe: a save from an outdated copy of a project or scene fails with `ConcurrentEditError` instead of overwriting someone else's changes. What's missing is for long runs: a model call that takes minutes can end in a conflict, and its output is then discarded. Background runs need workers to claim work first (for example, job rows locked with `SELECT … FOR UPDATE SKIP LOCKED`), so two workers never run the same output and finished work is never thrown away.

### Clean up orphaned media files
A media file is written before its take is saved to the database. A failed save removes it, but a crash in between leaves a file that no take points to. A cleanup job should find and delete these.

### Object storage for media
Media files live on the server's disk. Moving them to S3-compatible storage would let several servers share them; takes already store relative keys, so only `MediaStore` (`server/production/media.py`) needs a new implementation.

### Agents inside steps
Replace a step's single model call with a tool-using agent where it helps, for example a critic that checks a shot against the script and the bible and asks for a redo.

## Found while building

- **Uploaded voice takes need their duration typed in.** It should be read from the audio file instead.
- **Output file extensions are fixed per step** (`.mp3`, `.png`, `.mp4`), whatever format a provider actually returns.
