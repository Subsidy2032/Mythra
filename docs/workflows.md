# Workflows

A workflow is how a kind of project is made. It says:
- which steps run, and in what order;
- which step makes each kind of sound;
- what the script writes;
- what a project and a scene are called;
- which options a project of it can pick.

Each workflow is a tracked TOML file in `server/workflows/`, named by its ID (`film.toml` is `film`). A project names its workflow (`Project.workflow`) and the option it picked for each choice (`Project.workflow_choices`). `server/production/workflow.py` loads the files and resolves a project's workflow from them. Three ship:
- **`film`** is the default, and the workflow projects made before workflows run. With its default options it runs exactly what every project ran before, and its scenes make one story, so it ends with the whole film (`film_subtitles` and `film`, see Steps and sounds).
- **`commercial`** ("Commercial campaign") is a campaign of spots. It offers "Voice-over only", which leaves out lip sync since nothing is said on screen, besides the film's choices of what makes lines, effects and ambience. The product is a prop marked "must match exactly", a jingle is a track, and the closing logo is each spot's end card.
- **`clip`** ("Single clip") makes short clips, each a single shot without cuts. Its lines, music and ambience are made on their own unless it makes its whole soundtrack with the video.

Each offers "Keyframes": "For every shot" (the default), or "Where they help", which sets `script.optional_keyframes` so the script can leave a shot without a keyframe, its video made from its description and reference images (see Scenes in `docs/api.md`). Each runs the end frame step, which makes a still only for shots whose script gives a last frame.

Each offers "Staging" too: "From the script" (the default) leaves out the `set`, `staging` and `plate` steps, and "In 3D" runs them, so each location gets a simple 3D model, each scene is staged at each of its places in it, and each staged shot's keyframe is drawn in layers on a picture of the empty place (see Staging in 3D in `docs/api.md`). The keyframe step draws a shot that way whenever the workflow runs the staging step and the shot is staged; of the steps after it, only the video's changes: a clip that starts from such a keyframe isn't told the script's opening frame.

Adding a workflow means writing a file. Adding a choice means adding a table to a file. A new step is a class in `server/production/steps/` plus a line in the files that use it.

## A workflow file

```toml
name = "Film"
description = "A film told in scenes, each cut together from shots."
# Every step it runs, in the order the scene page offers them.
steps = ["script", "reference_image", "voice", "set", "staging", "plate", "keyframe", "end_frame", "video",
         "lipsync", "sound_effect", "ambience", "music", "subtitles", "assembly", "film_subtitles", "film"]

[names]              # what the client and the API's messages call them, in lowercase
project = "film"
projects = "films"
scene = "scene"
scenes = "scenes"

[sounds]             # the step that makes each kind of sound, or "none"
line = "voice"
effect = "sound_effect"
ambience = "ambience"
music = "music"

[script]             # what the script writes
narration = true     # whether a line can be a narrator's; without, every line is said on screen
dialogue = true      # whether a line can be said on screen; without, every line is a voice-over (no lip sync)
# max_shots = 1      # the most shots a scene can have

[choices.effects]    # an option the project picks; a new project starts with the default
label = "Sound effects"
default = "separate"

[choices.effects.options.separate]
label = "Made on their own"
description = "..."

[choices.effects.options.video]
label = "Made with the video"
description = "..."
sounds.effect = "video"          # an option changes what it sets: sounds.*, script.*
leave_out = ["sound_effect"]     # and can leave steps out
```

Top-level keys (`name`, `description`, `steps`) come before the first table, since in TOML a key after a table header belongs to that table. Every field but `name` and `steps` has a default:
- names default to "project" and "scene";
- sounds default to `none`;
- script rules default to narration, with no limit on shots, and keyframes for every shot;
- choices default to none.

## Steps and sounds

Steps are declared in code, and say how they fit into a workflow (`server/production/steps/base_step.py`):
- **`MAKES`**: the kinds of sound the step can make. Voice makes `line`, sound effect makes `effect`, ambience makes `ambience`, music makes `music`, and video makes all four.
- **`PICTURE`**: the step makes each shot's picture, so any sound it makes is part of the shot's clip. That's the video step. Every workflow has exactly one.
- **`REQUIRES`**: steps that must come before it in any workflow that runs it. Lip sync needs `keyframe` and `video`; the end frame needs `keyframe`; the set needs `script` and `reference_image`, the staging `script` and `set`, and the plate `staging`; the subtitles, which are timed by the clips, and assembly need `script` and `video`; the whole film's captions need `subtitles` and `assembly`, and its video `assembly` and its captions. A step whose output is made from the shots' picture, or from what is, has to say so here even if it doesn't wait for it, as the subtitles don't: a scene run asked to do without the videos leaves out the picture step and each step that requires it, directly or through others (`from_picture` in `server/production/steps/registry.py`; see A run without the videos in `docs/api.md`).
- **`SCOPE`**: what each of its outputs is for: a scene, one of a scene's places (`place`: its staging there), a shot, a sound effect, a bible entry's (`asset`: a reference image, or a location's set), or the project as a whole (`project`). The whole film's two steps are the project's: they're made from every scene, by a job of their own, and a scene's status and runs leave them out. Listing them is how a workflow says its scenes make one story, joined in order as one film; a commercial's spots and a series' clips are separate, so those files don't.
- **`SENDS_REFERENCES`**: the step sends a shot's reference images to its model (keyframe, end frame and video), which it lists with `Step.references`.
- **`FRAME`**: for a still of one of a shot's frames, which: `first` (the keyframe) or `last` (the end frame).
- **`check_workflow(workflow)`**: anything else the step needs. Lip sync, for example, needs lines made on their own.
- **`LineMaker`**: a step that makes lines implements this. Other steps learn how long a line lasts (`line_seconds`) and what to wait for (`line_dependencies`) through the step the workflow names. The voice step reads its take; the video step estimates from the line's words.

Steps never name each other to find a sound. They ask the project's workflow (`ctx.workflow`):

| | |
|---|---|
| `steps`, `uses(name)`, `step(name)` | the steps the project runs; `step` refuses one it doesn't run |
| `picture` | the step that makes the picture |
| `maker(kind)` | the step that makes a kind of sound, or None |
| `made_alone(kind)` | that step when it's an output of its own (not the picture), or None |
| `in_picture(kind)`, `picture_sounds()` | whether a kind is made with the picture; the kinds that are |
| `speaking_step` | the step whose model speaks the lines, whose voices speakers choose from |
| `script` | the script rules |
| `names` | what a project and a scene are called |

Line timing lives in `server/production/timing.py` (`line_seconds`, `line_dependencies`), with the rest of where things play in a scene.

## Sound made with the picture

When the workflow has the video make a kind of sound:
- **The video's request.** The video step describes the clip's soundtrack to its model (`VideoInput.sound`, rendered by `server/clients/video_sound.py`): the line with its speaker and when it starts, the effects with their times, and the ambience and music. It also says the clip has nothing else. The clip keeps its sound. A silent clip (`sound` None) is asked for silence and its soundtrack is dropped, as before.
- **Video models.** Only models with `supports_sound` can do this; another fails with a message that says what to choose instead.
- **Voices.** A video model with `max_voices` (Kling 4.0 takes 3) is sent each speaker's voice on its platform: `character.voices[platform]`, or the narrator's. That keeps a character sounding the same in every clip. A speaker without one gets the model's pick. A character's voice on a platform is shared by that platform's speech and video models.
- **The editor and assembly.** Each shot's sound is the soundtrack of the video take its picture was made from. Assembly mixes it under the shot as it's trimmed, at the shot's clip sound level (`ShotEdit.sound_gain_db`). The editor shows it on its own lane. Lines and effects the clip makes can't be moved, trimmed, leveled or removed on their own. Edits they had are kept, unused, for when they're made on their own again.
- **Timing and captions.** A line the video speaks has no voice take to time it. It's planned to last as long as its words take to say (2.5 words a second, plus half a second), which is what its clip is made long enough for. A video model doesn't always say a line, or make an effect, exactly when it's asked to. So the editor can mark where the clip has each one, for each video take (`ShotEdit.line_heard` and `effects_heard`, a `Heard` of `start_seconds` and `seconds`). The captions, the music's drop under lines and the trim limits use that mark (`heard_line` and `heard_effect` in `server/production/timing.py`). Without a mark they use where the script plans the sound. An effect the clip doesn't have after all, or that shouldn't be captioned, can be removed for a video take (`ShotEdit.effects_removed`): it's left out of the captions, and stays in the clip's sound if it's there. Marks and removals are kept, unused, while the sounds are made on their own.
- **Project tracks.** A video model can't play a project track. A sound the script gives a track is described from the track (its description, or its name). The script isn't offered tracks for kinds made with the picture.

The trade-offs, which the film's option descriptions repeat:
- Redoing a sound made with the picture means making the video again.
- Ambience made by the video changes at every cut.
- Music isn't offered in the video for a film, because each clip would make its own, and it would break at every cut.

## What the script writes

The script step's prompt and its JSON example ask only for what the workflow makes (`Writes` in `server/production/steps/script_step.py`):
- lines (dialogue only, without narration; voice-over only, without dialogue);
- sound effects, ambience and music;
- first frames, where there are keyframes; last frames, where there are end frames and the video model ends on one; the earlier shot each shot matches, and whether its keyframe is cropped out of that one, where a scene has more than one shot; and with `optional_keyframes`, which shots go without a keyframe;
- project tracks, for kinds made by their own step;
- at most `max_shots` shots.

`prepare_script` refuses narration, dialogue and extra shots the rules don't allow. A voice-over can still be a character's voice (a narration line with a speaker). A script written for other rules goes stale: its hash basis has what it was asked to write, but only when that isn't everything, so scripts written before workflows keep their hash.

## Checking

`load_workflows` checks every file when it's loaded, with every combination of its options. A file that can't run fails at startup with every problem, each naming the file and the field:
- `film.toml: steps: lipsync needs keyframe`
- `steps: voice makes line, which another step makes or the workflow doesn't have; leave it out (with lines = video)`

`server/tests/test_workflows.py` loads the shipped files the same way.

## Changing a project's workflow

`PUT /projects/{id}/workflow` (and the edit page's Workflow section) changes the workflow or its options when nothing is running. Nothing is deleted:
- The takes of steps the project no longer runs stay, hidden, and are in use again if it runs those steps again.
- Outputs whose requests change go stale. Making effects with the video, for example, puts the videos out of date, and making them on their own again brings back the sound effects as pending.
- Picking "Staging: in 3D" for a film that's drawn leaves its pictures as they are, in every scene, also once its places have their sets: a place where a picture is done is staged once the person says so, a scene at a time (see Which places are staged, under Staging in 3D in `docs/api.md`). A place where none is done is staged once it has a set.
- An option a file no longer offers falls back to its choice's default.
- A project whose workflow file is gone fails with a message naming it, but can still change workflow.

## Names

`[names]` is what the client and the API's messages call a project and a scene. The pipeline sets the current project's names when it loads it (`Pipeline._context`, `server/production/names.py`), and messages read them from there: "clip 1, Shot 2 waits on …", "Clip 2 has no script yet". In the client, `NamesProvider` and `useNames()` (`src/components/names.tsx`) give them to a project's pages, and the app bar reads them too.

## Extending

- **A workflow.** Write `server/workflows/<id>.toml`. Restart the API and the worker (they load the files when they start).
- **A choice.** Add `[choices.<id>]` with a label, a default and options. Each option changes what it sets, and leaves out the steps that no longer have anything to make.
- **A step.** Write its class (see `base_step.py` for `MAKES`, `PICTURE`, `REQUIRES`, `check_workflow`, and `LineMaker` for one that makes lines), and list it in the files that use it. Other steps reach it through the workflow, by what it makes, never by its name.
- **Another sound maker.** A step that makes a kind of sound in a new way, such as one that voices a whole scene's dialogue at once, sets `MAKES`, implements `LineMaker` for lines, and is named in `[sounds]`.

**A single video for a scene, with lines, music and ambience made on their own,** is already a file. Take `film.toml` with `[script] max_shots = 1`; `clip.toml` is that. What it can't do yet is have several lines in its one clip, since a shot has one line. Shot-less scenes and several lines per shot are in `docs/backlog.md`.
