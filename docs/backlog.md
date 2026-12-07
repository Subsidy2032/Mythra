# Backlog

Work deliberately left out of the first version of the scene production pipeline (`server/production/`).

## Next

## For commercials

What making commercials needs after Next, most important first. A commercial is usually a single scene, so most of this is about the finished file rather than the story.

### Exact running time
Broadcast and pre-roll slots are exactly 6, 15, 30 or 60 seconds, and a spot that runs over doesn't fit its slot. A scene's `target_seconds` (`server/production/models.py`) is only a hint in the script's prompt: clips are rounded up to lengths the video model makes, and assembly joins them as they are, so a "30 s" scene can come out at 33 s. The editor's trims can bring it to length by hand (the scene's header shows the trimmed length). A scene could have a required length that assembly fits the cut to by itself (trimming shots without lines first), with the script told to plan for it. The scene's timeline (`scene_timeline` in `server/production/timing.py`) already counts dissolves and black, so fitting would work from it. Related:
- **Clip lengths as a range.** `clip_seconds` lists whole seconds, made for models with fixed lengths (Veo's 4, 6 and 8). Gemini Omni Flash makes any length from 3 to 10 seconds, fractions included, so its catalog entry lists 3 to 10, and a shot planned at 4.5 s, or a 4.2 s voice line, gets a 5 s clip. A `min_seconds`/`max_seconds` range on `Model`, for models that take any length, would let each clip match its plan and its line exactly (`clip_seconds` in `server/production/timing.py`), and the script prompt could say so.
- **Fitting tracks to the scene.** Assembly loops ambience and fades out music that runs past the scene's end, but music shorter than the scene stops early. The script could be told to pace the scene to the track, or music could end on a cadence rather than a fade. In a commercial the music should end on the spot's last frame.

### Several formats from one project
A campaign usually delivers the same spot in 16:9, 9:16 and 1:1, and often 6 s and 15 s cutdowns of a 30 s spot. A project has one `aspect_ratio`, so each version is a new project made from scratch, whose takes drift from the original's. Versions of a scene that share its script and chosen takes but have their own aspect ratio (keyframes and videos made again, reframed for it) or length (some of its shots) would keep them consistent. Matching clip formats (in Later) would give each version a target resolution as well.

### Export for an editing program
Agencies usually finish a spot in an editing program (Premiere, Resolve, Avid, Final Cut): an editor trims and retimes it, sets the mix, adds what the client asked for and makes the deliverables. The scene's MP4 is flat, so all an editor can do with it is cut it up. The scene could also be downloaded as a timeline with its media: each shot's chosen clip (the lip-synced one where there is one), each line and effect, the ambience, the music, the captions, and a timeline file that places them as assembly does, with its cuts, dissolves, fades and levels. Assembly's plan (`plan` in `server/production/steps/assembly_step.py`) already holds all of that, so the export can be made from it. OpenTimelineIO is the likely format, since its adapters write FCPXML, EDL and others; an EDL by itself carries one picture track and no levels. For teams with an editor, an export also covers what Mythra can't do yet (an exact running time worked out by itself, levels that change over time, Burned-in captions). Details:
- **What stays with the editor.** Assembly ducks the music under lines and meets the loudness standard while mixing. The export could write the ducking as volume keyframes on the music track; loudness is left to the editor's final mix.
- **Handles.** Editors expect frames past each cut to trim into. A shot trimmed in the editor has them (what's cut off its clip), so the export should carry each whole clip with its in and out points; an untrimmed shot plays its whole clip and has none.

### Music good enough for clients
The music often carries a commercial.
- **Eleven Music for clients.** ElevenLabs' Eleven Music (`music_v2_5`) has a client, alongside the local ACE-Step model. Still to check: how it sounds next to a licensed track, and its terms (https://elevenlabs.io/music-terms), whose self-serve plans exclude film, TV, radio and studio games, so a broadcast spot would need Enterprise. It always makes instrumental music, and can't make a variation on a project track from the track's audio (its reference has to be an earlier ElevenLabs song), only from its description.
- **Where a track came from.** Nothing records whether a track was uploaded or generated, or with which model, prompt and seed. That matters for licensing (an agency needs to know whether it may air a track) and for making a similar one again.

### Burned-in captions
A scene's captions are a track inside its MP4 and separate VTT and SRT downloads, which players and platforms can turn on. Social feeds autoplay without sound and often without captions, so spots made for them usually have the captions drawn into the picture. PyAV's FFmpeg has no filter that draws text (`subtitles`, `drawtext`), so assembly would draw them itself: Pillow in the main dependencies (it's only in the local extras), a bundled font, line layout within the picture's safe area for each aspect ratio, and a second deliverable next to the one the scene page plays (which shows the captions from their file, and would show them twice). Related: the SRT download keeps the WebVTT's overlapping cues (the ambience and music captions under the first line), which some platforms may refuse; it could merge them as the MP4's track does (`plain_segments` in `server/production/captions.py`).

### Typed text on end cards
A scene can end on a card: one of the project's graphics (a logo, or a whole card made elsewhere), drawn over the end of its picture and held after it over a background colour (`EndCard` in `server/production/models.py`, drawn in `server/production/assembly.py`). Commercials also put a tagline and legal lines on the card, which today have to be part of the uploaded image. Typed lines drawn by assembly would need what Burned-in captions needs (Pillow in the main dependencies, a bundled font, line layout within the safe area), so the two should share it. What else is left:
- **A card for every scene.** A card is set per scene. A project-wide default (which a scene could opt out of), or copying a card to other scenes, would save setting it on each cutdown.
- **The whole film's end card**, once A whole film exists: one at the end of the joined scenes rather than on each.
- **Logos over the whole spot.** A graphic over the whole scene (a bug in a corner, a "sponsored" label) rather than only its end.

### Mix levels per scene
Every sound has a level in the editor, over the mix's fixed ones (constants in `assembly_step.py`), and music always drops 10 dB under lines (`DUCK_DB` in `assembly.py`). Commercials are often music-forward, with voice-over or no dialogue at all. Left: how far the music ducks, or whether it does, per scene; one level for all of a scene's lines or effects, rather than each one's; and the script choosing a starting mix ("music up front").

### Lip sync only where a mouth is seen
The lip sync step runs on every dialogue shot unless the user turns it off for the shot (`server/production/steps/lipsync_step.py` skips narration by itself). Many dialogue shots don't show the speaker's mouth: a wide shot, an over-the-shoulder shot from behind the speaker, a speaker turned away or off screen (a voice from the next room, a phone call), a face behind a helmet or mask, or a speaker with no mouth to move (a robot, an animal). Commercials add product shots and cutaways under a line. Lip syncing those costs money and can leave artifacts on whatever face is in the frame. The user can turn lip sync off for a shot (its `needed` setting, "Needs lip sync" in the take panel), and the shot then uses its video as it is. It's still up to them to notice: the script could say per shot whether the speaker's mouth is visible (the script step knows the framing it wrote) and turn it off from the start, and later a model could check the finished video for a visible speaking face.

### Finding the speaker by itself
The user marks the speaker's face on each dialogue shot's keyframe (`LipSyncStep.needs`), even when only one face is in it. Two ways to do without it: send sync.so the speaker's face cropped from their bible image as `face_image` in `active_speaker_detection` (128x128 WebP; its docs say little about how well it follows it, so try it first), or find the faces in the keyframe and ask the text model which is the speaker, given their reference image, and mark that one. Either way the user's mark stays as an override, and a shot with one face could be marked without asking.

### Cost limits
Every call's cost is recorded and scenes have expected costs (Costs in `docs/api.md`), and "Run scene" says what the run will cost, but nothing limits spending: a script with 40 shots queues 40 videos, and ▶ on a step or "Make another take" queue paid work without asking. Add limits such as a maximum number of shots per scene, a spending cap per job (charges would need the job's ID) or per project, and a warning when a scene goes well past its expected cost.

## Later

### Failures
What a failure tells the person, and what the log gets, are sorted out (`server/clients/errors.py`, `server/production/failures.py`, and Errors in `docs/api.md`). Left:
- **Trying again by itself.** A `busy` provider (a rate limit, a 503, a timeout) fails the step at once; a retry or two with a wait, before failing, would save most of them. Paid calls need care: only where the provider says nothing was made.
- **Whether it was charged.** The costs ledger knows when a failed call cost nothing; the message could say "You weren't charged".
- **Telling whoever runs Mythra.** `setup` and `invalid` failures are logged as errors with a `ref`, but nothing alerts anyone: an account out of credits is found when someone reads the log.
- **The details for an admin.** Only the log has what the provider said. The admin account could see it beside the message, by its `ref`.
- **More of each provider's codes.** The kinds go by the HTTP status where a provider's own codes aren't known: sync.so's aren't, a Gemini video's safety block comes back as the model's text, and Claude's out-of-credits as a 400 recognized by its wording.

### Editing
A scene's `editing` (`server/production/models.py`) holds how it's put together, set by hand in the editor (`docs/client.md`): transitions, trims of each shot, every sound's level, and where the music and the ambience play; lines and effects are moved there too, in the script. Edits only re-run the subtitles and assembly, never the steps that call models (but for a lip-synced line that moves). Left:
- **Lines across a cut.** A line stays inside its shot, so it can't start over the shot before (a J-cut) or run on over the next (an L-cut); see Timing a line against its video.
- **A line's length.** An effect can be shortened from either end and faded out, but a line plays its whole file: a breath before it, or a trailing silence that holds the shot's clip longer than it needs, can't be cut off.
- **Levels that change.** A level is one value for the whole sound: the music can't swell at the end, or drop for a moment, other than under lines.
- **More than one piece of music.** A scene has one music take and one ambience; a spot that changes music halfway needs two scenes.
- **Beds that follow the shots.** The music's and ambience's times are seconds from the scene's start, so trimming a shot afterwards doesn't move them ("the music goes out as shot 4 starts").
- **Snapping.** A dragged block doesn't catch on the playhead, a cut or another block's edge.
- **Speed.** A clip can't be slowed down or sped up to fit.
- **A preview at the finished loudness.** The editor's preview isn't brought to the project's loudness standard, so it's quieter or louder than the scene that's made.
- **Where the captions appear.** The editor shows where the end card is and how it looks, but not the captions over the picture.
- **A fit that's worked out.** Fitting an exact running time by itself (see Exact running time), and exporting the cut to an editing program for an editor to finish (see Export for an editing program).

### More from assembly
The assembly step puts a scene together as one MP4, with its captions, mixed to the project's loudness and with its transitions. Also left:
- **A whole film.** Joining a project's scenes in order into one video, with a fade between scenes.
- **Video models' own sound.** Assembly uses only the clips' pictures; once "Native video audio" exists, it should mix in a clip's own sound when the project chooses it.

### Matching clip formats
Different video models produce different resolutions and frame rates. Assembly copes (it scales every clip to fit the largest and letterboxes it, at the fastest clip's frame rate), but a small clip scaled up looks soft and a slow one plays in steps next to a smooth one. Record resolution and frame rate in the model catalog, and give projects a target format that the video step checks, as it already does for aspect ratios.

### Faster status for long projects
Every status check builds each step's request, and the script's request loads every earlier scene in full (with all their slots and takes) just to read one summary each. With many scenes that's a lot of database reads. Store each scene's script summary on the scene (updated when its script take changes) so earlier scenes don't have to be loaded.

### Characters that change over the story
A costume change, an injury or aging can already be an extra image of the character ("torn coat, bandaged arm"), which the script can choose for a shot instead of the main image (see Several reference images per entry). What's left for it to work as a look:
- **The text contradicts the image.** A shot's prompt always describes the character with its one description (`describe_keyframe` and `describe_video` in `server/production/steps/shot_prompt.py`), so a shot that chose the aged image still says "in her thirties, red coat". A look could carry a description that replaces the character's, or adds to it, in the shots that choose it.
- **A generated look may not be the same person.** An extra image is generated from text only (the description plus "Showing: <label>", in `reference_request`), not from the main image, so "aged 70" can come out with another face, and "torn grey coat" is asked for together with a description that says red coat. Generating it with the main image as a reference, on models that take one, would keep the face.
- **Nothing keeps a look from scene to scene.** The script chooses images per shot, and its prompt presents extra images as views ("a side view for a profile shot"). That the injury lasts from scene 5 on is left to the model reading the story so far. The prompt could say extra images may be states that persist, scene summaries could record which look each character ended in, or a scene could set a character's look for all its shots.
- **Voices** (aging can change one, see Character voices) and **the library** (see Library of characters and locations) would need looks too.

### Character voices
The project form (new or edited) chooses each character's and the narrator's voice from the speech model's voices (or the AI suggests one), or clones it from an uploaded recording, and stores its ID for that platform. What's still missing:
- **Voices lost when the form's speech model changes.** Choosing another speech model in the new project form clears the voices chosen when the new model is on another platform, since voice IDs belong to a platform. It also drops uploaded recordings when the new model can't clone voices. The user has to choose them again without being told why. The form could say which voices were cleared, offer the closest voice of the new model (a suggestion from the old voice's name and description), and keep a recording, flagged until a model that clones is chosen, instead of dropping it.
- **Cloning again on another platform.** A cloned voice's ID only works on the platform it was made on. The recording is kept with the speaker, so switching the speech model could clone it again on the new platform (or the voice step could, the first time it needs it).
- **Cloned voices left on the provider.** Replacing a recording, or a save that fails after cloning, leaves the old voice on the provider's account, where it may count against a voice limit. Track the voices made and delete the ones no longer used.
- **Voice description.** A description on the character that doesn't depend on any provider ("low and gravelly, sixties, Scottish"). When a project moves to a speech model on another platform, the stored IDs mean nothing there, and the description lets a voice be picked again, by hand or by a suggestion.
- **Characters the script adds** (`new_characters`) have no voice, so on a platform without a default voice their lines fail. The script step could describe the voice and the closest listed voice could be picked automatically, or the scene could wait until one is chosen.
- **Designed voices.** Some providers (ElevenLabs) can create a voice from a description. The new voice lives on the provider's account, so making it is a run with takes that can be redone, and the resulting ID is what gets stored.
- **Delivery.** A line is spoken the same way whatever is happening in the scene. The script could give each line a delivery note (whispered, angry, out of breath), passed to speech models that take instructions or style settings (a catalog capability).
- **Looks and the library.** Aging (see Characters that change over the story) can change a voice too, so a look might carry its own voice. Library entries already plan to carry voices for each platform, and they should carry the description too.

### Native video audio
Some video models generate sound along with the picture. Offer it as an alternative to the separate sound effect and ambience steps: a capability on video models, and a choice per project. Native audio can't be edited or redone separately and may contain unwanted speech, so the separate steps stay the default.

### Timing a line against its video
A shot's `line_start_seconds` says when its line starts, but it's chosen before the video exists, and video models don't take timings, so the action may not land where the script planned. The user can move the line once they see the video, by dragging it in the shot's editor against the picture, which has only as much room as the clip. Related:
- **Lip sync that leaves the rest of the shot alone.** The lip sync model gets the voice with silence before and after it and works on the whole clip, so the seconds nobody speaks are billed too. A real sync-3 call on 2026-11-08 (a 3 s shot, its line 0.49 s in) left a mouth on a bottle looking as it was until about 0.1 s before the line, so this is about cost rather than damage. sync.so's `segments` can leave parts of a video untouched and unbilled (`lipsync: false`). Try it on a real call first: its docs don't say whether `active_speaker_detection`'s first frame is the video's or the segment's, or whether every model takes it.
- **Lines across a cut.** A line belongs to one shot and has to fit inside it, so a line can't start over the shot before (a J-cut) or run on over the next (an L-cut), though editors often cut that way, and a dissolve can't overlap the line of the shot it leaves.
- **A clip of another length.** The editor refuses a line moved to where its shot's clip would have to be longer or shorter, since that makes the video again; only the script editor moves it there.

### Sync effects to the finished video
Sound effect times come from the script, written before any video exists, so they're estimates: a door may slam on screen at 2.8 s while its effect starts at 2.0 s. Fixing a time doesn't regenerate the effect: it's dragged against the picture in the editor, which saves it in the script. Later, times could be suggested from the finished video (for example by a model that watches the clip).

### Visual continuity between shots
Use the last frame of a shot's video as the first frame of the next shot, so consecutive shots flow into each other. The script already writes each shot's `first_frame` to carry on from the end of the shot before, but its keyframe is still drawn from that text, so it only comes close.

### Keep later scenes in sync with earlier ones
A scene's script is written using the summaries of earlier scenes, but changing an earlier scene doesn't mark later scripts as stale yet.

### Remaking outputs with a new model
Choosing another model for a step doesn't make its outputs stale unless the new model would get another request (`plan_hash` in `server/production/context.py`), so outputs made by the old model stay in use. Each take says which model made it, but nothing gathers them: the page could offer to remake a step's outputs that another model made, with its new one.

### Reordering scenes
Scenes are ordered by their number, which never changes, so the story order can't be changed. (People see a scene's place, not its number, so a deleted scene leaves no gap: see `GET /projects/{id}/numbering`.) Give scenes a separate position that can be changed, keeping the number as a fixed ID so media files don't have to move. A script's "story so far" should follow the new order, and reordering should mark scripts that relied on the old order as stale.

### Server messages that number by place
The client numbers scenes, shots and sound effects by their places, and so do the script's own checks and its "story so far", but the server's other messages still name them by scene number and ID: `Target.describe()` ("scene 3 shot_06"), which job errors and the reasons a job waits use, and the editor's and timing's checks in `server/production/timing.py` ("shot_06's clip is 4s…", "sfx_08 starts at 6s…"), so a message can say "shot_06" for what the page calls Shot 2. They'd need the scene's place and its script (`Pipeline.numbering`, or the context's script) wherever a message is written, and their tests' expected text rewritten.

### Trash for deletions
Deleting a project or scene is permanent, including generated media that was paid for. Move deleted projects and scenes to a trash first, restorable for a grace period (for example 30 days), and purge them, rows and media files together, after that.

### Saving the project form as you go
The project form (new and edit) keeps everything in React state (`useState` in `client/src/app/(app)/projects/_form/project-form.tsx`) until "Create" or "Save", so a refresh, a closed tab or a click away loses it all, with no warning. That includes what was paid for: suggestions come back as base64 files (`image_base64`, `audio_base64` on `Suggestion` in `client/src/lib/api.ts`) that the server doesn't keep, so suggested images, music and voices are lost along with the typing and uploads, and making them again costs as much again. Details:
- **A warning first.** A `beforeunload` prompt while the form has unsaved changes is cheap and catches most accidents; it doesn't help when the browser or the machine crashes.
- **Where a draft lives.** In the browser, uploads and suggestions are too large for local storage (images alone can reach 50 MB, `MAX_TOTAL_IMAGE_BYTES`), so IndexedDB. On the server, a draft would survive another browser or device, and its ID is what What making a project cost (in More for costs) needs to move the draft's charges to the project when it's created; suggestions made for it could be kept as its files rather than sent back only once.
- **Restoring.** Opening `/projects/new` with a draft offers to carry on or start over; the edit page offers the unsaved changes over the saved project, and says so when the project changed since (another tab, or a script that added characters). Several drafts at once, and when an unused one is thrown away, are still to be decided.
- **Saving an edit by itself** rather than keeping a draft of it: saving the project whole while one of its jobs runs gets 409 (see Editing during long runs), so an edit saved every few seconds would fail often, and each save can put outputs out of date before the user has finished. A draft that "Save" applies avoids both.
- **Restored selects.** Restoring the form's own state would also fix the model select that shows a choice the form doesn't use after a refresh (in Found while building).

### More for costs
Each call's cost is recorded in the charges table and priced from `server/model_prices.toml`; expected costs come from how many takes a user usually makes of each step's outputs (`server/costs/`). What's left:
- **Kling packages.** With a resource package, Kling's units are worth the package's price over its units, given in the file. `GET /account/costs` lists the account's packages with their units (`total_quantity`, `remaining_quantity`), not their price, so a client could read the allowance itself, priced by package name as ElevenLabs' plans are.
- **Checking against sync.so's own costs.** sync.so has an estimate endpoint (`POST /v2/generations/estimate`, from a duration and frame rate) and the recorded cost of each generation (`GET /v2/generate/{id}/costs`, which can be pending for a while). Comparing them with ours would catch a rate gone out of date, and a credit-billed account's.
- **Claude's fallback.** A refused Opus request answered by Anthropic's fallback model is priced at Opus's rates; the response's `usage.iterations` has each hop's model and tokens.
- **Rates that change with the request.** Haiku costs more for prompts over 100K tokens, and Kling and Gemini more at 1080p; the file only prices what the clients ask for now. Prompt caching (see Real provider clients) would need cache write and read rates; until then a call that reports cache tokens has no price.
- **ElevenLabs overage.** Credits past the plan's allowance are billed at a rate per thousand; they're priced as the plan's own.
- **Estimating a scene before its script.** Only the script is estimated until the shots exist; the target length and what earlier scenes cost could give a rough figure.
- **Prices where models are chosen.** The model chooser could show each model's rate ("$0.157 a second") or what a scene would cost with it.
- **Repricing.** Calls recorded without a price (their model wasn't priced yet) could be priced once it is, from their usage.
- **Cloning.** Voice cloning calls the client directly, not through `LoggedClient`, so it isn't recorded; no real client clones yet.
- **Finer averages.** Takes per output are per step, over all of a user's history and models. Users may redo free local takes more freely than paid ones, and get better over time: averages by model, or by free against paid, or over recent takes, would estimate closer.
- **A page with your usage**: takes per output by step, and spending across projects.
- **What making a project cost.** A project's spent should include every generation made for it, used or not. Suggestions for a saved project count (as `other` in `GET /projects/{id}/costs`), but those made on `/projects/new` are recorded with no project, since it doesn't exist yet (`project_id=request.project_id` in `server/production/pipeline.py`), and voice samples never have one (`project_id=None`), even on a saved project's edit page. So everything paid for while creating a project (text, images, music, voice samples) is left out of its total. The form could send a draft ID with each call, and creating the project could move the draft's charges to it; a voice sample could take the project's ID when there is one. A draft that's never saved stays in the user's history only.
- **Spending on the project form.** The form shows what each suggestion cost, but not what's been spent on the project or draft in all, so it's hard to tell what setting up a project has cost so far. A running total on the form page (new and edit), counting what the item above adds, would show it as it grows.

### Editing during long runs
Jobs (`server/production/jobs.py`) run side by side, each saving only the output it made (`ProjectStore.save_slot`), but the API refuses edits to a project while one of its jobs runs (409): an edit saves the project or scene whole, which would undo a job's take, and the job's next save would fail with `ConcurrentEditError`. What's left:
- Editing scene 2 or the bible while scene 1 renders a long video isn't possible. To allow it, edits could save only what they change, as runs do, with the script step (which adds characters and locations to the project) still running alone.
- The API checks that the project is idle and then saves, in separate transactions, so a worker can start a job in between. That job's save then fails. Closing it needs the check and the edit's save in one transaction, or a per-project lock that both edits and claims take.
- Code that calls `Pipeline` directly (not through the API) isn't checked at all.

### Concurrency limits
Jobs run side by side as far as each model's limit allows (`server/model_limits.toml`, `server/production/worker.py`). What's left:
- **A waiting exclusive step can wait long.** The script step starts only once nothing else in its project is being made, but new targets keep starting meanwhile, so it can wait for a whole scene run elsewhere in the project (as long as before, when jobs ran one at a time). Reserving its place, so nothing new in the project starts once it's waiting, would let it go next.
- **A 429 still fails the step.** Limits per minute and day count only what this server starts, by the numbers in the file, so a provider can still refuse a request: for tokens per minute (Anthropic), for a key other apps use too, or after a suggestion the API made. A client could raise a `RateLimitedError` with the provider's `retry-after`, and the worker release the generation and start the target again after that long, a few times at most, instead of failing it.
- **OpenAI's and Google's limits aren't filled in.** OpenAI's model pages (images per minute by tier) couldn't be checked, and Google's documentation gives no numbers for video models (AI Studio shows a project's own), so their models run one at a time until a deployment sets its limits.
- **Limits apply to jobs only.** Suggestions, voice samples and voice cloning call models from the API directly and don't count, not even toward limits per minute or day. Recording a use for each, without making them wait, would keep the counts true.

### Object storage for media
Media files live on the server's disk (`MYTHRA_MEDIA_DIR`). Moving them to S3-compatible storage would let several servers share them; takes already store relative keys, so only `MediaStore` (`server/production/media.py`) needs a new implementation.

### More users
Every API route needs a logged-in user (`docs/api.md`), but the only user is `mythra`, and every user can see and change every project. Add signing up or inviting users, a way to log out from the client, and, once there are several users, who owns which project. The API speaks plain HTTP and only listens on localhost; serve it through Caddy before using it from other machines.

### Global settings
A settings page in the client for what applies to every project, starting with:
- **Default models.** New projects take the catalog's default model for each type (text, image, video, speech, music, sound, lipsync). `ProjectStore.set_default_model` already changes one, but no API route exposes it. Add routes to read and change the defaults, and a page that offers only models that can run (`GET /models`). Changing a default shouldn't change existing projects, which keep their own choices.
- **API keys.** Provider keys (such as `GEMINI_API_KEY`, named by each platform's clients with `api_key_env`) are read from the environment or `.env`; in Docker Compose they reach the containers as environment variables when the API and workers start. Setting them from the client means storing them in the database, encrypted with a key that stays outside it. They should be write-only (shown masked, such as the last 4 characters, never sent back in full), and workers should pick up a change without restarting. A "test key" button that makes a cheap call to the provider would catch typos early.

Once there are several users (see More users), only admins should be able to change these.

### More for workflows
Projects run a workflow from a file (`server/workflows/`, `docs/workflows.md`): which steps run, which step makes each kind of sound (on its own or with the video), what the script writes, what a project and a scene are called, and options a project picks. What's left:
- **Several lines in one clip.** A shot has one spoken line, so a single-clip workflow (`clip.toml`) has at most one, and a long shot with a conversation has to be split. Lines could be a list per shot, each with its speaker and start, voiced and lip-synced (or spoken by the video) one by one.
- **Shot-less scenes.** A scene made as one video from its script, with no shots, keyframes or cuts, would be a new step that makes the scene's picture (`PICTURE`) and a script shape without shots. The client's pages and the editor assume shots, so they'd need a way to show a scene that has none. A one-shot scene covers most of it for now.
- **Default models per workflow.** A workflow that has the video speak its lines wants a video model that takes voices (Kling 4.0), and one that makes sound with the picture one with `supports_sound`. A workflow could name the models new projects of it start with.
- **What a change puts out of date.** Changing a project's workflow or its options keeps every take, and puts out of date what's now made differently. The form could say how many outputs that is first, as changing a take does (`GET .../dependents`).
- **Project tracks in sound made with the picture.** A video model can't play one of the project's tracks, so a sound the script gives a track is described from it instead. The track could be mixed in as it is, over the clip's own sound.
- **Cloning a voice for a video model.** Kling's custom voices are made from a recording at a URL (`POST /v1/general/custom-voices`, `voice_url`), which Mythra can't serve publicly, so the Kling video client lists voices (presets and the account's custom ones) but doesn't clone. If the field takes the recording inline, as Kling's image fields take base64, `VoiceCloning` would make cloned voices work for lines the video speaks.
- **Checking the Kling voice request.** The voice items (`{"type": "voice", "voice_id", "id"}`) and the prompt naming a voice (`Mara says using @voice_1: "..."`) follow Kling's documentation, but haven't been tried in a real call yet.

### Library of characters and locations
Characters and locations only exist inside a project (their rows and reference image takes are keyed by the project), so a recurring actor or a set used in several films is created again each time. Add a library that isn't tied to any project: entries with a name, description, reference image and (for characters) voices per platform. Projects add entries from it, and a project's character or location can be saved to it.
- **Copy, not link.** Adding an entry copies it, image file included, into the project. Editing the library then doesn't silently change projects whose scripts and shots were made from the old version, and deleting a library entry doesn't break them. The copy can remember which entry it came from, to offer updating it later.
- **ID clashes.** An entry whose ID the project already uses (two "Mara"s) needs a new name or ID when it's added.
- **New project form.** `/projects/new` could pick entries from the library, besides typing new ones.
- **Script step.** It adds characters and locations the script introduces (`new_characters`, `new_locations`). It could be told about library entries, so it reuses one rather than inventing a near-duplicate.
- **Looks.** If characters get several looks (see Characters that change over the story), library entries should carry them too.
- **Ownership.** With several users (see More users): whose library it is, and whether entries can be shared.

### More from a project's own audio
A project's tracks are music, sound effects or ambience, uploaded or generated in the new project form, and can belong to a character, location or prop. Scripts reuse them as a scene's music or ambience or as a shot's effect, and can ask for music that's a variation on a track. Next steps:
- **Takes for a track's audio.** A generated track is a single file, chosen in the form before the project exists. Generating it as a bible asset with takes (like reference images) would let it be redone, compared and kept with its seed.
- **Variations of effects and ambience.** Only music can be a variation on a track. The same creature could make a different sound in each scene (another growl in the same voice), or a place's ambience could change with the weather, given a sound model that takes a reference.
- **Recurring sounds chosen automatically.** The script is told to prefer the tracks of the entries in a scene, but nothing makes it: a scene at the crypt may still describe new ambience. The ambience step could default to the location's own ambience track when the script asks for none.
- **Voice effects.** A character's lines can't be processed the same way in every scene (reverb, pitch, distortion), so an eerie voice has to come from the voice itself. Effects per character, applied after the voice step or at assembly, would keep it consistent.
- **Recorded voice-over.** A narration recording replaces generated speech: it needs a transcript to become the scene's narration lines, and the audio split into those lines.

### Several reference images per entry
Characters, locations and props can have extra reference images besides the main one, each labelled with what it shows ("side view", "open lid"), uploaded or generated from the label. The script chooses which images each shot uses (`shots[].images`), and only those reach its keyframe and video. What's left:
- **A label from the file's name.** Uploading a file for an extra image leaves its "Shows" label empty (`ExtraImageList` in `client/src/app/(app)/projects/_form/project-form.tsx`), though reference photos are often already named for what they show ("from the back.png"). An empty label could be filled from the file's name, without its extension and with `-` and `_` as spaces, leaving one the user already typed alone. The same goes wherever else an extra image is uploaded.
- **Reordering extra images.** They can be added, relabelled and deleted (a shot that chose a deleted one shows the main image), but their order is the order they were added in.
- **Keyframes** whose image model takes more references than a shot chose could get every image of what's in the shot, not only the chosen ones.
- **Choosing without the script.** A shot's images are only chosen when the script is written or edited. Adding an image later doesn't reach existing shots unless their script is edited. A step could match images to shots by their description.
- **Characters the script adds** have only a main image; the script could ask for more (a turnaround).
- **Character looks** are extra images for now; what they still lack is in Characters that change over the story.

### More for changing a take by describing the change
An image's take (a keyframe, or a reference image) can be changed by describing the change: its model gets the take and the words, and makes a new take (`docs/api.md`, Takes). What's left:
- **How well each model keeps the rest.** Without a mask the model draws the whole image again, so other things may shift too. Try it on the real models (Tidewell's "Hillside trail" reference, whose water droplets float over the grass, is the case that asked for it) and say in the panel which keep the rest best.
- **Masks.** Marking the region to change (and sending it as a mask, where a model takes one) would keep the rest of the image exactly.
- **Reference images with the change.** The model gets only the take it changes, so "put Mara's red coat on her" or "make the lamp look like this one" relies on the words alone. The change could also send images chosen from the library (see Library of characters and locations), and until it exists from the project's own characters, locations and props (main or extra images), with the words saying what each one is for. They'd go after the take, up to the model's `max_reference_images`, and be recorded as the new take's inputs besides the take it came from, so a newer take of a chosen image puts it out of date like any other input.
- **The same warning before choosing a take.** The panel says what a changed take puts out of date before it's asked for (`GET .../dependents`); "Use take N" and "Make another take" put the same outputs out of date without saying so.
- **Video later.** The same idea could apply to a video take, with a model that takes a video and instructions, but that's another capability to add to the catalog.

### Seeds
Models with `supports_seed` are given a seed: the output's pinned one, else its entry's (for reference images), else the project's for the model's type, recorded on the take; another take of the same inputs gets a new one (`docs/api.md`, Seeds). The project form sets the types' and entries' seeds, and its suggestions start from them. What's left:
- **Redoing a take with its seed in one step.** The take panel's "Use take N's seed" pins it, and then the output has to be run; one action could do both.
- **Extra images' seeds in the form** are only for their suggestions; saving them as the image's pinned seed would keep them for later takes, as the entry's seed is.
- **Seeds for shots of an entry.** An entry's seed is for its reference images only; a shot's keyframe and video use the project's. A shot with several entries would need a rule for whose seed wins.
- **Suggestions for a saved project** get the project's seeds only because the client sends them; without a seed, the API picks a new one. It could fall back to the project's itself, as runs do.
- **Limits.** The same seed only reproduces a result on the same model and version with the same request, and some providers don't promise even that. It helps keep a look consistent between redos, not between different shots.

### PDF documents
Documents are plain text or Markdown. Briefs often come as PDFs; extracting their text on upload would let them be used as they are (scanned PDFs have no text to extract).

### Agents inside steps
Replace a step's single model call with a tool-using agent where it helps, for example a critic that checks a shot against the script and the bible and asks for a redo (see Evaluating each step's output).

### Evaluating each step's output
Nothing says how good a take is. `check_take` (`server/production/steps/base_step.py`) only refuses a take that can't be used (a script that doesn't validate), and the user judges the rest by eye and ear. Each step could have an evaluator. It would get what the step sent its model (its `Plan`: prompt, params and input files) and the take that came back, and return a score with suggested improvements. A suggestion could be for what the user wrote (a shot's description, a setting), for the step's own prompt (such as `shot_prompt.py`), or for the take itself. Details:
- **Checks that need no model.** Much can be measured: whether a video's length, aspect ratio and frame rate match what was asked for; whether a voice line fits its shot, or starts or ends with long silence; whether a lip-synced clip lags its voice (cross-correlating its sound with the voice file, as was done by hand for Tidewell's shot 4, see Found while building); whether a scene meets the project's loudness standard; whether a script's shots add up to its `target_seconds`. These checks are cheap and give the same answer every time, so they could run on every take.
- **Checks that need a model.** Whether a keyframe shows what its prompt describes and its characters look like their reference images; whether a video follows its prompt and keeps the faces; whether a script fits the brief and the story so far. A judge model that takes images or video would get the plan, the take and a rubric for the step, and return the score with its reasons.
- **MCP.** The checks that need no model could be tools on an MCP server. A judge or an agent (see Agents inside steps) would call the ones it needs, and they could be used outside the pipeline too, for example from Claude Code while working on a step's prompt. Inside the pipeline, plain functions would do. MCP pays off once a model chooses which checks to run.
- **What the score is for.** Shown with each take in the take panel, it would help choose between takes (see Comparing takes in More for the production pages). A suggestion for an image could become the words for changing its take (see More for changing a take by describing the change). A low score could make another take by itself, up to a limit.
- **Open questions.** Judging costs money, so it counts toward Cost estimates and limits, and it's still to be decided whether it runs on every take or only when asked. A score means little until it's compared with takes people have rated, so each judge would need a small set of rated takes to check it against before it's trusted. Changing a judge's rubric or model makes its old scores out of date.

### Changes that need edits in several places
- **The client's copy of the API's types.** `client/src/lib/api.ts` repeats every response the client reads (`Project`, `Track`, `Model`, `Voice`…), so changing an API response means changing it there too, and a mismatch only shows at runtime. FastAPI already publishes an OpenAPI schema the client's types could come from. Don't generate TypeScript from the Python code itself. The production pages added about fifteen more (`SlotStatus`, `Slot`, `Take`, `Job`, `Script`, `StepInfo`…), and `e2e/fake-api.mts` repeats much of the API's behaviour too.
- **Records copied field by field to and from rows.** `server/production/store.py` lists every field of characters, locations, props and tracks when loading them and again when saving them. A new field on `Character` means the model, the table and its migration, both of those lists, the API schema and the client. Loading could validate rows straight into records (`model_validate(row, from_attributes=True)`); the JSON columns (voice samples, extra images) make saving harder.
- **The e2e fake API repeats the pipeline's rules.** `client/e2e/fake-api.mts` decides what's ready, skipped, stale or waiting for the user as the pipeline does, so each new rule is written twice (marking the speaker took 80 lines there). Running the browser tests against the real server on the mock platform, with a test database, would drop that copy, at the cost of slower, heavier runs and of driving the real worker step by step as the fake's `__jobs` routes do now.
- **Tests that produce a scene each do it their own way.** About 30 server tests ran whole scenes with `run_all` (or a worker job), so a new rule about what can run broke all of them. They now go through `run_all_marking_speakers` or `mark_speakers` in `server/tests/conftest.py` where it mattered; one helper for "produce this scene as a user would" used everywhere would keep the next rule to one place.
- **Response wrappers that copy dataclasses.** Statuses and actions go out as the pipeline makes them, but `SceneLengthOut`, `SceneSummaryOut`, `ModelOut` and `VoiceOut` in `server/api/schemas.py` still copy their dataclass field by field (`dataclasses.asdict`), so a new field means both. Those that only copy could go out directly too; `ModelOut` and `VoiceOut` add fields, so they'd need the dataclass to carry them.
- **The seed outside the settings.** A slot's pinned seed (`Slot.seed`, `PUT .../seed`) predates step settings and has its own route, column and control, since it falls back to the entry's and the project's seed. It could become a setting every step with a seedable model has, with the fallback kept in `StepContext.seed`.

### More for the production pages
The project page, the scene's storyboard, the take panel and the script editor (`docs/client.md`) cover running a scene and choosing its takes. Next:
- **Animatic.** Play each shot's keyframe for as long as its voice lasts, with the voice and music under it, to check the timing before paying for videos. Assembly only runs once every video is made, so this is still the cheap way to check a scene first.
- **Suggestions in the script editor**, as in the project form: "Suggest" for a shot's visual or line, or a whole new shot, from the scene so far.
- **Comparing takes** side by side, rather than one at a time in the take panel.
- **The edit page while a job runs.** Saving the project form while one of its jobs runs gets 409 ("project is busy"); the jobs bar that says so is only on the project and scene pages. The edit page could show it too, through a layout for every `/projects/{id}` page.
- **Characters the script editor can't add.** It only offers what's in the bible; adding someone new means saving the script, adding them in the project form, and coming back.
- **One seed control.** The take panel pins a slot's seed (`SeedPin` in `take-drawer.tsx`), and the project form's suggestions take one (`SeedInput` in `_form/suggestions.tsx`): two controls for the same kind of value.

## Pipeline

Work that never really ends: new models and providers keep coming, and local models keep getting lighter, so these stay open rather than being done.

### Real provider clients
Google's and Kling's video (Gemini Omni Flash and Kling 4.0), Anthropic's text (Claude Opus 5.5 and Claude Haiku 5.5), OpenAI's images (GPT Image 2.5 Sunburst and Flare), ElevenLabs' speech (Eleven v4, without voice cloning), music (Eleven Music v2.5) and sound effects (v3) and sync.so's lip sync (sync-3, lipsync-2-pro and lipsync-2) have clients and verified capabilities. Write clients for other real platforms (text, speech, music, sound), each listing its models and their capabilities (`clip_seconds`, `max_reference_images`, `supports_first_frame`, `aspect_ratios`, `max_seconds`) from the provider's documentation in `MODELS` (see "Add a client" in `docs/model-catalog.md`). The other unverified models the first migrations seeded (OpenAI's text models and GPT Image 2, which GPT Image 2.5 replaces, the other ElevenLabs models, Gemini text, Claude Fable 5.1 and Claude Sonnet 5.5) are retired, since no client lists them; a client listing one brings it back. The Claude client sends each request as one user message, so nothing is cached between a project's script requests, though their project documents and bible repeat; putting those first, with a cache breakpoint after them, would cut the input cost of every scene after the first. Until a video model has `clip_seconds` and `aspect_ratios`, it can't run, and an image model with `max_reference_images` at 0 gets no references for keyframes. Real speech platforms have no default voice, so characters and the narrator need voices set, and speech clients must list the voices they offer (`Voices.voices()` in `server/clients/voices.py`), with a sample URL where the provider has one. Each platform's key goes in `.env`, under the name its clients give (`api_key_env`). Google's Omni documentation (now at https://aistudio.google.com/docs/omni) says requests to `gemini-omni-1.1-flash` have gone to `gemini-omni-1.2-flash` since 2026-12-03, which makes clips of up to 15 s; the client and catalog still declare 1.1, with its 3 to 10 s.

### Local models' memory
Each process keeps at most one local GPU model loaded and unloads it after 10 minutes unused (`server/clients/local_client/local_models.py`), so a process holds about 19 GB at most. Still, the API and every worker load their own copies: the API making a suggestion while a worker runs a step holds two models. Jobs' generations of local models never overlap (they share the `local-gpu` limit in `server/model_limits.toml`), but the API's suggestions, voice samples and voice cloning call models directly, outside the limits, so one can overlap a job's and run out of VRAM. Running the local models in one shared process that the API and workers call, as Ollama already does for text, would load each model once and run one generation at a time.

### Longer local video clips
LTX-2.5 makes clips of at most 4 s on a 16 GB GPU (`docs/local-models.md`): 5 s ran out of memory in the transformer, whose 4-bit weights stay on the GPU while it runs. Streaming its blocks to the GPU as they're used (diffusers' group offloading), a lower resolution for longer clips, or LTX's own NVFP4 weights for Blackwell GPUs (which diffusers 0.41.0 doesn't load) could allow longer ones, at some cost in speed or quality.

### Lighter and longer local sound
Stable Audio 3 Medium runs sound effects and ambience. Its small sound effect checkpoint (433M, runs on the CPU) would leave the GPU free, but diffusers 0.41.0's `AutoencoderSAME` can't load its autoencoder yet. And without tiled decoding, the model is capped at 120 s (`max_seconds`) to fit 16 GB, although it can make 380 s. Revisit both with a later diffusers.

## Found while building

- **A server test failed once, and which one is unknown.** On 2026-10-20 one full run of `pytest server` had 1 failure in 511 tests, right after the API and worker had been rebuilt and while a large download was running. The output wasn't kept, and the next 16 runs all passed. Tests must never fail by chance, so when it shows up again, keep the output (`-rf`) and make the test deterministic. Suspects are tests whose outcome depends on timing or on the shared test database.
- **Lip-synced clips may lag their voice when it's sent as MP3.** Assembly plays the voice file from the shot's start and only the picture of the lip-synced clip, so the mouth has to match the file. On Tidewell's shot 4, cross-correlating each take's sound with its voice file put all three sync-3 takes made from the MP3 0.17 to 0.19 s late, and one made from a WAV with 0.49 s of silence (`with_silence_before`) only 0.02 s late. That's one voice file, and it measures the clips' sound rather than the mouths, so a mouth's lag is still to be confirmed. If it holds, the fix is to send every voice as WAV (`with_silence_before(audio, 0)`) and remake the lip sync, and sync.so's handling of MP3 might be why.
- **A browser test that failed by chance.** On 2026-11-08, "lip sync is turned off for a shot" (`client/e2e/production.spec.ts`) timed out once waiting for its "Needs lip sync" checkbox, in a full run, and didn't in 12 more. Its cause isn't known yet. (Another test that failed by chance, "running the scene says what it will make", moved its job on before the page had queued it; it now waits for the jobs bar to show the job first, as every test that clicks to queue a job should.)
- **The new project form shows a model it doesn't use after a refresh.** On `/projects/new`, choose a model other than a type's default, then refresh the page: the model's select still shows the one chosen, but the form uses the default. Suggestions, aspect ratios, voices and the created project all get the default, with nothing on screen saying so. The likely cause is the browser restoring the select's value from before the refresh, while the form's state (`initialModels` in `src/lib/project-form.ts`) starts from the defaults and isn't told. The other fields may be affected the same way. Possible fixes: `autoComplete="off"` on the form or its selects so the browser doesn't restore them, or keep the choices somewhere that survives a refresh (the URL, or local storage) and start from them.
- **A job cancelled during its last target ends as `cancelled`** although all its work was done. The worker should only report cancelled when targets were actually left undone.
- **Output file extensions are fixed per step** (`.mp3`, `.png`, `.mp4`), whatever format a provider actually returns.
- **Uploaded takes aren't checked.** The API saves any upload with the step's extension, so a JPEG or a text file uploaded as a reference image is stored and served as `.png`. The client converts images to PNG first, but the API should check the format itself (and convert or refuse).
- **IDs need Latin letters or digits.** Project, character and location IDs are made from their names with only `a-z` and `0-9` kept, so a title or name in another script (Hebrew, for example) can't be used, and "Zoë" becomes `zo`. IDs could be transliterated, or generated, with the name kept separately.
- **Suggesting can't be stopped.** A suggestion is a model call during the request; leaving the page doesn't cancel it, and a slow image model holds the request (and an API thread) until it's done.
- **Creating a project with its bible takes several requests.** The client creates the project, then each character and location, then uploads each image, and deletes the project if any part fails. One API request that creates it all in one transaction would leave nothing half-made even if the client stops midway.
- **The editor lays a scene out twice.** `client/src/lib/timeline.ts` repeats the API's layout (`lay_out`) and bed placement (`bed_time`), so a drag shows at once; the API's is the one that counts, and a change to either has to be made in both. `client/src/lib/timeline.test.ts` and `server/tests/test_editing.py` use the same scene (three 4 s shots) to keep them in step.
- **The editor's preview isn't tested with sound.** The browser tests' fake API serves a moment of silence and a file that isn't a video, so they check the editor's controls and what it saves, not what plays. It was checked by hand on 2026-11-13 with generated clips and tones (the clips followed the timeline and blended over a dissolve); a fake that serves a short real clip and tone would let a test check it.
