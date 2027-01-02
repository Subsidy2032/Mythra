import "server-only";

import { query } from "@/lib/files";
import type { EntryKind, ModelType, SuggestionField, SuggestionRequest, TrackKind } from "@/lib/project-form";

// The Mythra API (server/api). Called from the Next server only; the browser never talks to it.
const API_URL = process.env.MYTHRA_API_URL ?? "http://127.0.0.1:8000";

export type User = {
  id: number;
  username: string;
  must_change_password: boolean;
  // ISO 8601: when a guest of a public demo is deleted with everything they made; null for every other user.
  expires_at: string | null;
};

/** What a guest of a public demo may use: how long they last, and how much they can make; and where to get Mythra. */
export type Demo = {
  // Where a visitor can get Mythra, to run it themselves with real providers.
  source_url: string;
  guest_hours: number;
  max_projects: number;
  max_scenes: number;
  max_project_mb: number;
};

/** What kind of deployment this is: a public demo (what a guest may use there), or not (null). */
export type Deployment = { demo: Demo | null };

export type Login = {
  token: string;
  user: User;
};

/** A project as GET /projects lists it, newest first. */
export type ProjectSummary = {
  id: string;
  title: string;
  premise: string;
  aspect_ratio: string;
  // ISO 8601.
  created_at: string;
  // Its workflow's ID, and the workflow's name.
  workflow: string;
  workflow_name: string;
};

/** A project in the trash as GET /trash/projects lists it, the last deleted first. */
export type TrashedProject = {
  id: string;
  title: string;
  names: Names;
  // Without those in its own trash.
  scenes: number;
  // What was spent on it in all, in this currency.
  currency: string;
  spent: Spent;
  // When it's deleted for good.
  trashed_until: string;
};

/** A character, location or prop in the project's bible. */
export type BibleEntry = {
  id: string;
  name: string;
  description: string;
  extra_images: ExtraImage[];
  // The seed of its reference images, over the project's image seed; null for that.
  seed: number | null;
  // Props only.
  must_match?: boolean;
  // Characters only: their voice by speech platform, and the recording one was cloned from, if any.
  voices?: Record<string, string>;
  voice_sample?: object | null;
};

/** What a model choice refers to, as the API takes and returns it. */
export type ApiModelChoice = { platform: string; model_id: string };

/** A project with its bible, as GET /projects/{id} returns it (only what the client uses). */
export type Project = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspect_ratio: string;
  // The name of the loudness standard its scenes are mixed to (one of ProjectRules' loudness_standards).
  loudness: string;
  // The workflow it runs (GET /workflows), and the option it picked for each of the workflow's choices.
  workflow: string;
  workflow_choices: Record<string, string>;
  characters: BibleEntry[];
  locations: BibleEntry[];
  props: BibleEntry[];
  tracks: Track[];
  graphics: Graphic[];
  documents: Document[];
  // What every script must keep to, in the user's words, in order: the script step and script changes keep every
  // shot to them. Changing them leaves scripts already written as they are (see Script.rules).
  rules: string[];
  // The narrator's voice by speech platform, and the recording one was cloned from, if any.
  narrator_voices: Record<string, string>;
  narrator_voice_sample: object | null;
  // The model each step uses, by step (see ProjectRules.model_steps).
  model_choices: Record<string, ApiModelChoice>;
  // The seed of every output made by a model of a type, unless its entry or the output has one; a type without one
  // gets a new seed each run.
  seeds: Partial<Record<ModelType, number>>;
  // Counts the project's saves.
  version: number;
};

/**
 * Something of the project the scenes' scripts use, with the scenes whose script uses it: a character, location or
 * prop (with image, one of its extra images), or a track, used as_kind. Deleting it makes those scripts stale. trashed:
 * the same of the scenes in the project's trash, whose scripts are stale once they're restored.
 */
export type ScriptUse = {
  kind: EntryKind | "track";
  id: string;
  image: string | null;
  as_kind: TrackKind | null;
  scenes: number[];
  trashed: number[];
};

/**
 * How a take was made: by the step's model, edited (a script), uploaded, a project track used as it is, or changed by
 * the model from another take of the output as the user described (its first input is that take, and the others the
 * images sent with it).
 */
export type TakeSource = "generated" | "edited" | "uploaded" | "track" | "changed" | "cropped";

/** A take of another output, by the output's key (see outputKey) and the take's number. */
export type TakeInput = { output: string; take: number };

/**
 * The images a change of one of an output's takes can send its model as references: at most max; by take number,
 * those the take was made from (following a changed take back to the takes it was changed from), suggested first; and
 * the take in use of every other image a change can send (the bible's reference images, and for a scene's output, the
 * scene's keyframes and end frames).
 */
export type ChangeReferences = { max: number; suggested: Record<string, TakeInput[]>; available: TakeInput[] };

/** One version of an output. A script's is its content; the others' is a file, served by the slot's file route. */
export type Take = {
  number: number;
  content: Record<string, unknown> | null;
  // What the model was asked; empty for takes it didn't make.
  prompt: string;
  source: TakeSource;
  duration_seconds: number | null;
  // The seed the model was given, if it takes one.
  seed: number | null;
  // The model that made it ("platform/id"); null for takes no model made, and for those made before it was recorded.
  // Choosing another model doesn't make a take stale, so this is how to tell.
  model: string | null;
  // The takes of other outputs the model was given, in order (output: their key, see outputKey), and what it could
  // have been given but wasn't, and why; inputs is null for takes made before it was recorded, uploaded or edited.
  inputs: TakeInput[] | null;
  left_out: { output: string; reason: string }[];
  // ISO 8601; null for takes made before it was recorded.
  created_at: string | null;
};

/**
 * One output's takes (a scene's, a shot's, a sound effect's or a reference image's); selected is the take in use, if
 * there's one. error: why its last run failed at making it, until a take is made, chosen or kept (what keeps it from
 * being made at all is only in SlotStatus.message). seed: the seed pinned for every run, if any (SlotStatus.seed is the
 * one runs use).
 */
export type Slot = {
  takes: Take[];
  selected: number | null;
  error: string | null;
  seed: number | null;
  settings: SlotSettings;
};

/**
 * What the user set on an output for its model, by the names its step's settings list (StepInfo.settings); empty until
 * something is set. PUT .../settings replaces them all.
 */
export type SlotSettings = {
  // Lip sync: the speaker's face, marked on the shot's keyframe (or for a shot without one, its video's first frame);
  // null or left out to have lip sync find them by their reference images.
  speaker?: SpeakerMark | null;
  // False when the user turned it off for the output (lip sync for a shot whose speaker's mouth isn't seen, a set for a
  // place that isn't worth one), which makes it not needed; its takes are kept, for when it's turned back on.
  needed?: boolean;
  // Keyframe of a cropped shot: where the user drew the crop on the keyframe it's cut out of; null or left out to have
  // it placed around the shot's characters.
  crop?: CropBox | null;
};

/**
 * Where a cropped shot's keyframe is cut out of the keyframe of the shot it matches: its left and top edges and its
 * width, as fractions of that keyframe's width and height from its top left; its height follows from the project's
 * aspect ratio.
 */
export type CropBox = { x: number; y: number; width: number };

/**
 * Where the speaker's face is in a shot, so lip sync moves that face's mouth: fractions of the picture's width and
 * height from its top left, and the take it was marked on: the keyframe's, or for a shot without a keyframe, the
 * video's (on its first frame).
 */
export type SpeakerMark = { x: number; y: number } & ({ keyframe: number; video?: never } | { video: number; keyframe?: never });

/** done and skipped are finished; pending, failed and stale need work. */
export type SlotState = "pending" | "done" | "skipped" | "failed" | "stale";

/**
 * What an output is for: a scene, a shot or a sound effect in it, one of its places (asset_kind "location", with a
 * scene), an entry's reference image or set (without one; see ofBible), or the project itself (the whole film), which
 * has every field null.
 */
export type Target = {
  scene: number | null;
  shot: string | null;
  effect: string | null;
  asset_kind: EntryKind | null;
  asset_id: string | null;
  // An extra image of the entry; null for its main one.
  image: string | null;
};

/** One output: a step's for a target (the API's Action). */
export type Output = { step: string; target: Target };

/**
 * An output another take puts out of date, and what it then asks of the user again, in words (null for nothing).
 * kept_by: the other takes of the output asked about that don't put it out of date when put in use, since it was made
 * from them.
 */
export type Dependent = Output & { asks: string | null; kept_by: number[] };

/**
 * Where one output of a step stands. ready: what it needs is done, so it can run. message: what keeps it from being
 * made now, such as a sound effect that starts after its clip ends, or else why its last run failed, why its take is
 * out of date or unusable, or why it isn't needed. takes: how many it has.
 */
export type SlotStatus = {
  step: string;
  target: Target;
  state: SlotState;
  ready: boolean;
  takes: number;
  selected: number | null;
  message: string | null;
  // The seed the next run uses, and whether it's the output's own, its entry's or the project's; null for a new one
  // each run. A run of inputs this seed already made a take of gets a new one.
  seed: number | null;
  seed_from: SeedSource | null;
  // What the user has to do before it can run, such as marking the speaker's face; it isn't ready until then.
  needs: string | null;
  // Why its step refuses to make it as things are, once nothing else holds it back, such as a sound effect that starts
  // after its clip ends; no model was asked. A job leaves it out, and makes it only if that stops holding.
  refusal: string | null;
  // What the user set on it for its model (as on its slot).
  settings: SlotSettings;
  // While it needs work: what a scene run doesn't make that it waits for, directly or through what it's made from:
  // reference images that aren't done, outputs that need the user first, and outputs their step refuses to make. A
  // scene run stops before an output with any, or with needs or a refusal of its own.
  waits_for: Output[];
  // While it's done: the outputs that need work and that it's made from, directly or through others that don't. Making
  // one of them may put it out of date, and a scene run then makes it again. While it's skipped since the editor
  // removed it from a shot's video take: the same for that video (and its lip sync), whose
  // next take has it again.
  remade_after: Output[];
  // While it's done: the model that made its take in use and the one a run would call now ("platform/id"), when they
  // differ; null for a take the user had a hand in (uploaded, cropped, edited, changed), or that no model made.
  other_model: { made_by: string; now: string } | null;
  // What it's made from now, by output key ("keyframe/shot_02", "reference_image/character/mara"; see outputKey in
  // scene-board.ts): another take of one may put it out of date, and what's made from it, and so on.
  made_from: string[];
  // While it's done: the outputs its take in use was made without, as they are now, though it's to fit them: the set of
  // the place a script's scene is staged in, which the script was written before, or that a staging was made before and
  // still fits.
  made_before: Output[];
  // While it's failed: whether that was only another take of it, so the one in use is still what its step would make,
  // and keeping it as it is loses nothing.
  failed_again: boolean;
  // What a run changes of its take in use, in words, where that isn't simply another take: what of a scene's staging it
  // stages again, and that it goes over what the person changed in it, or in a location's set. Null for the rest.
  run_changes: string | null;
};

/** Where an output's seed comes from: its own pinned one, its entry's, or the project's for its model's type. */
export type SeedSource = "output" | "entry" | "project";

/** A scene as GET /projects/{id}/scenes lists it, with how many of its outputs are in each state. */
export type SceneSummary = {
  number: number;
  direction: string | null;
  // The script's summary; null without a script.
  summary: string | null;
  shots: number;
  // The first shot with a keyframe, to show the scene by.
  cover_shot: string | null;
  states: Partial<Record<SlotState, number>>;
  // Its script take in use: where it stands, and the project's rules it was written with; null without a script.
  script: { take: number; state: SlotState; rules: string[] } | null;
  // The steps, in order, with outputs that need work before its assembled video in use is up to date: empty when it is,
  // null while none is in use. The whole film shows the video in use either way.
  video_behind: string[] | null;
  // Whether bringing that video up to date can cost something, or costs nothing for sure; false when it's up to date.
  update_can_cost: boolean;
};

/** A scene in the project's trash as GET /projects/{id}/trash/scenes lists it, the last deleted first. */
export type TrashedScene = Pick<SceneSummary, "number" | "direction" | "summary" | "shots"> & {
  // When it's deleted for good.
  trashed_until: string;
};

/** A scene's number, and the IDs of its shots and their sound effects in its script's order (none without one). */
export type SceneNumbering = { number: number; shots: { id: string; effects: string[] }[] };

/** The project's scenes in order (GET /projects/{id}/numbering), which is how people number them: see numbering.ts. */
export type Numbering = SceneNumbering[];

/** A scene as GET /projects/{id}/scenes/{n} returns it (only what the client uses). */
export type Scene = {
  number: number;
  direction: string | null;
  // About how long it should run, which its script is written to; null leaves it to the story.
  target_seconds: number | null;
  editing: Editing;
};

/** How a shot follows the one before it. */
export type CutKind = "cut" | "dissolve" | "fade_black";
/** A dissolve overlaps the shots by seconds; a fade through black spends half of them on each shot. */
export type Cut = { kind: CutKind; seconds: number };
/** How a scene opens or ends: a fade from or to black over its first or last shot, and black held before or after. */
export type Edge = { fade_seconds: number; black_seconds: number };
/**
 * What's changed about one of a shot's sound effects when the scene is put together: when it starts, in seconds from
 * the start of the shot's clip (null for when the script plans it), seconds cut off the start and the end of its sound
 * (it still starts when it's set to, further into its file), how long it fades out, and its level, in dB over the
 * mix's. removed: left out of the scene and its captions (it stays in the script), with the rest kept for when it's
 * put back.
 */
export type EffectEdit = {
  start_seconds: number | null;
  trim_start_seconds: number;
  trim_end_seconds: number;
  fade_out_seconds: number;
  gain_db: number;
  removed: boolean;
};
/**
 * When a sound the clip was made with is heard in it: from start_seconds into the clip, for seconds. Its caption shows
 * then, and the music drops under a line then.
 */
export type Heard = { start_seconds: number; seconds: number };
/**
 * What's changed about a shot, as one of its video takes plays it: seconds cut off the start and the end of the clip,
 * when its line starts (seconds into the clip; null for when the script plans it) and its level in dB over the mix's,
 * and its sound effects, by effect ID. line_heard and effects_heard (by effect ID) mark where the clip says its line
 * and has its effects, for those the workflow makes with the picture (null, or left out, for where the script plans
 * them), and effects_removed lists those effects left out of the captions (the clip doesn't have them, or they
 * shouldn't be captioned).
 */
export type ShotEdit = {
  trim_start_seconds: number;
  trim_end_seconds: number;
  line_start_seconds: number | null;
  line_gain_db: number;
  // The level of the clip's own sound (what the workflow makes with the picture), in dB over the mix's.
  sound_gain_db: number;
  effects: Record<string, EffectEdit>;
  line_heard: Heard | null;
  effects_heard: Record<string, Heard>;
  effects_removed: string[];
};
/**
 * Where the scene's music, or its ambience, plays under it: when it comes in and goes out, in seconds from the scene's
 * start (null for with the picture), how far into its file it starts, its fades (null for the picture's, or the
 * rules' bed_fade_seconds where it comes in or goes out at a time of its own), and its level in dB over the mix's.
 */
export type BedEdit = {
  start_seconds: number | null;
  end_seconds: number | null;
  offset_seconds: number;
  fade_in_seconds: number | null;
  fade_out_seconds: number | null;
  gain_db: number;
};
/**
 * How a scene's shots are put together. cuts: by the ID of the shot each leads into; shots without one cut. shots: what's
 * changed about each shot, which belongs to the video take it was made on (for a lip-synced shot, the one its lip sync
 * was made from), by shot ID and then by take number; another take plays as the script plans it.
 */
export type Editing = {
  opening: Edge;
  ending: Edge;
  cuts: Record<string, Cut>;
  shots: Record<string, Record<string, ShotEdit>>;
  music: BedEdit;
  ambience: BedEdit;
  // null for a scene that ends without one.
  end_card: EndCard | null;
};
/** Where an end card's graphic sits in the frame (the rules' card_positions). */
export type CardPosition =
  | "top_left" | "top" | "top_right" | "left" | "center" | "right" | "bottom_left" | "bottom" | "bottom_right";
/**
 * One of the project's graphics at the end of a scene: coming in over_seconds before the picture ends (over its last
 * shot) and held after_seconds after it over background (#rrggbb), which the last shot fades out to. It fades in, and
 * it and its background fade to black. size: the share of the frame it's fitted into (1 is all of it).
 */
export type EndCard = {
  graphic: string;
  over_seconds: number;
  after_seconds: number;
  fade_in_seconds: number;
  fade_out_seconds: number;
  size: number;
  position: CardPosition;
  background: string;
};

/**
 * A shot's line on the scene's timeline: when it starts, in seconds from the start of the shot's clip (as the shot's
 * video take in use is edited, and as the script plans it), its voice take in use with how long it lasts (null until
 * it's made), and its level. lip_synced: moving it needs lip sync again.
 */
export type TimelineLine = {
  start: number;
  planned_start: number;
  take: number | null;
  seconds: number | null;
  gain_db: number;
  lip_synced: boolean;
  // Said by the clip itself (the workflow makes lines with the picture): it can't be moved or leveled on its own, but
  // where the clip says it can be marked. start and seconds are then where it's marked as heard (its caption), and
  // planned_start and planned_seconds where the script plans it, for as long as its words take (null otherwise).
  in_picture: boolean;
  planned_seconds: number | null;
};
/**
 * A sound effect on the timeline: when it starts in its shot's clip (as the shot's video take in use is edited, and as
 * the script plans it), its take (null until made) and how long its whole sound lasts; and, as the shot's video take in
 * use is edited, what's trimmed off its start and end, how long it fades out, its level, and whether it's removed.
 */
export type TimelineEffect = {
  id: string;
  description: string;
  start: number;
  planned_start: number;
  take: number | null;
  seconds: number;
  trim_start: number;
  trim_end: number;
  fade_out: number;
  gain_db: number;
  removed: boolean;
  // Part of the clip's sound (the workflow makes effects with the picture): it plays where the clip has it, and can't
  // be moved, trimmed, leveled or removed on its own, but where the clip has it can be marked. start and seconds are
  // then where it's marked as heard (its caption), and planned_start and planned_seconds where the script plans it.
  in_picture: boolean;
  planned_seconds: number;
};
/** The sound a shot's clip was made with: the kinds of the scene's sound it has, and its level in dB over the mix's. */
export type ClipSound = { kinds: SoundKind[]; gain_db: number };
/** The kinds of sound in a scene; a project's workflow says which step makes each. */
export type SoundKind = "line" | "effect" | "ambience" | "music";
/**
 * A shot on the timeline: when it starts in the scene and how long it plays, out of its whole clip, with what's
 * trimmed off; how it begins (null for the first); its picture, the take in use of picture_step (null until made); and
 * video_take, the video take what's edited about it belongs to (null until there's one, when it can't be edited).
 */
export type TimelineShot = {
  id: string;
  start: number;
  seconds: number;
  clip_seconds: number;
  trim_start: number;
  trim_end: number;
  cut: Cut | null;
  picture_step: string;
  picture_take: number | null;
  video_take: number | null;
  line: TimelineLine | null;
  effects: TimelineEffect[];
  // null when the workflow makes all the scene's sound on its own, so the clip is silent.
  sound: ClipSound | null;
};
/** Where a bed plays, as assembly will play it. */
export type BedPlace = { start: number; end: number; offset: number; fade_in: number; fade_out: number; gain_db: number };
/** The scene's music or ambience: its take (null until made), its file's length (null when unknown), whether it loops. */
export type TimelineBed = { step: BedName; take: number | null; seconds: number | null; loop: boolean; place: BedPlace };
export type BedName = "music" | "ambience";
/**
 * A scene along its timeline (GET …/scenes/{n}/timeline), as its editor shows it. music, ambience: null when the script
 * asks for none. problems: what keeps it from being put together as it's edited now.
 */
export type Timeline = {
  seconds: number;
  picture_start: number;
  picture_end: number;
  // When the end card comes in and goes; both picture_end without one.
  card_start: number;
  card_end: number;
  shots: TimelineShot[];
  music: TimelineBed | null;
  ambience: TimelineBed | null;
  editing: Editing;
  problems: string[];
};
/** What the editor saves (PUT …/scenes/{n}/editing): the editing, whole. */
export type SceneEdit = { editing: Editing };

/** How long a scene's shots run as planned (GET …/scenes/{n}/length): in all, and each shot's clip, by shot ID. */
export type SceneLength = {
  seconds: number;
  target_seconds: number | null;
  shots: Record<string, number>;
};

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

/** A step and the fields of its target that are set, as jobs record them. */
export type JobTarget = { step: string } & Partial<Target>;

/**
 * A target a running job waits to start, and why: "Waits for kling/kling-4.0, which runs 1 at a time". A job's start
 * with what it can't make as things are, which it only makes if that changes: what its step refuses
 * (SlotStatus.refusal), and what isn't ready, with what it waits on or what the user has to do first
 * (SlotStatus.needs).
 */
export type JobWait = JobTarget & { reason: string };

/**
 * A failed job's error in parts, when it's one output's: that output, why (without naming it, as the output's own
 * message says it where the output failed), how many more failed, and whether the job made everything else it could
 * before it failed for it.
 */
export type JobFailure = JobTarget & { reason: string; more: number; rest_made: boolean };

/**
 * A run queued for a worker: a scene's (run_all, or one step's run or redo, for one shot or effect or every one), a
 * reference image's (generate_asset), a change of one image or video take (change_take, of a scene's output or a
 * reference image), or the whole film's (make_film). Jobs run side by side, in one project too, and so do a job's targets, as many at once as their models allow;
 * a target waits while an earlier job may still remake what it needs.
 */
export type Job = {
  id: number;
  project_id: string;
  scene: number | null;
  kind: "run" | "redo" | "run_all" | "generate_asset" | "change_take" | "make_film";
  step: string | null;
  shot: string | null;
  effect: string | null;
  asset_kind: EntryKind | null;
  asset_id: string | null;
  asset_image: string | null;
  // A change_take job's take, the change as described, and the takes of other images sent with it; for a script, the
  // shots it rewrites (null for every shot) and whether the words are kept as one of the project's rules.
  take: number | null;
  change: string | null;
  references: TakeInput[];
  shots?: string[] | null;
  keep_as_rule?: boolean;
  // The steps a run_all was asked to leave out (RunRequest's without_picture), by name; none for one that makes
  // everything.
  without?: string[];
  // The outputs a redo was asked to make again (RunRequest's remake); none for one that makes all of its own.
  remake?: Remake | null;
  // The outputs a run of a step is for (RunRequest's only); none for one that makes all of its own that need work.
  only?: Only | null;
  status: JobStatus;
  // A running job starts no more targets once cancelled, and stops when those it's working on finish.
  cancel_requested: boolean;
  // The targets it finished, those it's working on now, and those it waits to start (a model's limit, say) or can't
  // make as things are.
  progress: JobTarget[];
  current: JobTarget[];
  // Whether one of those is an exclusive step's (the script): no edit of the project is saved beside it. Otherwise
  // only edits of what it's making (or deleting what holds that) wait.
  exclusive: boolean;
  waiting: JobWait[];
  // Why a failed job failed, in a sentence that names what failed ("Voice failed for scene 1, Shot 2: …").
  error: string | null;
  // The error in parts (JobFailure); null for a job that didn't fail, one whose error isn't one output's (it couldn't
  // be started, its worker stopped, something went wrong in Mythra outside the making of one), and one that failed
  // before the API told them.
  failure: JobFailure | null;
};

/**
 * Some of a step's outputs to make again: each with the take in use that a new one is to replace, and the model that's
 * to make them ("platform/id"). A job leaves out one with another take in use by its turn, and fails rather than make one
 * with another model.
 */
export type Remake = { model: string; outputs: { shot: string; effect?: string | null; take: number }[] };

/**
 * The outputs of a step that a run is for (by shot, and effect; by location for a scene's staging at one of its places;
 * none of them for a scene's own output), and the model that's to make them ("platform/id"), or null when making them
 * calls none. A job makes those that still need work by its turn, and fails rather than make one with another model.
 */
export type Only = {
  model: string | null;
  outputs: { shot: string | null; effect: string | null; location?: string | null }[];
};

/**
 * What a scene job does: everything that can run, or one step (for one shot or effect, or one of the scene's places, by
 * its location), again with redo.
 * without_picture: everything but the shots' videos and what's made from them (StepInfo.from_picture). remake: which of
 * the step's outputs a redo makes again. only: which of them a run is for.
 */
export type RunRequest =
  | { action: "run"; step: string; only: Only }
  | { action: "redo"; step: string; remake: Remake }
  | { action: "run_all"; without_picture?: true }
  | { action: "run" | "redo"; step: string; shot?: string; effect?: string; location?: string };

/** A shot's sound effect: when it starts in the shot and how long it lasts, or an effect track of the project's. */
export type SoundEffect = {
  id?: string | null;
  description: string;
  start_seconds: number;
  duration_seconds: number;
  track?: string | null;
};

/**
 * One shot of a script. images: which images of each entry in it to show, by entry ID ("main" for the main one).
 * speaker: a character's ID, or null for the narrator. seconds: how long it's planned to run; without it, its clip is
 * just long enough for its line.
 */
export type Shot = {
  id?: string | null;
  // What happens in the shot, which its video acts out.
  visual: string;
  // The picture it opens on, which its keyframe shows instead of visual; "" for none. Older scripts may not have it.
  first_frame?: string;
  // The picture it ends on: a shot with one gets an end frame, and its video ends on it. "" for none.
  last_frame?: string;
  // Whether its video starts from a keyframe; false only where the workflow makes keyframes optional.
  keyframe?: boolean;
  // The ID of an earlier shot of the scene whose keyframe this shot's is drawn with, to keep its place and look.
  match_shot?: string | null;
  // Whether its keyframe is cropped out of match_shot's instead: the same moment from nearer, from the same angle.
  crop?: boolean;
  camera: string;
  seconds?: number | null;
  location: string | null;
  characters: string[];
  props: string[];
  images: Record<string, string[]>;
  line: string;
  // How the line is said, which directs the voice and isn't in the captions; a script saved before it may not have it.
  delivery?: string;
  // Seconds into the shot; a script saved before lines could start later may not have it.
  line_start_seconds?: number;
  speaker: string | null;
  line_kind: "narration" | "dialogue";
  sounds: SoundEffect[];
};

/**
 * A scene's script: its music (new, a track as it is, or a variation on one), its ambience and its shots. The new_*
 * lists are what the script added to the bible (entries, and images of entries its shots needed), which the client
 * passes on as they are.
 */
export type Script = {
  summary: string;
  music: { needed: boolean; description: string; track?: string | null; variation_of?: string | null; caption?: string };
  ambience: { needed: boolean; description: string; track?: string | null; caption?: string };
  shots: Shot[];
  new_characters: unknown[];
  new_locations: unknown[];
  new_props: unknown[];
  new_images: unknown[];
  // The project's rules it was written with, or last changed with for every shot; the server sets them, and an edit by
  // hand keeps those of the take it was made from. Scripts written before rules were kept have none.
  rules?: string[];
  // What it was told is where in each location's set, in words, by location; the server sets it as it does rules, and
  // compares it with the sets as they are (made_before in its status). Null for scripts from before this was kept.
  sets?: Record<string, string[]> | null;
};

/**
 * An image of the project's own (a logo, an end card), kept as a PNG, that scenes' end cards draw over them when
 * they're put together; never sent to a model.
 */
export type Graphic = { id: string; name: string; media_key: string; content_hash: string; width: number; height: number };

export type Track = {
  id: string;
  name: string;
  description: string;
  kind: TrackKind;
  // The character, location or prop it belongs to; null for the whole project.
  owner: { kind: EntryKind; id: string } | null;
  duration_seconds: number;
};

export type Document = {
  id: string;
  name: string;
  text: string;
};

export type Model = {
  platform: string;
  id: string;
  type: string;
  aspect_ratios: string[];
  // Speech models: whether a voice can be cloned from a recording.
  supports_voice_cloning: boolean;
  // Whether the model takes a seed, which makes a result repeatable.
  supports_seed: boolean;
  // How many reference images it takes; an image model that takes none can't change a take.
  max_reference_images: number;
  // Video models: the longest video it can change as described, in seconds; 0 when it can't change one.
  max_change_seconds: number;
  // Music and sound models: the longest audio they make, in seconds; 0 when it isn't known.
  max_seconds: number;
  is_default: boolean;
  // Speech models: the voice speakers without one get on the model's platform; null means each needs one.
  default_voice: string | null;
  // Video models: whether it can make its clip's sound (for workflows that make sound with the picture).
  supports_sound: boolean;
  // Video models: whether it starts from a shot's keyframe, and whether it can end on its end frame after it.
  supports_first_frame: boolean;
  supports_last_frame: boolean;
  // Whether speakers choose from its voices when it speaks their lines: a speech model, or a video model that takes
  // voices.
  has_voices: boolean;
  // Why it can't run now, in words for the person; null when it can. Its kind, for saying it in a few words.
  unavailable: string | null;
  unavailable_kind: UnavailableKind | null;
};

/**
 * Kinds of reason a model can't run: retired; no client lists it (any more, or at all); its platform isn't run here (a
 * public demo's); its client's libraries, or the service it runs on (Ollama, for the local text model), aren't on this
 * server; its platform's API key isn't set.
 */
export type UnavailableKind = "retired" | "no_client" | "not_run" | "not_installed" | "api_key";

/**
 * The model one of a project's steps would call if it ran now: the one saved for it, or its type's default. unavailable
 * says why the step can't run it here, null when it can: unlike a Model's, it's null for a model that's only not
 * offered any more (retired, or dropped by its client), which still runs, so "no_client" here is a model that no client
 * can run at all, and "retired" is never said.
 */
export type StepModel = {
  step: string;
  platform: string;
  model_id: string;
  unavailable: string | null;
  unavailable_kind: UnavailableKind | null;
};

/** The model new projects take for a type; null when the type has none. */
export type DefaultModel = { type: ModelType; model: Model | null };

/** A platform's API key as the settings page shows it: never the key itself. */
export type ApiKeyInfo = {
  platform: string;
  // The provider's name, and what kind of key it takes, where that needs saying.
  provider: string;
  note: string;
  is_set: boolean;
  // Whether the key can be read; one saved with another secret key file can't, and has to be entered again.
  readable: boolean;
  // The key's last characters; null when none is set, or it's too short to show any.
  hint: string | null;
  updated_at: string | null;
  updated_by: string | null;
  // Whether a key can be checked with its provider (Test).
  can_test: boolean;
};

/** What a provider said of a key: it took it (true), refused it (false), or couldn't say (null). */
export type KeyTest = { works: boolean | null; message: string };

/** How a platform is billed: per use, by a plan's allowance, free (this machine) or fake (the mock). */
export type Billing = "per_use" | "allowance" | "free" | "fake";

/** A platform's billing and plan: for an allowance, its price (by the plan's name, or one) and what it allows. */
export type PlanEntry = {
  billing: Billing;
  plan_prices: Record<string, number>;
  plan_price: number | null;
  allowance: number | null;
  // The last day a plan that ends (a resource pack) can be used, as YYYY-MM-DD; null for one that renews.
  ends_on?: string | null;
};

/** A platform's plan as its provider reports it. */
export type ReportedPlan = {
  name: string;
  allowance: number;
  used: number | null;
  left: number | null;
  renews_at: string | null;
  ends_at: string | null;
  read_seconds_ago: number;
};

/** A platform's plan: how it's billed, its end as entered, what its provider reports, and what to know about it. */
export type PlanInfo = {
  platform: string;
  provider: string;
  billing: Billing | null;
  ends_on: string | null;
  reported: ReportedPlan | null;
  // What the reported plan costs as this deployment prices it; null when it has no price.
  price: number | null;
  report_error: string | null;
  warnings: string[];
};

/** A model's rate for one meter under the billing in use, per one unit: the list's, this deployment's, in use. */
export type MeterPrice = {
  meter: string;
  label: string;
  // How many units the page shows a rate for (a million tokens).
  per: number;
  file: number | null;
  own: number | null;
  rate: number | null;
};

export type ModelPrices = {
  model_id: string;
  type: string;
  meters: MeterPrice[];
  // The billings this deployment set rates for.
  own_billings: string[];
  updated_at: string | null;
  updated_by: string | null;
  // Why its own rates can't be used, if they can't.
  problem: string | null;
};

export type PlatformPrices = {
  platform: string;
  provider: string;
  // Whether its billing can be set here: not a free or fake platform.
  editable: boolean;
  file: PlanEntry | null;
  own: Partial<PlanEntry> | null;
  plan: PlanEntry | null;
  updated_at: string | null;
  updated_by: string | null;
  problem: string | null;
  models: ModelPrices[];
};

/** A setting this deployment saved that can't be used now (its group or model is gone), with why. */
export type UnusedSetting = { kind: string; name: string; reason: string };

export type PriceTable = { currency: string; platforms: PlatformPrices[]; unused: UnusedSetting[] };

export type LimitFields = { at_once: number; per_minute: number | null; per_day: number | null };

/** A group's or a model's limit: the list's (null: one at a time), this deployment's fields, and the one in use. */
export type LimitInfo = {
  name: string;
  // A group's models; empty for a model.
  models: string[];
  file: LimitFields | null;
  own: Partial<LimitFields> | null;
  limit: LimitFields;
  updated_at: string | null;
  updated_by: string | null;
  problem: string | null;
};

export type LimitTable = { groups: LimitInfo[]; models: LimitInfo[]; unused: UnusedSetting[] };

/** What a project and a scene of a workflow are called, in lowercase. */
export type Names = { project: string; projects: string; scene: string; scenes: string };

/** One of a workflow choice's options. */
export type WorkflowOption = { id: string; label: string; description: string };

/** Something a project of a workflow chooses, such as how its lines are spoken. */
export type WorkflowChoice = {
  id: string;
  label: string;
  description: string;
  default: string;
  options: WorkflowOption[];
};

/** A workflow a project can run (GET /workflows): its names and the choices it offers. */
export type Workflow = {
  id: string;
  name: string;
  description: string;
  names: Names;
  choices: WorkflowChoice[];
};

/**
 * A workflow as a project runs it with the options it picked: the steps it runs in order, the step that makes each kind
 * of sound (null for none), the one that makes the picture, whose model speaks the lines (null without lines), and
 * the types of model its steps use.
 */
export type ResolvedWorkflow = {
  id: string;
  name: string;
  description: string;
  names: Names;
  choices: Record<string, string>;
  steps: string[];
  sounds: Record<SoundKind, string | null>;
  picture: string;
  speaking_step: string | null;
  model_types: ModelType[];
  // Whether a shot can go without a keyframe (an option the project picked).
  optional_keyframes: boolean;
};

/** A kind of track a project can have, as the step that makes it describes it. */
export type TrackKindRule = {
  kind: TrackKind;
  // Such as "Sound effect", and in a sentence, "a sound effect".
  label: string;
  phrase: string;
  // The type of the model that makes its audio.
  model_type: ModelType;
  // How long a new track's generated audio is until changed, in seconds.
  default_seconds: number;
  // A track of the kind a project could have, shown in empty fields.
  example_name: string;
  example_description: string;
};

/**
 * A step of a scene's production. scope: whether it makes one output per scene, place of a scene (its staging there),
 * shot, sound effect or reference image (asset), or one for the whole project (the whole film, made from every scene).
 * media: how its output is shown ("layout": a set or a staging, a 3D layout shown by pictures of it).
 * uploadable: whether a file can be uploaded as a take.
 */
export type StepInfo = {
  name: string;
  label: string;
  scope: "scene" | "place" | "shot" | "effect" | "asset" | "project";
  model_type: ModelType | null;
  media: "script" | "image" | "audio" | "video" | "captions" | "layout";
  uploadable: boolean;
  // Whether a take can be changed by describing the change (images and videos).
  changeable: boolean;
  // Whether a take can be cropped into a new take (a shot's keyframe and end frame).
  croppable: boolean;
  // What the user sets on each output for its model (Slot.settings), by name, such as ["speaker"] for lip sync.
  settings: (keyof SlotSettings)[];
  // For a step that makes a still of a shot's frame, which: its keyframe ("first") or its end frame ("last").
  frame: "first" | "last" | null;
  // Whether it makes the shots' videos, or something made from them (lip sync, the subtitles, the scene put together),
  // which a run of the scene can leave out.
  from_picture: boolean;
};

/** A state an output can be in, and what a badge calls it ("Not made yet"). */
export type StateInfo = { name: SlotState; label: string };

/** What a project can hold, for the form to check before sending it; the API checks everything again. */
export type ProjectRules = {
  max_seed: number;
  max_document_chars: number;
  max_total_document_chars: number;
  max_track_bytes: number;
  max_voice_sample_bytes: number;
  // The longest description of a change to a take.
  max_change_chars: number;
  // How many rules a project can have, and the longest one.
  max_rules: number;
  max_rule_chars: number;
  // How many days a deleted project stays in the trash, and a deleted scene in its project's, to be restored.
  trash_days: number;
  // The longest a transition or a scene's fade can be, and the longest black held before or after a scene.
  max_transition_seconds: number;
  max_black_seconds: number;
  // The shortest a shot and a sound effect can be trimmed to; how far a sound's level can be moved from the mix's, in
  // dB; the longest the music or ambience can fade (and an effect fade out), and how long the music or ambience does
  // where it comes in or goes out at a time of its own.
  min_shot_seconds: number;
  min_effect_seconds: number;
  min_gain_db: number;
  max_gain_db: number;
  max_bed_fade_seconds: number;
  bed_fade_seconds: number;
  // An end card: the longest it's held after the picture, the smallest share of the frame its graphic is fitted into,
  // where it can sit, its margin from the frame's edges there (a share of the frame's height); the largest graphic file.
  max_end_card_seconds: number;
  min_end_card_size: number;
  card_positions: CardPosition[];
  card_margin: number;
  max_graphic_bytes: number;
  // The narrowest crop the user can draw of the keyframe a cropped shot's is cut out of, as a share of its width.
  min_crop_width: number;
  // How wide a staged shot's camera can see (its vertical field of view, in degrees), how many extras, and how many
  // props, a staging can place, and how long a shot's words about its extras, or about what's added at the end, can be.
  // And of a location's set: how many shapes it can hold, how long the name of one can be, and what one is as it's put in
  // by hand; how long a side of anything in it, or of its room, can be, in metres, and the words for what it looks like;
  // and how bright a sign's picture is drawn, and that of one that's lit (a WallPicture's brightness).
  staging: {
    min_fov: number;
    max_fov: number;
    max_placed: number;
    max_text: number;
    max_shapes: number;
    max_shape_name: number;
    new_shape: { size: Point; colour: string };
    max_length: number;
    max_look: number;
    sign_brightness: [number, number];
  };
  mix: Mix;
  // The extensions of the audio formats tracks and voice recordings can be in, such as ".mp3".
  audio_extensions: string[];
  // The extensions of the files that can be uploaded as a take, by the media of its step; none for what can't be.
  upload_extensions: Partial<Record<StepInfo["media"], string[]>>;
  // The largest file that can be uploaded as a take, the largest when it's captions (which have a smaller limit of
  // their own), and the longest sound an uploaded file can hold, which the API knows once it has read the file.
  max_upload_bytes: number;
  max_caption_bytes: number;
  max_sound_seconds: number;
  // A model is chosen for each type, for every step of that type.
  model_types: ModelType[];
  // The type of model each step that uses one takes, by step; a project's models are changed per step.
  model_steps: Record<string, ModelType>;
  track_kinds: TrackKindRule[];
  // Every step, in the order a scene runs them.
  steps: StepInfo[];
  // The loudness standards a project's scenes can be mixed to, in the order to offer them.
  loudness_standards: LoudnessStandard[];
  // Every state an output can be in, with the label a badge shows for it.
  states: StateInfo[];
};

/**
 * The levels a scene's sound is mixed at before its editing moves them, in dB, which the editor plays a scene by: how
 * far music drops under lines and how long that takes, how quickly every sound fades in and out, and how much of a
 * looped ambience's end and start overlap each time it comes round.
 */
export type Mix = {
  voice_db: number;
  // The sound a clip was made with (what the workflow makes with the picture).
  clip_db: number;
  effect_db: number;
  music_db: number;
  ambience_db: number;
  duck_db: number;
  duck_ramp_seconds: number;
  edge_fade_seconds: number;
  loop_crossfade_seconds: number;
};

/** Where a project's scenes will play, and the integrated loudness and true-peak ceiling their sound is mixed to. */
export type LoudnessStandard = { name: string; label: string; lufs: number; true_peak_db: number };

/** A voice cloned from a recording, now the speaker's voice on platform. */
export type ClonedVoice = {
  platform: string;
  voice_id: string;
  duration_seconds: number;
};

/** A voice a speech model offers; voice IDs are stored per platform. */
export type Voice = {
  id: string;
  name: string;
  description: string;
  // A short recording of the voice, when the provider has one.
  sample_url: string | null;
  // The platform's default voice, used for speakers who have none set.
  is_default: boolean;
};

/** A short line spoken in a voice, to hear it before choosing it: an MP3 file, base64-encoded. */
export type VoiceSample = {
  audio_base64: string;
  duration_seconds: number;
};

/** A voice a suggestion chose, without listing every voice. */
export type SuggestedVoice = Omit<Voice, "is_default">;

/**
 * Text for a text field (a voice's ID for a voice, with the voice), a base64-encoded image file (in the image model's
 * format) for an image, or a base64-encoded audio file for a track's audio, with its format (as an extension).
 */
export type Suggestion = {
  field: SuggestionField;
  text: string | null;
  image_base64: string | null;
  voice?: SuggestedVoice | null;
  audio_base64?: string | null;
  audio_extension?: string | null;
  // The seed the model was given, if it takes one.
  seed?: number | null;
  // What its model calls cost, in currency; null when that isn't known.
  cost?: number | null;
  currency?: string;
};

/**
 * What's been spent on something: calls whose cost is known (cost), calls whose price wasn't set (unpriced), and takes
 * made before costs were recorded (unrecorded), whose cost isn't in cost.
 */
export type Spent = { cost: number; unpriced: number; unrecorded: number };

/**
 * What something has cost, and is expected to cost in all once it's made: what's been spent, and for each output that
 * still needs work, a take's cost times how many takes the user usually makes of its step's outputs. gaps: what
 * expected leaves out (complete when none). finished: nothing is left to make, so it's expected to cost what it has
 * (with takes made before costs were recorded counted at what a take costs now).
 */
export type Costs = { spent: Spent; expected: number; complete: boolean; gaps: string[]; finished: boolean };

/**
 * One output's costs. per_take: what another take costs with its step's model now (0 when it calls no model, null when
 * it isn't known); model: the one that take would call ("platform/id"), null when it calls none; expected: what it will
 * have cost once made; needs_work: it isn't made, failed or is out of date; gap: why expected isn't known, or what it
 * leaves out; take_gap: the same of per_take, also for an output that's done.
 */
export type OutputCost = {
  step: string;
  target: Target;
  spent: Spent;
  per_take: number | null;
  model: string | null;
  takes_per_output: number;
  expected: number | null;
  needs_work: boolean;
  gap: string | null;
  take_gap: string | null;
};

/**
 * A scene's costs: in all, its own outputs' (script, music, ambience), each shot's, and each output's (with the
 * reference images its run makes). takes_per_output: by step, how many takes the user usually makes, where known.
 */
export type SceneCosts = {
  currency: string;
  total: Costs;
  scene: Costs;
  shots: (Costs & { shot: string })[];
  outputs: OutputCost[];
  takes_per_output: Record<string, number>;
};

/** A project's costs: in all, each scene's, its reference images', and the rest spent (suggestions). */
export type ProjectCosts = {
  currency: string;
  total: Costs;
  scenes: (Costs & { number: number })[];
  references: Costs;
  other: Spent;
};

/** One output's costs, with each take's whose calls were recorded (cost null when its price wasn't set). */
export type OutputCosts = {
  currency: string;
  output: OutputCost;
  takes: { take: number; cost: number | null }[];
  // What changing each take as described costs, for those that can be, without reference images: 0 when it costs
  // nothing, null when it isn't known. gap: why it isn't known, or what it leaves out.
  changes: { take: number; cost: number | null; gap: string | null }[];
};

/** An error response from the API, with its `detail` message. */
/**
 * What else the API says about an error: a reference to its log line, where whoever runs Mythra has to look into it
 * (a request it refused, a provider's setup); for a provider that couldn't make what was asked (502), the kind of
 * problem (refused, busy, setup, invalid or failed); and for a request it refused (422), whether the page sent a field
 * it doesn't know or left out one it needs: the API changed since the page was opened.
 */
export type ApiErrorInfo = { ref?: string; kind?: string; outdated?: boolean };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly info: ApiErrorInfo = {},
  ) {
    super(message);
  }
}

/**
 * One call to the API. It waits as long as the API takes: an upload, or a suggestion that runs a model, isn't given
 * up on halfway. signal: ends the call when it aborts, such as a caller's time limit (AbortSignal.timeout); the call
 * then fails with the signal's reason (a TimeoutError), not an ApiError, unless the API had already answered with an
 * error whose words were still being read: that's the ApiError of its status, without the words.
 */
async function request<T>(
  path: string,
  {
    method = "GET",
    token,
    body,
    signal,
  }: { method?: string; token?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  // FormData sets its own multipart Content-Type, with the boundary.
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : multipart ? body : JSON.stringify(body),
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    // Validation errors (422) have a list as detail; the others a message.
    const detail = typeof error?.detail === "string" ? error.detail : response.statusText;
    const info: ApiErrorInfo = {
      ...(typeof error?.ref === "string" && { ref: error.ref }),
      ...(typeof error?.kind === "string" && { kind: error.kind }),
      ...(typeof error?.outdated === "boolean" && { outdated: error.outdated }),
    };
    throw new ApiError(response.status, detail, info);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export function login(username: string, password: string): Promise<Login> {
  return request("/auth/login", { method: "POST", body: { username, password } });
}

export function me(token: string): Promise<User> {
  return request("/auth/me", { token });
}

/** Whether this is a public demo; asked before anyone logs in. */
export function getDeployment(): Promise<Deployment> {
  return request("/deployment");
}

/** A new guest of a public demo. address: the visitor's, as this server saw it, for how many guests it may start. */
export function createGuest(address: string | null): Promise<Login> {
  return request("/auth/guest", { method: "POST", body: { address } });
}

export function changePassword(token: string, currentPassword: string, newPassword: string): Promise<User> {
  return request("/auth/password", {
    method: "POST",
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function createProject(
  token: string,
  project: {
    title: string;
    premise: string;
    style: string;
    aspect_ratio: string;
    loudness: string;
    // The model every step of a type uses, by type; the others use the default model of their type.
    models: Record<string, ApiModelChoice>;
    // The seed of every output made by a model of a type, by type; a type left out gets a new one each run.
    seeds: Partial<Record<ModelType, number>>;
    // The workflow it runs, and the option picked for each of its choices (the defaults for the others).
    workflow: string;
    workflow_choices: Record<string, string>;
  },
): Promise<Project> {
  return request("/projects", { method: "POST", token, body: project });
}

/** Every workflow a project can run, the default first. */
export function listWorkflows(token: string): Promise<Workflow[]> {
  return request("/workflows", { token });
}

/** A workflow as a project would run it with the options chosen (the defaults for the others). */
export function getResolvedWorkflow(token: string, workflow: string, choices: Record<string, string>): Promise<ResolvedWorkflow> {
  const query = new URLSearchParams(choices).toString();
  return request(`/workflows/${encodeURIComponent(workflow)}/resolved${query ? `?${query}` : ""}`, { token });
}

/** The workflow a project runs, with the options it picked. */
export function getProjectWorkflow(token: string, projectId: string): Promise<ResolvedWorkflow> {
  return request(`/projects/${encodeURIComponent(projectId)}/workflow`, { token });
}

/**
 * Changes the workflow a project runs, or the options it picked. Nothing is deleted: outputs whose requests change go
 * stale, and takes of steps it no longer runs come back if it runs them again.
 */
export function setProjectWorkflow(
  token: string,
  projectId: string,
  workflow: string,
  choices: Record<string, string>,
): Promise<ResolvedWorkflow> {
  const path = `/projects/${encodeURIComponent(projectId)}/workflow`;
  return request(path, { method: "PUT", token, body: { workflow, choices } });
}

/** Moves a project to the trash, with everything made for it, and stops its jobs. A guest's is deleted for good. */
export function deleteProject(token: string, projectId: string): Promise<void> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { method: "DELETE", token });
}

/** The projects in the trash, the last deleted first; for a guest, those they created. */
export function listTrashedProjects(token: string): Promise<TrashedProject[]> {
  return request("/trash/projects", { token });
}

/** Takes a project out of the trash, as it was. Its jobs stay stopped. */
export function restoreTrashedProject(token: string, projectId: string): Promise<void> {
  return request(`/trash/projects/${encodeURIComponent(projectId)}/restore`, { method: "POST", token });
}

/** Deletes a project in the trash for good, with its takes and files. */
export function deleteTrashedProject(token: string, projectId: string): Promise<void> {
  return request(`/trash/projects/${encodeURIComponent(projectId)}`, { method: "DELETE", token });
}

export function listProjects(token: string): Promise<ProjectSummary[]> {
  return request("/projects", { token });
}

export function getProject(token: string, projectId: string): Promise<Project> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { token });
}

export function getScriptUses(token: string, projectId: string): Promise<ScriptUse[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/script-uses`, { token });
}

/** Changes the fields given; the others stay. */
export function updateProject(
  token: string,
  projectId: string,
  fields: Partial<{ title: string; premise: string; style: string; aspect_ratio: string; loudness: string }>,
): Promise<Project> {
  return request(`/projects/${encodeURIComponent(projectId)}`, { method: "PATCH", token, body: fields });
}

/**
 * The model each step of the project's workflow would call, in the workflow's order, each saying why it can't run
 * here, if it can't. Nothing is run to find out.
 */
export function getStepModels(token: string, projectId: string): Promise<StepModel[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/models`, { token });
}

/** Sets the model one step uses. */
export function setStepModel(token: string, projectId: string, step: string, model: ApiModelChoice): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/models/${encodeURIComponent(step)}`;
  return request(path, { method: "PUT", token, body: model });
}

/**
 * Sets the seed of every output made by a model of the type, unless its entry or the output has one, or with null,
 * lets each run pick a new one. Outputs that use it go stale.
 */
export function setProjectSeed(token: string, projectId: string, type: ModelType, seed: number | null): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/seeds/${encodeURIComponent(type)}`;
  return request(path, { method: "PUT", token, body: { seed } });
}

/** Sets the seed of a character's, location's or prop's reference images, or with null, uses the project's. */
export function setEntrySeed(
  token: string,
  projectId: string,
  kind: EntryKind,
  entryId: string,
  seed: number | null,
): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/${kind}s/${encodeURIComponent(entryId)}/seed`;
  return request(path, { method: "PUT", token, body: { seed } });
}

/** Changes the fields given of a character, location or prop; must_match is for props only. */
export function updateBibleEntry(
  token: string,
  projectId: string,
  kind: EntryKind,
  entryId: string,
  fields: Partial<{ name: string; description: string; must_match: boolean }>,
): Promise<BibleEntry> {
  const path = `/projects/${encodeURIComponent(projectId)}/${kind}s/${encodeURIComponent(entryId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

/**
 * Deletes a character, location or prop with its reference images (and a character's voice recording); its tracks
 * become the whole project's. Scenes that show it go stale until their script is redone.
 */
export function deleteBibleEntry(token: string, projectId: string, kind: EntryKind, entryId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/${kind}s/${encodeURIComponent(entryId)}`;
  return request(path, { method: "DELETE", token });
}

const assetPath = (projectId: string, kind: EntryKind, assetId: string) =>
  `/projects/${encodeURIComponent(projectId)}/assets/${kind}/${encodeURIComponent(assetId)}`;

/**
 * Which of an entry's outputs the asset routes are about: its reference image (an extra one by image), or another
 * step's, such as a location's set (step "set").
 */
const assetQuery = (image: string | null | undefined, step: string | undefined) =>
  query({ image, step: step === REFERENCE_STEP ? undefined : step });

/** The step of the bible's reference images, which the asset routes are about unless they're given another. */
export const REFERENCE_STEP = "reference_image";

/** The takes of an entry's reference image: its main one, or with image, an extra one. */
export async function getAssetSlot(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image?: string,
  step?: string,
): Promise<Slot> {
  const asset = await request<{ slot: Slot }>(assetPath(projectId, kind, assetId) + assetQuery(image, step), { token });
  return asset.slot;
}

/** Makes take the one in use of an entry's reference image (its main one, or with image, an extra one). */
export function selectReferenceTake(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  take: number,
  step?: string,
): Promise<void> {
  const path = `${assetPath(projectId, kind, assetId)}/selected${assetQuery(image, step)}`;
  return request(path, { method: "PUT", token, body: { take } });
}

/** Keeps the reference image in use although what it was made from changed. */
export function acceptReference(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  step?: string,
): Promise<void> {
  return request(`${assetPath(projectId, kind, assetId)}/accept${assetQuery(image, step)}`, { method: "POST", token });
}

/** Pins the seed every take of the reference image is made with, or with null, lets each pick a new one. */
export function setReferenceSeed(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  seed: number | null,
  step?: string,
): Promise<void> {
  const path = `${assetPath(projectId, kind, assetId)}/seed${assetQuery(image, step)}`;
  return request(path, { method: "PUT", token, body: { seed } });
}

/**
 * Where every reference image of the bible stands: each character's, location's and prop's, main image first; then, for
 * a project staged in 3D, each location's set, one that's turned off too.
 */
export function listReferences(token: string, projectId: string): Promise<SlotStatus[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/assets`, { token });
}

/** Queues a new take of an entry's reference image (its main one, or with image, an extra one), or of a set (step). */
export function queueReference(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image?: string | null,
  step?: string,
): Promise<Job> {
  return request(`${assetPath(projectId, kind, assetId)}/jobs${assetQuery(image, step)}`, { method: "POST", token });
}

/**
 * Queues a new take of an entry's reference image, made from its take changed as described, with the bible's other
 * images as references; in use once made.
 */
export function changeReferenceTake(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  take: number,
  change: string,
  references: TakeInput[] = [],
  step?: string,
): Promise<Job> {
  const path = `${assetPath(projectId, kind, assetId)}/changes${assetQuery(image, step)}`;
  return request(path, { method: "POST", token, body: { take, change, references } });
}

/** The images a change of one of the reference image's takes can send as references. */
export function getReferenceChangeReferences(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  step?: string,
): Promise<ChangeReferences> {
  return request(`${assetPath(projectId, kind, assetId)}/change-references${assetQuery(image, step)}`, { token });
}

/**
 * The outputs of every scene made from the reference image, with a take in use: what another take puts out of date.
 * newest: how many of its other takes kept_by looks at, the newest of them, and as many of those that most of what's in
 * use was made from; all without it.
 */
export function getReferenceDependents(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  step?: string,
  newest?: number,
): Promise<Dependent[]> {
  const asked = query({ image, step: step === REFERENCE_STEP ? undefined : step, newest });
  return request(`${assetPath(projectId, kind, assetId)}/dependents${asked}`, { token });
}

/** What a reference image and each of its takes cost, and what another take costs. */
export function getReferenceCosts(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  image: string | null,
  step?: string,
): Promise<OutputCosts> {
  return request(`${assetPath(projectId, kind, assetId)}/costs${assetQuery(image, step)}`, { token });
}

/** Relabels one of an entry's extra images, or describes it again; what's left out stays, and its ID stays. */
export function updateExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  imageId: string,
  fields: { label?: string; description?: string },
): Promise<ExtraImage> {
  const path = `${assetPath(projectId, kind, assetId)}/images/${encodeURIComponent(imageId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

/** Deletes one of an entry's extra images with its takes; shots that chose it show the main image instead. */
export function deleteExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  imageId: string,
): Promise<void> {
  const path = `${assetPath(projectId, kind, assetId)}/images/${encodeURIComponent(imageId)}`;
  return request(path, { method: "DELETE", token });
}

/** Changes a track's name, description, kind or owner (null: the whole project's). */
export function updateTrack(
  token: string,
  projectId: string,
  trackId: string,
  fields: Partial<{
    name: string;
    description: string;
    kind: TrackKind;
    owner: { kind: EntryKind; id: string } | null;
  }>,
): Promise<Track> {
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

/** Gives a track other audio, keeping its ID; the API reads its format and length. */
export function replaceTrackFile(
  token: string,
  projectId: string,
  trackId: string,
  file: Blob,
  fileName: string,
): Promise<Track> {
  const body = new FormData();
  body.set("file", file, fileName);
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}/file`;
  return request(path, { method: "PUT", token, body });
}

/** Deletes a track and its file; scenes that use it keep their copy. */
export function deleteTrack(token: string, projectId: string, trackId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/tracks/${encodeURIComponent(trackId)}`;
  return request(path, { method: "DELETE", token });
}

/** Add a graphic (a PNG; the server also takes JPEG and WebP), with its ID made from its name. */
export function uploadGraphic(token: string, projectId: string, name: string, file: Blob, fileName: string): Promise<Graphic> {
  const body = new FormData();
  body.set("name", name);
  body.set("file", file, fileName);
  return request(`/projects/${encodeURIComponent(projectId)}/graphics`, { method: "POST", token, body });
}

export function renameGraphic(token: string, projectId: string, graphicId: string, name: string): Promise<Graphic> {
  const path = `/projects/${encodeURIComponent(projectId)}/graphics/${encodeURIComponent(graphicId)}`;
  return request(path, { method: "PATCH", token, body: { name } });
}

/** Give a graphic another image, keeping its ID; scenes whose end card shows it go stale. */
export function replaceGraphicFile(
  token: string,
  projectId: string,
  graphicId: string,
  file: Blob,
  fileName: string,
): Promise<Graphic> {
  const body = new FormData();
  body.set("file", file, fileName);
  const path = `/projects/${encodeURIComponent(projectId)}/graphics/${encodeURIComponent(graphicId)}/file`;
  return request(path, { method: "PUT", token, body });
}

export function deleteGraphic(token: string, projectId: string, graphicId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/graphics/${encodeURIComponent(graphicId)}`;
  return request(path, { method: "DELETE", token });
}

export function updateDocument(
  token: string,
  projectId: string,
  documentId: string,
  fields: Partial<{ name: string; text: string }>,
): Promise<Document> {
  const path = `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`;
  return request(path, { method: "PATCH", token, body: fields });
}

export function deleteDocument(token: string, projectId: string, documentId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/documents/${encodeURIComponent(documentId)}`;
  return request(path, { method: "DELETE", token });
}

/** Replaces the project's rules, in order; returns them as the API keeps them, each without the space around it. */
export function setRules(token: string, projectId: string, rules: string[]): Promise<string[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/rules`, { method: "PUT", token, body: { rules } });
}

const scenesPath = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/scenes`;

export function listScenes(token: string, projectId: string): Promise<SceneSummary[]> {
  return request(scenesPath(projectId), { token });
}

/** Every scene in order, with its shots and their sound effects in its script's order: see src/lib/numbering.ts. */
export function getNumbering(token: string, projectId: string): Promise<Numbering> {
  return request(`/projects/${encodeURIComponent(projectId)}/numbering`, { token });
}

/**
 * Adds a scene to the story; direction says what happens in it, or with null, the story goes on. targetSeconds: about
 * how long it should run, or null to leave it to the story. after: the scene it goes directly after, by number, or null
 * for the first; left out, it goes at the end, whichever scene is last by then.
 */
export async function createScene(
  token: string,
  projectId: string,
  direction: string | null,
  targetSeconds: number | null = null,
  after?: number | null,
): Promise<number> {
  const created = await request<{ number: number }>(scenesPath(projectId), {
    method: "POST",
    token,
    body: { direction, target_seconds: targetSeconds, after },
  });
  return created.number;
}

export function getScene(token: string, projectId: string, scene: number): Promise<Scene> {
  return request(`${scenesPath(projectId)}/${scene}`, { token });
}

/**
 * Moves a scene in the story: directly after another, by number, or with null, before the first. Only the whole film
 * goes out of date.
 */
export function setScenePlace(token: string, projectId: string, scene: number, after: number | null): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/place`, { method: "PUT", token, body: { after } });
}

/** Moves a scene to the project's trash, with its takes, and stops its jobs; the other scenes keep their numbers. */
export function deleteScene(token: string, projectId: string, scene: number): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}`, { method: "DELETE", token });
}

const trashedScenesPath = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/trash/scenes`;

export function listTrashedScenes(token: string, projectId: string): Promise<TrashedScene[]> {
  return request(trashedScenesPath(projectId), { token });
}

/** Puts a scene in the trash back in the project, where it was among the others. Its jobs stay stopped. */
export function restoreTrashedScene(token: string, projectId: string, scene: number): Promise<void> {
  return request(`${trashedScenesPath(projectId)}/${scene}/restore`, { method: "POST", token });
}

/** Deletes a scene in the trash for good, with its takes and files. */
export function deleteTrashedScene(token: string, projectId: string, scene: number): Promise<void> {
  return request(`${trashedScenesPath(projectId)}/${scene}`, { method: "DELETE", token });
}

/** Sets what happens in the scene, which the script is written from; null lets the story go on. */
export function setSceneDirection(token: string, projectId: string, scene: number, direction: string | null): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/direction`, { method: "PUT", token, body: { direction } });
}

/** Sets about how long the scene should run, which the script is written to; null leaves it to the story. */
export function setSceneTargetLength(token: string, projectId: string, scene: number, seconds: number | null): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/target-length`, { method: "PUT", token, body: { target_seconds: seconds } });
}

/** Sets how the scene opens and ends; only its subtitles and the assembled scene change. */
export function setSceneEdges(token: string, projectId: string, scene: number, edges: { opening: Edge; ending: Edge }): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/edges`, { method: "PUT", token, body: edges });
}

/** Sets how a shot begins after the one before it; a cut removes the transition. */
export function setSceneCut(token: string, projectId: string, scene: number, shot: string, cut: Cut): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/cuts/${encodeURIComponent(shot)}`, { method: "PUT", token, body: cut });
}

/** The scene along its timeline, for its editor; the API answers 409 while the scene has no script. */
export function getSceneTimeline(token: string, projectId: string, scene: number): Promise<Timeline> {
  return request(`${scenesPath(projectId)}/${scene}/timeline`, { token });
}

/** Saves how the scene is put together and when its lines and effects start; refused (400) when it doesn't fit. */
export function setSceneEditing(token: string, projectId: string, scene: number, edit: SceneEdit): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/editing`, { method: "PUT", token, body: edit });
}

/** How long the scene's shots run as planned; the API answers 409 while the scene has no script. */
export function getSceneLength(token: string, projectId: string, scene: number): Promise<SceneLength> {
  return request(`${scenesPath(projectId)}/${scene}/length`, { token });
}

/** Where every output of the scene stands, in the order the steps run. */
export function getSceneStatus(token: string, projectId: string, scene: number): Promise<SlotStatus[]> {
  return request(`${scenesPath(projectId)}/${scene}/status`, { token });
}

/** The scene's selected script; 409 while it has none. */
export function getScript(token: string, projectId: string, scene: number): Promise<Script> {
  return request(`${scenesPath(projectId)}/${scene}/script`, { token });
}

/** Saves an edited script as a new take; shots keep their IDs, and new ones get one. */
export function saveScript(token: string, projectId: string, scene: number, script: Script): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/script`, { method: "PUT", token, body: script });
}

/** What a shot shows, which its reference images come from. */
export type ShotEntries = Pick<Shot, "location" | "characters" | "props" | "images" | "keyframe" | "last_frame" | "match_shot" | "crop">;

/** A step that sends a shot's reference images to its model, and how many its model takes. */
export type ReferenceLimit = { step: string; label: string; max_reference_images: number };

/**
 * A reference image of something a shot shows (image: an extra one), or with kind "shot", a shot's keyframe (by ID: the
 * shot's own, for its end frame, or the one it matches); with the steps whose models take it.
 */
export type ShotReference = { kind: EntryKind | "shot"; id: string; image: string | null; steps: string[] };

export type ShotReferences = {
  limits: ReferenceLimit[];
  // For each shot asked about, in order: its reference images, most important first, then keyframes.
  shots: ShotReference[][];
  // For each shot asked about, the steps of limits that picture it (an end frame only where it has one).
  pictured_by: string[][];
};

/** Which reference images shots would send their keyframe and video, such as a script's being edited; saves nothing. */
export function getShotReferences(token: string, projectId: string, shots: ShotEntries[]): Promise<ShotReferences> {
  return request(`/projects/${encodeURIComponent(projectId)}/shot-references`, { method: "POST", token, body: { shots } });
}

/**
 * Which output: a step's for a scene, for a shot (and a sound effect in it), or for one of the scene's places (by its
 * location's ID); with scene null, the project's own (the whole film's).
 */
export type SlotRef = {
  scene: number | null;
  step: string;
  shot?: string | null;
  effect?: string | null;
  location?: string | null;
};

const slotPath = (projectId: string, { scene, step }: SlotRef) =>
  scene === null
    ? `/projects/${encodeURIComponent(projectId)}/slots/${encodeURIComponent(step)}`
    : `${scenesPath(projectId)}/${scene}/slots/${encodeURIComponent(step)}`;
const slotQuery = ({ shot, effect, location }: SlotRef) => query({ shot, effect, location });

export function getSlot(token: string, projectId: string, slot: SlotRef): Promise<Slot> {
  return request(slotPath(projectId, slot) + slotQuery(slot), { token });
}

/** Makes take the one in use. */
export function selectTake(token: string, projectId: string, slot: SlotRef, take: number): Promise<void> {
  return request(`${slotPath(projectId, slot)}/selected${slotQuery(slot)}`, { method: "PUT", token, body: { take } });
}

/** Keeps the take in use although what it was made from changed, so it's no longer stale. */
export function acceptTake(token: string, projectId: string, slot: SlotRef): Promise<void> {
  return request(`${slotPath(projectId, slot)}/accept${slotQuery(slot)}`, { method: "POST", token });
}

/** Pins the seed every run of the output uses, or with null, lets each run pick a new one. */
export function setSlotSeed(token: string, projectId: string, slot: SlotRef, seed: number | null): Promise<void> {
  return request(`${slotPath(projectId, slot)}/seed${slotQuery(slot)}`, { method: "PUT", token, body: { seed } });
}

/** Sets what the user sets on the output for its model, all of it at once (see SlotSettings). */
export function setSlotSettings(token: string, projectId: string, slot: SlotRef, settings: SlotSettings): Promise<void> {
  return request(`${slotPath(projectId, slot)}/settings${slotQuery(slot)}`, { method: "PUT", token, body: settings });
}

/** Sets what the user sets on an entry's output (step), such as whether a location needs a set. */
export function setAssetSettings(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  step: string,
  settings: SlotSettings,
): Promise<void> {
  const path = `${assetPath(projectId, kind, assetId)}/settings${assetQuery(null, step)}`;
  return request(path, { method: "PUT", token, body: settings });
}

/** Where someone is in a set: their spot, which way they face (degrees clockwise from the back wall), and their pose. */
export type Placement = { position: Spot; facing: number; pose: "standing" | "sitting"; seat_height: number };

/** One of the bible's characters, placed. */
export type PlacedCharacter = Placement & { character: string };

/** Someone in the background the script doesn't name, placed. */
export type PlacedExtra = Placement & { name: string };

/** One of the bible's props, placed as a box: its middle, its size, and its turn clockwise seen from above. */
export type PlacedProp = { prop: string; size: Point; center: Point; turn: number; colour: string };

/**
 * A shot of a staging: its camera, who stands elsewhere than the scene places them (moved), what each character in it
 * is doing, in words by ID (doing), what the extras are like and doing, and what a finishing pass adds.
 */
export type ShotStaging = {
  camera: StagingCamera;
  moved: PlacedCharacter[];
  doing: Record<string, string>;
  extras: string;
  add: string;
};

/**
 * A scene's staging in its location's set, for a project staged in 3D: where everyone and the placed props are as it
 * starts, and the shots it has a camera for, by ID. What there is to draw of it is in StagingParts.
 */
export type Staging = {
  location: string;
  cast: PlacedCharacter[];
  extras: PlacedExtra[];
  props: PlacedProp[];
  shots: Record<string, ShotStaging>;
};

/**
 * The scene's staging in use at one of its places (by its location's ID; the one it's staged at when left out), or null
 * while it has none; 400 for a place it isn't staged at.
 */
export function getStaging(token: string, projectId: string, scene: number, location?: string): Promise<Staging | null> {
  return request(`${scenesPath(projectId)}/${scene}/staging${query({ location })}`, { token });
}

/** What there is to draw of that staging; 409 while there's none, or its location has no set. */
export function getStagingParts(token: string, projectId: string, scene: number, location?: string): Promise<StagingParts> {
  return request(`${scenesPath(projectId)}/${scene}/staging/parts${query({ location })}`, { token });
}

/**
 * Saves a staging changed by hand as a new take, in use; refused (400) when it doesn't fit the scene, and (409) when the
 * take it was changed from isn't the one in use any more.
 */
export function saveStaging(token: string, projectId: string, scene: number, staging: Staging, take: number): Promise<void> {
  return request(`${scenesPath(projectId)}/${scene}/staging?take=${take}`, { method: "PUT", token, body: staging });
}

/**
 * What saving a staging would do: what's wrong with it, and while nothing is, what it puts out of date. take: the
 * scene's staging in use, by take number, or null while it has none.
 */
export type StagingCheck = { problems: string[]; out_of_date: Dependent[]; take: number | null };

/** What saving a staging changed by hand would do (see StagingCheck); saves nothing. */
export function checkStaging(token: string, projectId: string, scene: number, staging: Staging): Promise<StagingCheck> {
  return request(`${scenesPath(projectId)}/${scene}/staging/check`, { method: "POST", token, body: staging });
}

/** A place in a set, or a direction in it: x to the right, y from the entrance to the back wall, z up; in metres. */
export type Point = [number, number, number];

/** A spot on a set's floor. */
export type Spot = [number, number];

/** A camera in a set: where it is, the point it looks at, and its vertical field of view in degrees. */
export type StagingCamera = { position: Point; look_at: Point; vertical_fov: number };

/**
 * A picture on a set's wall: a piece (crop: left, top, width and height, as fractions from the top left) of one of the
 * location's reference images (image, null for the main one; take, the one in use), shown at brightness times its own
 * colors. inward is the way it faces, and across runs from its left to its right.
 */
export type WallPicture = {
  kind: "picture";
  name: string;
  center: Point;
  inward: Point;
  across: Point;
  size: [number, number];
  image: string | null;
  crop: [number, number, number, number];
  brightness: number;
  take: number;
};

/**
 * A box in a set, by its middle, its size and its turn, clockwise seen from above; prop is which of the bible's props it
 * is, for one a staging placed, and null for a shape of the set.
 */
export type BoxPart = {
  kind: "box";
  name: string;
  center: Point;
  size: Point;
  turn: number;
  colour: string;
  glow: boolean;
  prop: string | null;
};

/** Something in a set: a box, an upright cylinder, or a wall's picture. */
export type SetPart =
  | BoxPart
  | { kind: "cylinder"; name: string; center: Point; radius: number; height: number; colour: string; glow: boolean }
  | WallPicture;

/** A piece of a figure around its own spot, facing the back wall: a rounded rod (a limb) or an ellipsoid (a head). */
export type BodyPart =
  | { kind: "capsule"; start: Point; end: Point; radius: number }
  | { kind: "ellipsoid"; center: Point; radii: Point };

/**
 * Someone in a staged shot, a character or (character null) an extra: their spot, which way they face (degrees
 * clockwise from the back wall), and their body, by its place in StagingParts.bodies.
 */
export type StagedPerson = {
  character: string | null;
  name: string;
  colour: string;
  position: Spot;
  facing: number;
  body: number;
};

/**
 * What there is to draw of a scene's staging, all of it said by the server (server/production/parts.py), which draws
 * its own pictures from the same: the room, what's in it, the bodies people are drawn as, who's in each staged shot
 * (by ID), and how it's lit and lined. take is the staging's take it's of. There's a body for every pose someone can be
 * put in, in use or not: standing, sitting on each of the seats, which are parts by their place in them with how high
 * their tops are, and sitting at chair_height, for where there's none. extra_colour is the one every extra is drawn in,
 * and unplaced are the bible's props the staging doesn't place, each as the box it is when it's first placed.
 */
export type StagingParts = {
  take: number;
  room: { size: Point; walls: string; ceiling: string; floor: string };
  parts: SetPart[];
  bodies: { pose: "standing" | "sitting"; seat_height: number; parts: BodyPart[] }[];
  shots: Record<string, StagedPerson[]>;
  seats: { part: number; height: number }[];
  chair_height: number;
  extra_colour: string;
  unplaced: BoxPart[];
  look: {
    background: string;
    light: { sky: number; ground: number; side: number; direction: Point };
    edges: { degrees: number; colour: string; room_colour: string };
  };
};

/** What there is to draw of a location's set alone, with no one in it; take is the set's take it's of. */
export type LocationParts = Pick<StagingParts, "take" | "room" | "parts" | "look">;

/** What there is to draw of a location's set in use; 409 while it has none. */
export function getSetParts(token: string, projectId: string, location: string): Promise<LocationParts> {
  return request(`${setPath(projectId, location)}/parts`, { token });
}

/**
 * A piece of a location's set: a box, or an upright cylinder (its size's first two are its diameter), by its middle, its
 * size before it's turned (clockwise seen from above), its color, and whether it's lit from inside (glow). Its name says
 * what it is, which the image model is told.
 */
export type SetShape = {
  name: string;
  kind: "box" | "cylinder";
  size: Point;
  center: Point;
  turn: number;
  colour: string;
  glow: boolean;
};

/**
 * A picture on a wall of a location's set (front: the entrance's), cut out of one of the location's reference images
 * (image: by ID, "main" for the main one) at crop, as a WallPicture's. at is its middle, on the wall, and size its width
 * and height; glow: whether it's lit. No two of a set have the same name.
 */
export type SetSign = {
  name: string;
  wall: "left" | "right" | "back" | "front";
  at: Point;
  size: [number, number];
  image: string;
  crop: [number, number, number, number];
  glow: boolean;
};

/**
 * A location's set, as its takes have it: the room and its colors, the shapes in it, the signs on its walls, where the
 * cameras of the location's reference images stood, and what the place looks like in words. What there is to draw of it
 * is in LocationParts.
 */
export type LocationSet = {
  room: { width: number; depth: number; height: number };
  surfaces: { walls: string; ceiling: string; floor: string };
  shapes: SetShape[];
  signs: SetSign[];
  cameras: ({ image: string } & StagingCamera)[];
  look: string;
};

const setPath = (projectId: string, location: string) =>
  `/projects/${encodeURIComponent(projectId)}/locations/${encodeURIComponent(location)}/set`;

/** The location's set in use, or null while it has none. */
export function getSet(token: string, projectId: string, location: string): Promise<LocationSet | null> {
  return request(setPath(projectId, location), { token });
}

/**
 * Saves a set changed by hand as a new take, in use; refused (409) when the take it was changed from isn't the one in use
 * any more.
 */
export function saveSet(token: string, projectId: string, location: string, set: LocationSet, take: number): Promise<void> {
  return request(`${setPath(projectId, location)}?take=${take}`, { method: "PUT", token, body: set });
}

/**
 * What saving a set would do: what it puts out of date in every scene, each with why where that can be told ("Mara has no
 * seat there any more", of a staging), and about what making that again costs, without what isn't known of that (unknown:
 * of how many). take: the location's set in use, by take number, or null while it has none.
 */
export type SetCheck = {
  out_of_date: (Dependent & { why: string | null })[];
  cost: number;
  unknown: number;
  currency: string;
  take: number | null;
};

/** What saving a set changed by hand would do (see SetCheck); saves nothing. */
export function checkSet(token: string, projectId: string, location: string, set: LocationSet): Promise<SetCheck> {
  return request(`${setPath(projectId, location)}/check`, { method: "POST", token, body: set });
}

/** Adds a file made elsewhere as a new take, in use from then on; a sound's length is read from it. */
export function uploadTake(token: string, projectId: string, slot: SlotRef, file: Blob, fileName: string): Promise<Slot> {
  const body = new FormData();
  body.set("file", file, fileName);
  return request(`${slotPath(projectId, slot)}/takes${slotQuery(slot)}`, { method: "POST", token, body });
}

/**
 * Queues a new take of an image or video output, made from its take changed as described, with takes of other images
 * as references; in use once made.
 */
export function changeTake(
  token: string,
  projectId: string,
  slot: SlotRef,
  take: number,
  change: string,
  references: TakeInput[] = [],
): Promise<Job> {
  const body = { take, change, references };
  return request(`${slotPath(projectId, slot)}/changes${slotQuery(slot)}`, { method: "POST", token, body });
}

/**
 * Cuts a new take of a shot's keyframe or end frame out of its take where the crop is drawn, at the project's aspect
 * ratio, without a model; it's in use at once.
 */
export function cropTake(token: string, projectId: string, slot: SlotRef, take: number, crop: CropBox): Promise<Slot> {
  const body = { take, crop };
  return request(`${slotPath(projectId, slot)}/crops${slotQuery(slot)}`, { method: "POST", token, body });
}

/**
 * Queues a new take of the scene's script, made from its take with the shots chosen (by ID; every shot with null)
 * rewritten by the text model as described, or without words, to keep to the project's rules; keepAsRule adds the
 * words to the project's rules first; ifCurrent has it made only if the take is still in use, and up to date, when its
 * turn comes. In use once made.
 */
export function changeScript(
  token: string,
  projectId: string,
  scene: number,
  take: number,
  change: string,
  shots: string[] | null,
  keepAsRule: boolean,
  ifCurrent = false,
): Promise<Job> {
  const body = { take, change, shots, keep_as_rule: keepAsRule, if_current: ifCurrent };
  return request(`${scenesPath(projectId)}/${scene}/slots/script/changes`, { method: "POST", token, body });
}

/** The images a change of one of the output's takes can send as references. */
export function getChangeReferences(token: string, projectId: string, slot: SlotRef): Promise<ChangeReferences> {
  return request(`${slotPath(projectId, slot)}/change-references${slotQuery(slot)}`, { token });
}

/** The scene's outputs made from this one, with a take in use: what another take of it puts out of date. */
export function getDependents(token: string, projectId: string, slot: SlotRef): Promise<Dependent[]> {
  return request(`${slotPath(projectId, slot)}/dependents${slotQuery(slot)}`, { token });
}

/**
 * Where lip sync finds a dialogue shot's speaker on the picture they'd be marked on (its keyframe in use, or its video's
 * first frame), by their reference images, as it does in each frame of the video when they aren't marked: their name,
 * the picture and its take, and the face's box as fractions of the picture (left, top, width, height), or null with a
 * message saying why it isn't found.
 */
export type FoundSpeaker = {
  speaker: string | null;
  picture: "keyframe" | "video";
  take: number | null;
  box: [number, number, number, number] | null;
  message: string | null;
};

/** Where lip sync finds the speaker of the shot of a lip sync output (see FoundSpeaker). */
export function getFoundSpeaker(token: string, projectId: string, slot: SlotRef): Promise<FoundSpeaker> {
  return request(`${slotPath(projectId, slot)}/speaker${slotQuery(slot)}`, { token });
}

/**
 * Where a cropped shot's keyframe is placed around its characters on the keyframe it's cut out of, as a run places it
 * when the user hasn't drawn it: the shot it's cut out of (source) and its keyframe take in use, and the box as
 * fractions of that keyframe (left, top, width, height), or null with a message saying why it can't be placed.
 */
export type FoundCrop = {
  source: string;
  take: number | null;
  box: [number, number, number, number] | null;
  message: string | null;
};

/** Where a cropped shot's keyframe is placed (see FoundCrop); slot: the shot's keyframe. */
export function getFoundCrop(token: string, projectId: string, slot: SlotRef): Promise<FoundCrop> {
  return request(`${slotPath(projectId, slot)}/crop${slotQuery(slot)}`, { token });
}

/** What one of a scene's outputs and each of its takes cost, and what another take costs. */
export function getOutputCosts(token: string, projectId: string, slot: SlotRef): Promise<OutputCosts> {
  return request(`${slotPath(projectId, slot)}/costs${slotQuery(slot)}`, { token });
}

/** What a scene, its shots and each output have cost, and are expected to cost. */
export function getSceneCosts(token: string, projectId: string, scene: number): Promise<SceneCosts> {
  return request(`${scenesPath(projectId)}/${scene}/costs`, { token });
}

/** What a project, each scene and its reference images have cost, and are expected to cost. */
export function getProjectCosts(token: string, projectId: string): Promise<ProjectCosts> {
  return request(`/projects/${encodeURIComponent(projectId)}/costs`, { token });
}

/** Queues a run of the scene; poll the job, or the project's jobs, to follow it. */
export function queueSceneJob(token: string, projectId: string, scene: number, run: RunRequest): Promise<Job> {
  return request(`${scenesPath(projectId)}/${scene}/jobs`, { method: "POST", token, body: run });
}

/**
 * Where the whole film's outputs stand, its captions before its video: none when the project's workflow doesn't put its
 * scenes together as one. While one needs work, waits_for lists the scenes' assembled videos that aren't done.
 */
export function getFilm(token: string, projectId: string): Promise<SlotStatus[]> {
  return request(`/projects/${encodeURIComponent(projectId)}/film`, { token });
}

/** Queues a job that makes what the whole film needs: refused (409) naming the scenes that aren't put together. */
export function queueFilm(token: string, projectId: string): Promise<Job> {
  return request(`/projects/${encodeURIComponent(projectId)}/film/jobs`, { method: "POST", token });
}

/**
 * The project's jobs, oldest first: those in one of statuses, or every one. signal: ends the call when it aborts (see
 * request), for a caller that can't wait as long as the API takes.
 */
export function listJobs(
  token: string,
  projectId: string,
  statuses: JobStatus[] = [],
  signal?: AbortSignal,
): Promise<Job[]> {
  const filter = statuses.length ? `?${new URLSearchParams(statuses.map((status) => ["status", status]))}` : "";
  return request(`/projects/${encodeURIComponent(projectId)}/jobs${filter}`, { token, signal });
}

/** A job by its ID. signal: as for listJobs. */
export function getJob(token: string, jobId: number, signal?: AbortSignal): Promise<Job> {
  return request(`/jobs/${jobId}`, { token, signal });
}

/** Cancels a queued job, or stops a running one once the targets it's working on finish. */
export function cancelJob(token: string, jobId: number): Promise<Job> {
  return request(`/jobs/${jobId}/cancel`, { method: "POST", token });
}

/**
 * A file of a project as the API serves it (a reference image's take, a track, a voice recording), by its path under
 * /projects/, for the browser to load through the client: the API's response as it is, errors included. range: the
 * browser's Range header, so audio can be played from any point.
 */
export function fetchProjectFile(token: string, path: string, range: string | null): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  if (range) headers.Range = range;
  return fetch(`${API_URL}/projects/${path}`, { headers, cache: "no-store" });
}

/** must_match is for props only: a real object whose reference image is uploaded, never generated. */
export function addBibleEntry(
  token: string,
  projectId: string,
  kind: EntryKind,
  entry: { name: string; description: string; must_match?: boolean },
): Promise<BibleEntry> {
  return request(`/projects/${encodeURIComponent(projectId)}/${kind}s`, { method: "POST", token, body: entry });
}

/** Adds the image as a new take of an entry's reference image: its main one, or with image, an extra one. */
export function uploadReferenceImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  png: Uint8Array,
  image?: string,
): Promise<unknown> {
  const body = new FormData();
  body.set("file", new Blob([png as Uint8Array<ArrayBuffer>], { type: "image/png" }), `${assetId}.png`);
  const path = `${assetPath(projectId, kind, assetId)}/takes`;
  return request(image ? `${path}?image=${encodeURIComponent(image)}` : path, { method: "POST", token, body });
}

/**
 * A reference image besides an entry's main one; its ID is made from its label. description: what it shows in full,
 * in place of the entry's description, or empty to use the entry's.
 */
export type ExtraImage = { id: string; label: string; description: string };

/** Adds a reference image besides the entry's main one, labelled with what it shows; its takes come next. */
export function addExtraImage(
  token: string,
  projectId: string,
  kind: EntryKind,
  assetId: string,
  label: string,
  description = "",
): Promise<ExtraImage> {
  const path = `${assetPath(projectId, kind, assetId)}/images`;
  return request(path, { method: "POST", token, body: { label, description } });
}

/** Adds music, a sound effect or ambience of the project's own; the API reads its format and length. */
export function uploadTrack(
  token: string,
  projectId: string,
  track: { name: string; description: string; kind: TrackKind; owner: { kind: EntryKind; id: string } | null },
  file: Blob,
  fileName: string,
): Promise<Track> {
  const body = new FormData();
  body.set("name", track.name);
  body.set("description", track.description);
  body.set("kind", track.kind);
  if (track.owner) {
    body.set("owner_kind", track.owner.kind);
    body.set("owner_id", track.owner.id);
  }
  body.set("file", file, fileName);
  return request(`/projects/${encodeURIComponent(projectId)}/tracks`, { method: "POST", token, body });
}

export function addDocument(
  token: string,
  projectId: string,
  document: { name: string; text: string },
): Promise<Document> {
  return request(`/projects/${encodeURIComponent(projectId)}/documents`, { method: "POST", token, body: document });
}

/** Sets a character's voice on a speech platform. */
export function setCharacterVoice(
  token: string,
  projectId: string,
  characterId: string,
  platform: string,
  voiceId: string,
): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/characters/${encodeURIComponent(characterId)}/voices`;
  return request(`${path}/${encodeURIComponent(platform)}`, { method: "PUT", token, body: { voice_id: voiceId } });
}

/** Sets the narrator's voice on a speech platform. */
export function setNarratorVoice(token: string, projectId: string, platform: string, voiceId: string): Promise<void> {
  const path = `/projects/${encodeURIComponent(projectId)}/narrator/voices/${encodeURIComponent(platform)}`;
  return request(path, { method: "PUT", token, body: { voice_id: voiceId } });
}

/**
 * Clones a character's (or, with null, the narrator's) voice from a recording, with the project's speech model; the
 * new voice becomes theirs. consent: the user confirmed they have the speaker's permission.
 */
export function cloneVoice(
  token: string,
  projectId: string,
  characterId: string | null,
  recording: Blob,
  fileName: string,
  consent: boolean,
): Promise<ClonedVoice> {
  const body = new FormData();
  body.set("file", recording, fileName);
  body.set("consent", String(consent));
  const speaker = characterId === null ? "narrator" : `characters/${encodeURIComponent(characterId)}`;
  return request(`/projects/${encodeURIComponent(projectId)}/${speaker}/voice-sample`, { method: "PUT", token, body });
}

export function getProjectRules(token: string): Promise<ProjectRules> {
  return request("/project-rules", { token });
}

/** The models a client runs, of one type or of every type; one that can't run now says why (unavailable). */
export function listModels(token: string, type?: string): Promise<Model[]> {
  return request(type ? `/models?type=${encodeURIComponent(type)}` : "/models", { token });
}

/** The models no client runs, which GET /models leaves out: a type's default can be one, and says why (unavailable). */
export function listUnofferedModels(token: string): Promise<Model[]> {
  return request("/models/unavailable", { token });
}

/** The model new projects take for each type, every type in turn. */
export function getDefaultModels(token: string): Promise<DefaultModel[]> {
  return request("/settings/default-models", { token });
}

/** Makes a model the one new projects take for its type; existing projects keep theirs. */
export function setDefaultModel(token: string, type: ModelType, model: ApiModelChoice): Promise<DefaultModel> {
  return request(`/settings/default-models/${encodeURIComponent(type)}`, { method: "PUT", token, body: model });
}

/** Every platform that takes an API key, with whether it has one. */
export function listApiKeys(token: string): Promise<ApiKeyInfo[]> {
  return request("/settings/keys", { token });
}

/** Sets a platform's API key, replacing the one before. */
export function setApiKey(token: string, platform: string, key: string): Promise<ApiKeyInfo> {
  return request(`/settings/keys/${encodeURIComponent(platform)}`, { method: "PUT", token, body: { key } });
}

/** Removes a platform's API key. */
export function deleteApiKey(token: string, platform: string): Promise<void> {
  return request(`/settings/keys/${encodeURIComponent(platform)}`, { method: "DELETE", token });
}

/** Asks the provider whether it takes the platform's saved key, or key when given. */
export function testApiKey(token: string, platform: string, key?: string): Promise<KeyTest> {
  const path = `/settings/keys/${encodeURIComponent(platform)}/test`;
  return request(path, { method: "POST", token, body: key === undefined ? {} : { key } });
}

/** Every platform's billing and its models' rates: the list's, this deployment's and those in use. */
export function getPrices(token: string): Promise<PriceTable> {
  return request("/settings/prices", { token });
}

/** Sets a platform's billing and plan, over the list's. */
export function setPlatformPrices(token: string, platform: string, plan: Partial<PlanEntry>): Promise<void> {
  return request(`/settings/prices/platforms/${encodeURIComponent(platform)}`, { method: "PUT", token, body: plan });
}

/** Goes back to the list's billing and plan. */
export function resetPlatformPrices(token: string, platform: string): Promise<void> {
  return request(`/settings/prices/platforms/${encodeURIComponent(platform)}`, { method: "DELETE", token });
}

/** Sets a model's rates for a billing, by meter, per one unit; none go back to the list's. */
export function setModelRates(
  token: string,
  platform: string,
  modelId: string,
  billing: Billing,
  rates: Record<string, number>,
): Promise<void> {
  const path = `/settings/prices/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}`;
  return request(path, { method: "PUT", token, body: { billing, rates } });
}

/** Goes back to the list's rates for a model, for every billing. */
export function resetModelRates(token: string, platform: string, modelId: string): Promise<void> {
  const path = `/settings/prices/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}`;
  return request(path, { method: "DELETE", token });
}

/** The plans of platforms billed by allowance or whose providers report one; can ask the providers. */
export function getPlans(token: string): Promise<PlanInfo[]> {
  return request("/settings/plans", { token });
}

/** A platform's plan, asking its provider again. */
export function checkPlan(token: string, platform: string): Promise<PlanInfo> {
  return request(`/settings/plans/${encodeURIComponent(platform)}/check`, { method: "POST", token });
}

/** The groups' limits and every other model's. */
export function getLimits(token: string): Promise<LimitTable> {
  return request("/settings/limits", { token });
}

/** A limit's path: a group's by its name, a model's by "platform/id". */
function limitPath(name: string): string {
  const [platform, ...id] = name.split("/");
  return id.length
    ? `/settings/limits/models/${encodeURIComponent(platform)}/${encodeURIComponent(id.join("/"))}`
    : `/settings/limits/groups/${encodeURIComponent(name)}`;
}

/** Sets a group's or a model's limit: the fields given, over the list's. */
export function setLimit(token: string, name: string, fields: Partial<LimitFields>): Promise<void> {
  return request(limitPath(name), { method: "PUT", token, body: fields });
}

/** Goes back to the list's limit. */
export function resetLimit(token: string, name: string): Promise<void> {
  return request(limitPath(name), { method: "DELETE", token });
}

/** The voices a speech model offers. */
export function listVoices(token: string, platform: string, modelId: string): Promise<Voice[]> {
  return request(`/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}/voices`, { token });
}

/** A short line spoken in one of a speech model's voices; it runs the model. */
export function speakVoiceSample(token: string, platform: string, modelId: string, voiceId: string): Promise<VoiceSample> {
  const path = `/models/${encodeURIComponent(platform)}/${encodeURIComponent(modelId)}/voices/${encodeURIComponent(voiceId)}/sample`;
  return request(path, { method: "POST", token });
}

/** Asks the model for a value for one field of a project being created or edited; the API saves nothing. */
export function suggest(token: string, suggestion: SuggestionRequest): Promise<Suggestion> {
  return request("/suggestions", { method: "POST", token, body: suggestion });
}
