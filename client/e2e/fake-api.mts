// A stand-in for the Mythra API (server/api) that the client calls, so the end-to-end tests need no database.
// It keeps what the client relies on: status codes, detail messages, the 12-character minimum, ending other
// sessions on a password change, and IDs made from names. The real routes are tested with pytest.
//
// Tests set it up with POST /__reset {"users": [{username, password, must_change_password}], "failUploads"?, "demo"?,
// "rules"?, "free"?, "gaps"?} (demo: what a guest may use, as GET /deployment says, to be a public demo, whose guests
// "Try the demo" starts; rules: values GET /project-rules answers with in place of its own, such as a smaller
// max_upload_bytes or other words for the states; "free": models whose takes cost nothing, by name; "gaps": by step,
// what the price of its takes leaves out), make uploads fail later with POST /__fail-uploads, or a step's next change
// of model with POST /__fail-model/<step>, or a job's next cancel, as when the API itself fails (a 500), with POST
// /__fail-cancel/<job>, say what a project's scenes' scripts use with POST /__script-uses/<project> (a list as GET
// /projects/<project>/script-uses returns it), and read what the client created (and the suggestions it asked for, and
// the files it sent as takes) with GET /__state. Projects can also be listed, read and edited, as the home and edit
// pages do.
//
// Scenes run a pretend pipeline: the steps of PROJECT_RULES, with a fixed script, each output made as one take. Jobs
// wait until a test moves them on: POST /__jobs/start starts the first queued one, /__jobs/finish finishes the running
// one (starting it first if none runs), making everything it covers, and /__jobs/fail {"reason"} fails it at what it's
// making, for that reason, told whole in its error and in parts in its failure, as the real API tells it. A running job
// asked to cancel makes only what it's making when finished, and ends cancelled if that left anything of it unmade,
// succeeded otherwise, as the real worker ends one. Nothing happens by time, so the tests are the same every run.
// Run with: PORT=4010 node e2e/fake-api.mts
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";

// As the real GET /project-rules returns them: the client's unit tests use the same, without the steps of a project
// staged in 3D (its set, staging and plates), which come before the keyframe.
import { RULES } from "../src/test/rules.ts";

const STAGING_STEPS = [
  { name: "set", label: "Set", scope: "asset", model_type: "text", media: "layout", uploadable: false, changeable: true, croppable: false, settings: ["needed"], frame: null, from_picture: false },
  { name: "staging", label: "Staging", scope: "place", model_type: "text", media: "layout", uploadable: false, changeable: true, croppable: false, settings: ["needed"], frame: null, from_picture: false },
  { name: "plate", label: "Plate", scope: "shot", model_type: "image", media: "image", uploadable: true, changeable: true, croppable: false, settings: [], frame: null, from_picture: false },
] as const;
// The staged scene that the server's drawing and the browser's are both held to (server/tests/stage_scene.py): a set of
// Mara's lighthouse, two shots staged in it, and what there is to draw of them. The fake's stagings are that one.
type FakeCamera = { position: number[]; look_at: number[]; vertical_fov: number };
type FakePlaced = { character: string; position: number[]; facing?: number };
type FakeShotStaging = { camera: FakeCamera; moved: FakePlaced[]; doing: Record<string, string>; extras: string; add: string };
type FakeProp = { prop: string; size: number[]; center: number[]; turn?: number; colour?: string };
type FakeStaging = { location: string; cast: FakePlaced[]; extras: object[]; props: FakeProp[]; shots: Record<string, FakeShotStaging> };
type FakeShape = { name: string; kind: string; size: number[]; center: number[]; turn?: number; colour: string; glow?: boolean };
type FakeSet = {
  room: { width: number; depth: number; height: number };
  surfaces: { walls: string; ceiling: string; floor: string };
  shapes: FakeShape[];
  signs: { name: string; wall: string; at: number[]; size: number[]; image?: string; glow?: boolean }[];
  cameras: object[];
  look: string;
};
const STAGE: {
  inputs: { set: Omit<FakeSet, "cameras" | "look">; staging: Omit<FakeStaging, "shots"> & { shots: Record<string, Partial<FakeShotStaging> & { camera: FakeCamera }> } };
  parts: {
    room: { size: number[] };
    look: object;
    parts: { kind: string; name: string; center: number[]; image?: string | null; prop?: string | null }[];
    shots: Record<string, { character: string | null }[]>;
  };
} = JSON.parse(readFileSync(new URL("../../server/tests/stage_scene.json", import.meta.url), "utf8"));
const KEYFRAME_AT = RULES.steps.findIndex((step) => step.name === "keyframe");
const PROJECT_RULES = {
  ...RULES,
  steps: [...RULES.steps.slice(0, KEYFRAME_AT), ...STAGING_STEPS, ...RULES.steps.slice(KEYFRAME_AT)],
  model_steps: { ...RULES.model_steps, set: "text", staging: "text", plate: "image" },
};

type User = {
  id: number;
  username: string;
  password: string;
  must_change_password: boolean;
  // A guest's: when they're deleted.
  expires_at?: string;
};
// seed: of its reference images, over the project's image seed.
type Entry = { id: string; name: string; description: string; must_match?: boolean; seed: number | null };
type Track = {
  id: string;
  name: string;
  description: string;
  kind: string;
  owner: { kind: string; id: string } | null;
  file: string;
  bytes: number;
};
type Document = { id: string; name: string; text: string };
type DraftEntry = { name: string; description: string; must_match?: boolean };
type DraftTrack = { name: string; description: string; kind: string; seconds: number };
type Draft = { characters: DraftEntry[]; locations: DraftEntry[]; props: DraftEntry[]; tracks: DraftTrack[] };
type Suggestion = {
  field: string;
  draft: Draft;
  entry?: { kind: "character" | "location" | "prop"; index: number };
  track?: number;
  models?: Record<string, { platform: string; model_id: string }>;
  seed?: number;
};
type FakeGraphic = { id: string; name: string; width: number; height: number; content_hash: string };
type Project = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspect_ratio: string;
  loudness: string;
  workflow: string;
  workflowChoices: Record<string, string>;
  characters: Entry[];
  locations: Entry[];
  props: Entry[];
  tracks: Track[];
  graphics: FakeGraphic[];
  documents: Document[];
  // What every script keeps to, in order.
  rules: string[];
  // Model type -> the model chosen for it.
  models: Record<string, { platform: string; model_id: string }>;
  // Model type -> the seed of everything its model makes.
  seeds: Record<string, number>;
  // "character/<id>" or "narrator" -> platform -> voice ID.
  voices: Record<string, Record<string, string>>;
  // "character/<id>" or "narrator" -> the recording its voice was cloned from.
  voiceSamples: Record<string, { file: string; bytes: number; consent: boolean }>;
  // "<kind>/<id>" -> its extra images.
  extraImages: Record<string, { id: string; label: string; description: string }[]>;
  // "<kind>/<id>", or "<kind>/<id>/<image>" for an extra image -> the uploaded reference image.
  images: Record<string, { bytes: number; png: boolean }>;
  // A location's ID -> the takes of its set, for a project staged in 3D; the last is in use.
  sets?: Record<string, { source: string; content: FakeSet }[]>;
  // The locations whose set is turned off.
  setsOff?: string[];
};

// What the API keeps of a project besides what /__state shows: when it was created, its saves, the model of each
// step, and the files uploaded, by "<kind>/<id>[/<image>]" for reference images, "track/<id>" and "voice/<speaker>".
type Kept = {
  created: string;
  // Whether a guest created it, whose projects are deleted at once.
  guests: boolean;
  version: number;
  steps: Record<string, { platform: string; model_id: string }>;
  scriptUses: object[];
};
type Files = Record<string, { data: Buffer; type: string }>;

let users = new Map<string, User>();
// Session token -> username. Tokens count up, so runs are the same every time.
let sessions = new Map<string, string>();
let tokensIssued = 0;
let projects = new Map<string, Project>();
let kept = new Map<string, Kept & { files: Files }>();
// The projects in the trash, by ID, in the order they were deleted, with what was spent on each.
let trashedProjects = new Map<string, { project: Project; spent: number }>();
// The IDs of the projects that were deleted for good, which no project is given again.
let deletedProjects: string[] = [];
let failUploads = false;
// The models whose takes cost nothing, as a local model's do, and by step, what the price of its takes leaves out.
let free: string[] = [];
let gaps: Record<string, string> = {};
// The step whose next change of model is refused, once.
let failModel: string | null = null;
// The jobs, by ID, whose next cancel fails as the API itself failing would, once each.
let failCancels = new Set<number>();
// What a guest may use when this is a public demo, as GET /deployment gives it; null otherwise.
let demo: Record<string, number> | null = null;
// What a test has GET /project-rules answer with in place of PROJECT_RULES' own values, such as a smaller upload.
let rules: Record<string, unknown> = {};
// When every guest expires: fixed, so the tests are the same every run.
const GUEST_EXPIRES_AT = "2099-01-01T00:00:00Z";
// A model of another platform than the mock's (here the fake's), in a demo, as the real API words it.
const NOT_IN_DEMO = "Not in this demo: only the mock models run here";
// The bodies of POST /suggestions, in order.
let suggestions: Suggestion[] = [];
// The speech models whose voices were listed, as "<platform>/<id>", in order.
let voiceLists: string[] = [];
// Every PUT /projects/{id}/workflow, in order.
let workflowChanges: { project: string; workflow: string; choices: Record<string, string> }[] = [];
// The voices whose sample lines were spoken, as "<platform>/<id>/<voice>", in order.
let spokenSamples: string[] = [];
// Every file sent as a take of a scene's output, in order.
let uploads: { output: string; name: string; bytes: number }[] = [];
// Each project's scenes, by number.
let scenes = new Map<string, Map<number, FakeScene>>();
// The scenes in each project's trash, by number, in the order they were deleted.
let trash = new Map<string, Map<number, FakeScene>>();
// How long each has left there, as a project in the trash has, however long ago it was deleted: halfway through its
// first day.
const TRASHED_FOR = 29.5 * 24 * 60 * 60 * 1000;
// The highest number of a scene of each project that was deleted for good, which no scene is given again.
let lastDeleted = new Map<string, number>();
// Every job, in the order it was queued.
let jobs: FakeJob[] = [];
// Each project's own outputs (the whole film's), by step.
let filmSlots = new Map<string, Record<string, FakeSlot>>();
// The default model of each type, as "<platform>/<id>", which the settings page changes.
// Set from MODELS once they're defined, below, and again by each reset.
let defaults: Record<string, string> = {};
// The API keys set on the settings page, by platform: only their last characters, as the real API keeps them shown.
let apiKeys: Record<string, { hint: string | null; updated_at: string }> = {};
// This deployment's own prices and limits, as the settings page saved them: platforms' entries, models' rates by billing
// ("platform/id"), and limits by group or model.
let ownPlatforms: Record<string, Record<string, unknown>> = {};
let ownRates: Record<string, Record<string, Record<string, number>>> = {};
let ownLimits: Record<string, Record<string, number>> = {};

// The models that can run. Those that aren't the default of their type are there to be chosen instead.
const MODELS = [
  {
    platform: "fake", id: "fake-image", type: "image", aspect_ratios: ["1:1", "16:9"], is_default: true,
    supports_seed: true, max_reference_images: 4,
  },
  {
    platform: "fake", id: "fake-image-wide", type: "image", aspect_ratios: ["16:9", "21:9"], is_default: false,
    max_reference_images: 2,
  },
  {
    ...{ platform: "fake", id: "fake-video", type: "video", aspect_ratios: ["16:9", "9:16", "1:1"], is_default: true },
    ...{ supports_sound: true, supports_first_frame: true, supports_last_frame: true, max_change_seconds: 10 },
  },
  {
    ...{ platform: "fake", id: "fake-speech", type: "speech", aspect_ratios: [], is_default: true },
    ...{ supports_voice_cloning: true, default_voice: "plain", has_voices: true },
  },
  {
    ...{ platform: "other", id: "basic-speech", type: "speech", aspect_ratios: [], is_default: false },
    ...{ supports_voice_cloning: false, default_voice: null, has_voices: true },
  },
  { platform: "fake", id: "fake-music", type: "music", aspect_ratios: [], is_default: true, max_seconds: 120 },
  { platform: "fake", id: "fake-sound", type: "sound", aspect_ratios: [], is_default: true, max_seconds: 30 },
  // A provider's model, which can only run once its platform's key is set.
  { platform: "keyed", id: "keyed-video", type: "video", aspect_ratios: ["16:9"], is_default: false },
];
// Models their client dropped, each of which the catalog keeps only while it's the default of its type.
const DROPPED_MODELS = [["fake-video", "old-video"], ["fake-speech", "old-voice"]].map(([like, id]) => (
  { ...MODELS.find((model) => model.id === like)!, platform: "gone", id, is_default: false }
));
// The platforms that take an API key, as GET /settings/keys lists them.
const KEY_PLATFORMS = [{ platform: "keyed", provider: "Keyed", note: "A test key" }];
// The key the fake provider takes when one is tested.
const GOOD_KEY = "good-key-1234";
// The list prices, as server/model_prices.toml gives them: the keyed platform per use, the fake one fake.
const LIST_PLATFORMS: Record<string, { billing: string }> = { keyed: { billing: "per_use" }, fake: { billing: "fake" } };
const LIST_RATES: Record<string, Record<string, number>> = { "keyed/keyed-video": { seconds: 0.1 } };
// The list limits, as server/model_limits.toml gives them.
const LIST_GROUPS: Record<string, { models: string[]; at_once: number }> = {
  gpu: { models: ["fake/fake-image", "fake/fake-video"], at_once: 1 },
};
// The types the settings page lists, in the API's order (ModelType).
const MODEL_TYPES = ["text", "image", "video", "speech", "music", "sound", "lipsync"];

function initialDefaults(): Record<string, string> {
  return Object.fromEntries(MODELS.filter((model) => model.is_default).map((model) => [model.type, modelName(model)]));
}

function modelName(model: { platform: string; id: string }): string {
  return `${model.platform}/${model.id}`;
}

defaults = initialDefaults();

/** The models as GET /models lists them, each the default of its type or not, as the settings say. */
function listedModels(type?: string) {
  return MODELS.filter((model) => !type || model.type === type).map((model) => {
    const notInDemo = demo && model.platform !== "fake";
    const unavailable = notInDemo ? NOT_IN_DEMO : keyProblem(model.platform);
    return {
      ...model,
      is_default: defaults[model.type] === modelName(model),
      unavailable,
      unavailable_kind: notInDemo ? "not_run" : unavailable === null ? null : "api_key",
    };
  });
}

/** The models no client runs, as GET /models/unavailable lists them: the dropped ones, while they're defaults. */
function unofferedModels() {
  return DROPPED_MODELS.filter((model) => defaults[model.type] === modelName(model)).map((model) => (
    { ...model, is_default: true, unavailable: `No client runs ${modelName(model)} any more`, unavailable_kind: "no_client" }
  ));
}

/** The model that's the default of a type, one no client runs too. */
function defaultModel(type: string) {
  return [...listedModels(type), ...unofferedModels()].find((model) => model.type === type && model.is_default);
}

/** Why a platform's models can't run for want of a key, as the real API words it; null when they can. */
function keyProblem(platform: string): string | null {
  const declared = KEY_PLATFORMS.find((each) => each.platform === platform);
  return declared && !apiKeys[platform] ? `${declared.provider}'s API key isn't set. Add it in Settings to use its models.` : null;
}

/**
 * The model each step of a project's workflow would call, as GET /projects/{id}/models gives them: the step's own, or
 * its type's default, and none for a step with neither. Why it can't run goes by its platform, as the real API has it:
 * "closed" has no client any more, a demo runs only the fake's, and a provider's needs its key. A model that's only not
 * offered any more (the "gone" platform's) still runs.
 */
function projectStepModels(project: Project) {
  const steps = kept.get(project.id)!.steps;
  return resolvedWorkflow(project.workflow, project.workflowChoices).steps.flatMap((step) => {
    const type = PROJECT_RULES.model_steps[step as keyof typeof PROJECT_RULES.model_steps];
    const fallback = type && defaultModel(type);
    const choice = steps[step] ?? (fallback && { platform: fallback.platform, model_id: fallback.id });
    if (!type || !choice) return [];
    const { platform, model_id } = choice;
    let why: [string | null, string | null] = [keyProblem(platform), keyProblem(platform) && "api_key"];
    if (platform === "closed") why = [`No client runs ${platform}/${model_id} any more`, "no_client"];
    else if (demo && platform !== "fake") why = [NOT_IN_DEMO, "not_run"];
    return [{ step, platform, model_id, unavailable: why[0], unavailable_kind: why[1] }];
  });
}

/** Every platform that takes a key, as GET /settings/keys gives them. */
function keyInfos() {
  return KEY_PLATFORMS.map(({ platform, provider, note }) => ({
    platform,
    provider,
    note,
    is_set: platform in apiKeys,
    readable: platform in apiKeys,
    hint: apiKeys[platform]?.hint ?? null,
    updated_at: apiKeys[platform]?.updated_at ?? null,
    updated_by: platform in apiKeys ? "alice" : null,
    can_test: true,
  }));
}

/** The prices table, as GET /settings/prices gives it, worked out as the real API does. */
function priceTable() {
  const plan = (entry: Record<string, unknown>): Record<string, unknown> => ({
    plan_prices: {},
    plan_price: null,
    allowance: null,
    ...entry,
  });
  return {
    currency: "USD",
    unused: [],
    platforms: Object.entries(LIST_PLATFORMS).map(([platform, listed]) => {
      const own = ownPlatforms[platform] ?? null;
      const inUse = plan(own ?? listed);
      const billing = inUse.billing as string;
      return {
        platform,
        provider: KEY_PLATFORMS.find((each) => each.platform === platform)?.provider ?? "Fake",
        editable: !["free", "fake"].includes(listed.billing),
        file: plan(listed),
        own,
        plan: inUse,
        updated_at: own ? new Date(0).toISOString() : null,
        updated_by: own ? "alice" : null,
        problem: null,
        models: MODELS.filter((model) => model.platform === platform && platform === "keyed").map((model) => {
          const name = modelName(model);
          const mine = ownRates[name] ?? {};
          const fromList = listed.billing === billing ? (LIST_RATES[name] ?? {}) : {};
          const own = mine[billing] ?? {};
          return {
            model_id: model.id,
            type: model.type,
            own_billings: Object.keys(mine).sort(),
            updated_at: Object.keys(mine).length ? new Date(0).toISOString() : null,
            updated_by: Object.keys(mine).length ? "alice" : null,
            problem: null,
            meters: ["seconds"].map((meter) => ({
              meter,
              label: meter,
              per: 1,
              file: fromList[meter] ?? null,
              own: own[meter] ?? null,
              rate: own[meter] ?? fromList[meter] ?? null,
            })),
          };
        }),
      };
    }),
  };
}

// How many times the plans were asked for again (POST .../check), by platform.
let planChecks: Record<string, number> = {};

/** The plans of platforms billed by allowance, as GET /settings/plans gives them: the keyed provider reports one. */
function plans() {
  return Object.entries(ownPlatforms)
    .filter(([, own]) => own.billing === "allowance")
    .map(([platform, own]) => ({
      platform,
      provider: KEY_PLATFORMS.find((each) => each.platform === platform)?.provider ?? platform,
      billing: "allowance",
      ends_on: own.ends_on ?? null,
      reported: { name: "starter", allowance: 1000, used: 950, left: 50, renews_at: "2027-01-15T00:00:00Z", ends_at: null, read_seconds_ago: 0 },
      price: ((own.plan_prices as Record<string, number> | undefined)?.starter ?? own.plan_price ?? null) as number | null,
      report_error: null,
      warnings: [
        ...(own.ends_on ? [`The plan ends on ${own.ends_on}.`] : []),
        "Keyed reports 50 of 1,000 left; it renews on 2027-01-15.",
      ],
    }));
}

/** The limits table, as GET /settings/limits gives it. */
function limitTable() {
  const view = (name: string, models: string[], listed: { at_once: number } | null) => {
    const own = ownLimits[name] ?? null;
    const file = listed && { at_once: listed.at_once, per_minute: null, per_day: null };
    return {
      name,
      models,
      file,
      own,
      limit: { at_once: 1, per_minute: null, per_day: null, ...file, ...own },
      updated_at: own ? new Date(0).toISOString() : null,
      updated_by: own ? "alice" : null,
      problem: null,
    };
  };
  const grouped = new Set(Object.values(LIST_GROUPS).flatMap((group) => group.models));
  return {
    groups: Object.entries(LIST_GROUPS).map(([name, group]) => view(name, group.models, group)),
    models: MODELS.map(modelName).filter((name) => !grouped.has(name)).map((name) => view(name, [], null)),
    unused: [],
  };
}

function keyPlatform(platform: string) {
  const declared = KEY_PLATFORMS.find((each) => each.platform === platform);
  if (!declared) throw new HttpError(404, `No ${platform} client takes an API key`);
  return declared;
}

/** The default model of each type, as GET /settings/default-models gives them. */
function defaultModels() {
  return MODEL_TYPES.map((type) => ({
    type,
    model: defaultModel(type) ?? null,
  }));
}

// The steps a film runs, and which makes each kind of sound; only a film's scenes make a whole film (WHOLE_FILM).
const FILM_STEPS = [
  "script", "reference_image", "voice", "keyframe", "end_frame", "video", "lipsync", "sound_effect", "ambience", "music",
  "subtitles", "assembly",
];
const WHOLE_FILM = ["film_subtitles", "film"];
const FILM_SOUNDS = { line: "voice", effect: "sound_effect", ambience: "ambience", music: "music" };
// The steps a clip leaves out when its video makes all its sound: those that make sound on their own, and lip sync.
const SOUND_STEPS = ["voice", "lipsync", "sound_effect", "ambience", "music"];
// As the real GET /workflows returns them: the film, with a choice of how its sound effects are made, and the clip,
// with whether its video makes all its sound.
const WORKFLOWS = [
  {
    id: "film",
    name: "Film",
    description: "A film told in scenes, each cut together from shots.",
    names: { project: "film", projects: "films", scene: "scene", scenes: "scenes" },
    choices: [
      {
        id: "effects",
        label: "Sound effects",
        description: "",
        default: "separate",
        options: [
          { id: "separate", label: "Made on their own", description: "Each can be redone and edited on its own." },
          { id: "video", label: "Made with the video", description: "Part of the clip's sound." },
        ],
      },
      {
        id: "staging",
        label: "Staging",
        description: "",
        default: "script",
        options: [
          { id: "script", label: "From the script", description: "The image model decides where people stand." },
          { id: "three_d", label: "In 3D", description: "Each location gets a set, and each scene is staged in it." },
        ],
      },
    ],
  },
  {
    id: "clip",
    name: "Single clip",
    description: "Short clips, each a single shot without cuts.",
    names: { project: "series", projects: "series", scene: "clip", scenes: "clips" },
    // As the real clip has it: its video can make all its sound, which leaves out every step that makes sound.
    choices: [
      {
        id: "sound",
        label: "Sound",
        description: "",
        default: "separate",
        options: [
          { id: "separate", label: "Made on its own", description: "Each sound can be redone and edited on its own." },
          { id: "video", label: "Made with the video", description: "The video model makes the whole soundtrack." },
        ],
      },
    ],
  },
];

/** A workflow as GET /workflows/{id}/resolved returns it, with the options chosen (the defaults for the others). */
function resolvedWorkflow(id: string, choices: Record<string, string>) {
  const workflow = WORKFLOWS.find((each) => each.id === id);
  if (!workflow) throw new HttpError(400, `No workflow '${id}'`);
  const picked = Object.fromEntries(workflow.choices.map((choice) => [choice.id, choices[choice.id] ?? choice.default]));
  const effectsInVideo = picked.effects === "video";
  const soundInVideo = picked.sound === "video";
  const staged = picked.staging === "three_d";
  const steps = [...FILM_STEPS, ...(id === "film" ? WHOLE_FILM : [])]
    .flatMap((step) => (staged && step === "keyframe" ? [...STAGING_STEPS.map(({ name }) => name), step] : [step]))
    .filter((step) => !(effectsInVideo && step === "sound_effect"))
    .filter((step) => !(soundInVideo && SOUND_STEPS.includes(step)));
  return {
    ...{ id, name: workflow.name, description: workflow.description, names: workflow.names, choices: picked, steps },
    sounds: soundInVideo
      ? { line: "video", effect: "video", ambience: "video", music: "video" }
      : { ...FILM_SOUNDS, ...(effectsInVideo && { effect: "video" }) },
    picture: "video",
    speaking_step: soundInVideo ? "video" : "voice",
    // The types its steps use, as the real API works them out.
    model_types: PROJECT_RULES.model_types.filter((type) =>
      steps.some((step) => PROJECT_RULES.model_steps[step as keyof typeof PROJECT_RULES.model_steps] === type),
    ),
    optional_keyframes: false,
  };
}

// What fake-speech offers; "plain" is the platform's default voice.
const VOICES = [
  { id: "plain", name: "Plain", description: "A clear, neutral voice", sample_url: null, is_default: true },
  {
    id: "gravel",
    name: "Gravel",
    description: "A low, rough older voice",
    sample_url: "http://127.0.0.1:9/gravel.mp3",
    is_default: false,
  },
  { id: "warm", name: "Warm", description: "A calm storyteller", sample_url: null, is_default: false },
];
// Each speech model's voices, by "<platform>/<id>". basic-speech's platform has no default voice.
const VOICES_BY_MODEL: Record<string, typeof VOICES> = {
  "fake/fake-speech": VOICES,
  "gone/old-voice": VOICES,
  "other/basic-speech": [{ id: "basic", name: "Basic", description: "", sample_url: null, is_default: false }],
};
// 2.5 seconds of silence as a real MP3, a voice's sample line: MPEG-1 Layer III frames whose data is all zero.
const SILENT_MP3 = Buffer.concat(
  Array.from({ length: 96 }, () => Buffer.concat([Buffer.from([0xff, 0xfb, 0x10, 0xc4]), Buffer.alloc(100)])),
).toString("base64");
// A 4x4 PNG, the suggested image.
const SUGGESTED_IMAGE =
  "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEUlEQVR4nGM4sSoPjhiI4wAAEgEeATuJ/TIAAAAASUVORK5CYII=";
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

const publicUser = ({ id, username, must_change_password, expires_at }: User) => ({
  id,
  username,
  must_change_password,
  expires_at: expires_at ?? null,
});

/** The project as GET /projects/{id} returns it. */
function publicProject(project: Project) {
  const { id, title, premise, style, aspect_ratio, loudness, workflow, workflowChoices } = project;
  const { version, steps } = kept.get(id)!;
  const sample = (speaker: string) => (project.voiceSamples[speaker] ? { consent_by: "alice" } : null);
  const entries = (kind: string, list: Entry[]) =>
    list.map((entry) => ({ ...entry, extra_images: project.extraImages[`${kind}/${entry.id}`] ?? [] }));
  return {
    ...{ id, title, premise, style, aspect_ratio, loudness, version, model_choices: steps, seeds: project.seeds },
    ...{ workflow, workflow_choices: resolvedWorkflow(workflow, workflowChoices).choices },
    characters: entries("character", project.characters).map((character) => ({
      ...character,
      voices: project.voices[`character/${character.id}`] ?? {},
      voice_sample: sample(`character/${character.id}`),
    })),
    locations: entries("location", project.locations),
    props: entries("prop", project.props),
    tracks: project.tracks.map(({ id, name, description, kind, owner }) => ({
      ...{ id, name, description, kind, owner, duration_seconds: 1 },
    })),
    graphics: project.graphics.map((graphic) => ({ ...graphic, media_key: `${id}/graphics/${graphic.id}/graphic.png` })),
    documents: project.documents,
    rules: project.rules,
    narrator_voices: project.voices.narrator ?? {},
    narrator_voice_sample: sample("narrator"),
  };
}

/** Each step's model: the one chosen for its type, or else its type's default. */
function stepModels(models: Project["models"]): Kept["steps"] {
  return Object.fromEntries(
    Object.entries(PROJECT_RULES.model_steps).flatMap(([step, type]) => {
      const fallback = defaultModel(type);
      const choice = models[type] ?? (fallback && { platform: fallback.platform, model_id: fallback.id });
      return choice ? [[step, choice]] : [];
    }),
  );
}

function entriesOf(project: Project, kind: string): Entry[] {
  const entries = { character: project.characters, location: project.locations, prop: project.props }[kind];
  if (!entries) throw new HttpError(404, `No kind '${kind}'`);
  return entries;
}

function entryOf(project: Project, kind: string, id: string): Entry {
  const entry = entriesOf(project, kind).find((other) => other.id === id);
  if (!entry) throw new HttpError(404, `No ${kind} '${id}'`);
  return entry;
}

function fileOf(projectId: string, key: string): [number, { file: Buffer; type: string }] {
  const file = kept.get(projectId)?.files[key];
  if (!file) throw new HttpError(404, `No file for ${key}`);
  return [200, { file: file.data, type: file.type }];
}

// The ID made from a name, near enough to the real API's (server/production/ids.py) for the tests: what a-z and 0-9 can
// say of it, or else the kind and a few digits of its hash. A second name that makes the same ID is refused, where the
// real API compares the names and numbers the ID of another one.
function idOf(name: string, kind: string, separator = "_"): string {
  const id = name.toLowerCase().replace(/[^a-z0-9]+/g, separator).split(separator).filter(Boolean).join(separator);
  return id || `${kind}${separator}${createHash("sha256").update(name).digest("hex").slice(0, 6)}`;
}

// No parameter properties here: Node only strips types, it doesn't compile them.
class HttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function readBody(request: IncomingMessage): Promise<Buffer> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk as Buffer);
  return Buffer.concat(chunks);
}

async function readJson(request: IncomingMessage): Promise<Record<string, unknown>> {
  const body = await readBody(request);
  return body.length ? JSON.parse(body.toString()) : {};
}

/** The file a request sends as its form's "file", or null for a request without one, such as one with no body. */
async function sentFile(request: IncomingMessage): Promise<File | null> {
  const type = request.headers["content-type"] ?? "";
  if (!type.startsWith("multipart/form-data")) return null;
  const body = new Response(new Uint8Array(await readBody(request)), { headers: { "Content-Type": type } });
  const file = (await body.formData()).get("file");
  return file instanceof File ? file : null;
}

function send(response: ServerResponse, status: number, body?: unknown): void {
  response.writeHead(status, body === undefined ? {} : { "Content-Type": "application/json" });
  response.end(body === undefined ? undefined : JSON.stringify(body));
}

function tokenOf(request: IncomingMessage): string | undefined {
  return request.headers.authorization?.replace(/^Bearer /, "");
}

function userFor(request: IncomingMessage): User {
  const token = tokenOf(request);
  const username = token ? sessions.get(token) : undefined;
  const user = username ? users.get(username) : undefined;
  if (!user) throw new HttpError(401, "Not logged in, or the session expired");
  return user;
}

function projectOf(id: string): Project {
  const project = projects.get(id);
  if (!project) throw new HttpError(404, `No project '${id}'`);
  return project;
}

/** A project in the trash, to be restored or deleted for good, which one that isn't there can't be. */
function trashedProject(id: string): Project {
  const trashed = trashedProjects.get(id);
  if (!trashed) throw new HttpError(404, "That project isn't in the trash");
  return trashed.project;
}

/** Deletes a project in the trash for good, with all that's kept of it but its ID. */
function deleteForGood(id: string): void {
  trashedProjects.delete(id);
  for (const byProject of [kept, scenes, trash, lastDeleted, filmSlots]) byProject.delete(id);
  jobs = jobs.filter((job) => job.project_id !== id);
  deletedProjects.push(id);
}

// Scenes: a pretend pipeline over PROJECT_RULES.steps, enough for the scene pages.

type FakeTake = {
  number: number;
  content: Record<string, unknown> | null;
  prompt: string;
  source: string;
  duration_seconds: number | null;
  seed: number | null;
  model: string | null;
  inputs: { output: string; take: number }[] | null;
  left_out: { output: string; reason: string }[];
  created_at: string;
  // A keyframe's: how its shot was drawn by what the take counts as made from (drawnAs).
  drawnAs?: string;
};
type FakeSpeaker = { x: number; y: number; keyframe: number };
type FakeSlot = {
  takes: FakeTake[];
  selected: number | null;
  error: string | null;
  seed: number | null;
  settings: { speaker?: FakeSpeaker | null; needed?: boolean; crop?: { x: number; y: number; width: number } | null };
  stale: boolean;
  // A staging's: the shots that a run stages again, by ID, with why and what it changes, as its status says.
  restage?: { shots: string[]; why: string; changes: string } | null;
  // And whether its location's set has been made again since, and the take in use before it was turned off.
  setChanged?: boolean;
  beforeOff?: number | null;
};
type FakeEdge = { fade_seconds: number; black_seconds: number };
type FakeEffectEdit = {
  start_seconds: number | null;
  trim_start_seconds: number;
  trim_end_seconds: number;
  fade_out_seconds: number;
  gain_db: number;
  removed: boolean;
};
type FakeShotEdit = {
  trim_start_seconds: number;
  trim_end_seconds: number;
  line_start_seconds: number | null;
  line_gain_db: number;
  effects: Record<string, FakeEffectEdit>;
};
type FakeBedEdit = {
  start_seconds: number | null;
  end_seconds: number | null;
  offset_seconds: number;
  fade_in_seconds: number | null;
  fade_out_seconds: number | null;
  gain_db: number;
};
type FakeEditing = {
  opening: FakeEdge;
  ending: FakeEdge;
  cuts: Record<string, { kind: string; seconds: number }>;
  // By shot ID, then by the video take each edit belongs to.
  shots: Record<string, Record<string, FakeShotEdit>>;
  music: FakeBedEdit;
  ambience: FakeBedEdit;
  end_card: FakeEndCard | null;
};
type FakeEndCard = {
  graphic: string;
  over_seconds: number;
  after_seconds: number;
  fade_in_seconds: number;
  fade_out_seconds: number;
  size: number;
  position: string;
  background: string;
};
const UNPLACED: FakeBedEdit = {
  start_seconds: null, end_seconds: null, offset_seconds: 0, fade_in_seconds: null, fade_out_seconds: null, gain_db: 0,
};
// A fake voice take lasts this long.
const VOICE_SECONDS = 2.5;
type FakeScene = {
  number: number;
  // Where it comes in the story, those in the trash among the rest.
  position: number;
  direction: string | null;
  target_seconds: number | null;
  editing: FakeEditing;
  slots: Record<string, FakeSlot>;
  nextShot: number;
  nextEffect: number;
};
type FakeTarget = {
  scene: number | null;
  shot: string | null;
  effect: string | null;
  asset_kind: string | null;
  asset_id: string | null;
  image: string | null;
};
type FakeStatus = {
  step: string;
  target: FakeTarget;
  state: string;
  ready: boolean;
  takes: number;
  selected: number | null;
  message: string | null;
  seed: number | null;
  seed_from: string | null;
  needs: string | null;
  refusal: string | null;
  remade_after: { step: string; target: FakeTarget }[];
  settings: FakeSlot["settings"];
  waits_for: { step: string; target: FakeTarget }[];
  other_model: { made_by: string; now: string } | null;
  // What it's made from, by output key.
  made_from: string[];
  // While it's done: for a script, the sets of its places that it was written before.
  made_before: { step: string; target: FakeTarget }[];
  failed_again: boolean;
  run_changes: string | null;
};
type FakeShot = {
  id?: string;
  visual: string;
  camera: string;
  line: string;
  delivery?: string;
  line_start_seconds?: number;
  speaker: string | null;
  line_kind: string;
  characters: string[];
  location: string | null;
  props: string[];
  images: Record<string, string[]>;
  last_frame?: string;
  match_shot?: string | null;
  crop?: boolean;
  sounds: { id?: string; description: string; start_seconds: number; duration_seconds: number }[];
  seconds?: number | null;
};
type FakeScript = {
  summary: string;
  music: { needed: boolean };
  ambience: { needed: boolean };
  shots: FakeShot[];
  // The project's rules it was written with, or last changed with for every shot.
  rules?: string[];
  // What it was told is where in its places' sets, by location.
  sets?: Record<string, string[]> | null;
};
type FakeJob = {
  id: number;
  project_id: string;
  scene: number | null;
  kind: string;
  step: string | null;
  shot: string | null;
  effect: string | null;
  asset_kind: string | null;
  asset_id: string | null;
  asset_image: string | null;
  take: number | null;
  change: string | null;
  references: { output: string; take: number }[];
  // A script change's shots (null for every shot), and whether its words are kept as a rule.
  shots?: string[] | null;
  keep_as_rule?: boolean;
  // Whether it's made only if the take is still in use, and up to date, when its turn comes.
  if_current?: boolean;
  // The steps a scene run was asked to leave out (without_picture).
  without: string[];
  // The outputs a redo was asked to make again, each with the take it's to replace, and the model that's to make them.
  remake: { model: string; outputs: { shot: string; effect?: string | null; take: number }[] } | null;
  only: { model: string | null; outputs: { shot?: string | null; effect?: string | null; location?: string | null }[] } | null;
  status: string;
  cancel_requested: boolean;
  progress: Record<string, unknown>[];
  current: Record<string, unknown>[];
  exclusive: boolean;
  waiting: Record<string, unknown>[];
  error: string | null;
  // A failed job's error in parts: the output it failed at, why, how many more failed, and whether the rest is made.
  failure: Record<string, unknown> | null;
};

const SATISFIED = ["done", "skipped"];
const NEEDS_WORK = ["pending", "failed", "stale"];
// A take's file, by how its step's output is shown.
const MEDIA_FILES: Record<string, { data: Buffer; type: string }> = {
  image: { data: Buffer.from(SUGGESTED_IMAGE, "base64"), type: "image/png" },
  audio: { data: Buffer.from(SILENT_MP3, "base64"), type: "audio/mpeg" },
  video: { data: Buffer.from("not really a video"), type: "video/mp4" },
  captions: { data: Buffer.from("WEBVTT\n\n00:00.000 --> 00:02.500\nNobody had lit the lamp in years.\n"), type: "text/vtt" },
};

const target = (fields: Partial<FakeTarget>): FakeTarget => ({
  ...{ scene: null, shot: null, effect: null, asset_kind: null, asset_id: null, image: null },
  ...fields,
});
/** A scene at one of its places, as its staging there is for. */
const placeTarget = (scene: number, location: string) => target({ scene, asset_kind: "location", asset_id: location });
/** The key of a scene's output: the bible's entries are left out, since their outputs aren't a scene's. */
const slotKey = (step: string, { scene, shot, effect, asset_kind, asset_id }: FakeTarget) =>
  [step, ...(scene === null ? [] : [asset_kind, asset_id]), shot, effect].filter(Boolean).join("/");
const stepOf = (name: string) => PROJECT_RULES.steps.find((step) => step.name === name);

function trashOf(projectId: string): Map<number, FakeScene> {
  projectOf(projectId);
  if (!trash.has(projectId)) trash.set(projectId, new Map());
  return trash.get(projectId)!;
}

/** Takes a scene out of the project's trash, to be restored or deleted for good, as either is refused on the real API. */
function outOfTrash(projectId: string, number: number): FakeScene {
  const scene = trashOf(projectId).get(number);
  ensureEditable(projectId);
  if (!scene) throw new HttpError(404, "That scene isn't in the trash");
  trashOf(projectId).delete(number);
  return scene;
}

const byPosition = (some: FakeScene[]) => some.sort((a, b) => a.position - b.position);

/** Gives the project's scenes their places, with this one after another, or first; the trash's keep theirs among them. */
function putAfter(projectId: string, scene: FakeScene, after: number | null): void {
  const there = scenes.get(projectId)!;
  if (after !== null && !there.has(after)) throw new HttpError(404, "The scene it was to go after isn't there any more");
  const order = byPosition([...there.values(), ...trashOf(projectId).values()]).filter((each) => each !== scene);
  order.splice(after === null ? 0 : order.findIndex((each) => each.number === after) + 1, 0, scene);
  for (const [index, each] of order.entries()) each.position = index + 1;
}

function sceneOf(projectId: string, number: number): FakeScene {
  projectOf(projectId);
  const scene = scenes.get(projectId)?.get(number);
  if (!scene) throw new HttpError(404, `Project '${projectId}' has no such scene`);
  return scene;
}

/** The scenes as GET /__state shows them: by project, then number. */
function sceneState() {
  return Object.fromEntries([...scenes].map(([id, byNumber]) => [id, Object.fromEntries(byNumber)]));
}

/** As editing puts them out of date: only the captions and the assembled scene. */
function markEdited(scene: FakeScene): void {
  for (const step of PROJECT_RULES.steps.filter((each) => each.scope === "scene" && each.model_type === null)) {
    const slot = scene.slots[step.name];
    if (slot?.selected) slot.stale = true;
  }
}

function slotOf(scene: FakeScene, key: string): FakeSlot {
  return (scene.slots[key] ??= { takes: [], selected: null, error: null, seed: null, settings: {}, stale: false });
}

function addTake(
  slot: FakeSlot,
  source: string,
  content: Record<string, unknown> | null = null,
  { inputs, left_out }: Pick<FakeTake, "inputs" | "left_out"> = { inputs: null, left_out: [] },
  madeBy = "fake/pretend",
): void {
  const number = slot.takes.length + 1;
  const created_at = new Date(Date.UTC(2026, 9, 2) + number * 1000).toISOString();
  const prompt = content ? "" : "What the model was asked";
  // Takes a model made say which; the fake's model has a price per take (TAKE_COSTS).
  const model = source === "generated" || source === "changed" ? madeBy : null;
  slot.takes.push({ number, content, prompt, source, duration_seconds: null, seed: null, model, inputs, left_out, created_at });
  Object.assign(slot, { selected: number, error: null, stale: false, restage: null, setChanged: false });
}

/**
 * What the pretend models are given: a video, its shot's keyframe as the first frame, and no reference images; a staged
 * shot's keyframe, its plate, and another's, the keyframe of the shot it matches.
 */
function madeFrom(project: Project, scene: FakeScene, step: string, at: FakeTarget): Pick<FakeTake, "inputs" | "left_out"> {
  const shot = scriptOf(scene)?.shots.find((each) => each.id === at.shot);
  if (step === "keyframe") {
    const plate = drawnAs(project, scene, at).startsWith("set/") && slotKey("plate", at);
    const from = plate || (shot?.match_shot && slotKey("keyframe", target({ scene: scene.number, shot: shot.match_shot })));
    const take = from && scene.slots[from]?.selected;
    return { inputs: take ? [{ output: from, take }] : [], left_out: [] };
  }
  // A staging is made from its place's set.
  if (step === "staging") return { inputs: [{ output: `set/location/${at.asset_id}`, take: 1 }], left_out: [] };
  if (step !== "video") return { inputs: [], left_out: [] };
  const keyframe = scene.slots[slotKey("keyframe", at)];
  const references = [
    ...(shot?.characters ?? []).map((id) => `reference_image/character/${id}`),
    ...(shot?.location ? [`reference_image/location/${shot.location}`] : []),
  ];
  return {
    inputs: keyframe?.selected ? [{ output: slotKey("keyframe", at), take: keyframe.selected }] : [],
    left_out: references.map((output) => ({ output, reason: "The model takes no reference images" })),
  };
}

function scriptOf(scene: FakeScene): FakeScript | null {
  const slot = scene.slots.script;
  return slot?.selected ? (slot.takes[slot.selected - 1].content as FakeScript) : null;
}

// The fake video model's clip lengths: a shot gets the shortest that fits its planned seconds (shot_seconds).
const CLIP_SECONDS = [4, 6, 8];

function shotSeconds(shot: FakeShot): number {
  return CLIP_SECONDS.find((seconds) => seconds >= (shot.seconds ?? 0)) ?? CLIP_SECONDS.at(-1)!;
}

/** What's edited about a shot, as its video take in use plays it (shot_edit). */
function shotEditOf(scene: FakeScene, editing: FakeEditing, shotId: string): FakeShotEdit | undefined {
  const take = takenOf(scene, `video/${shotId}`);
  return take === null ? undefined : editing.shots[shotId]?.[take];
}

/** The take in use of a slot, by its key. */
function takenOf(scene: FakeScene, key: string): number | null {
  return scene.slots[key]?.selected ?? null;
}

/**
 * Each shot's place in the scene, as scene_timeline lays it out: trims (of the video take in use) shorten shots,
 * dissolves overlap them.
 */
function layOut(scene: FakeScene, script: FakeScript) {
  const { opening, ending, cuts } = scene.editing;
  let start = opening.black_seconds;
  const shots = script.shots.map((shot, index) => {
    const edit = shotEditOf(scene, scene.editing, shot.id!);
    const seconds = shotSeconds(shot) - (edit?.trim_start_seconds ?? 0) - (edit?.trim_end_seconds ?? 0);
    const cut = index ? (cuts[shot.id!] ?? { kind: "cut", seconds: 0.5 }) : null;
    if (cut?.kind === "dissolve") start -= cut.seconds;
    const placed = { shot, start, seconds, cut, trim_start: edit?.trim_start_seconds ?? 0, trim_end: edit?.trim_end_seconds ?? 0 };
    start += seconds;
    return placed;
  });
  const card = scene.editing.end_card;
  const [cardStart, cardEnd] = [start - (card?.over_seconds ?? 0), start + (card?.after_seconds ?? 0)];
  return {
    ...{ shots, picture_start: opening.black_seconds, picture_end: start, card_start: cardStart, card_end: cardEnd },
    seconds: cardEnd + ending.black_seconds,
  };
}

/** What music going out with the picture fades over: the end card's fade out when it's held and has one (bed_time). */
function endFadeOut(editing: FakeEditing): number {
  const card = editing.end_card;
  return card && card.after_seconds && card.fade_out_seconds ? card.fade_out_seconds : editing.ending.fade_seconds;
}

/** A PNG's width and height, from its header. */
function pngSize(data: Buffer): { width: number; height: number } {
  if (data.subarray(1, 4).toString() !== "PNG") throw new HttpError(400, "A graphic has to be a PNG, JPEG or WebP image");
  return { width: data.readUInt32BE(16), height: data.readUInt32BE(20) };
}

/** The scene as its editor shows it (GET .../timeline). */
function timelineOf(project: Project, scene: FakeScene, script: FakeScript) {
  const laidOut = layOut(scene, script);
  const { editing } = scene;
  const taken = (key: string) => takenOf(scene, key);
  const statuses = sceneStatus(project, scene);
  const bed = (step: "music" | "ambience", loop: boolean) => {
    if (!script[step].needed) return null;
    const edit = editing[step];
    const place = {
      start: edit.start_seconds ?? laidOut.picture_start,
      end: edit.end_seconds ?? laidOut.card_end,
      offset: edit.offset_seconds,
      fade_in: edit.fade_in_seconds ?? (edit.start_seconds === null ? editing.opening.fade_seconds : PROJECT_RULES.bed_fade_seconds),
      fade_out: edit.fade_out_seconds ?? (edit.end_seconds === null ? endFadeOut(editing) : PROJECT_RULES.bed_fade_seconds),
      gain_db: edit.gain_db,
    };
    return { step, take: taken(step), seconds: taken(step) ? 8 : null, loop, place };
  };
  return {
    seconds: laidOut.seconds,
    picture_start: laidOut.picture_start,
    picture_end: laidOut.picture_end,
    card_start: laidOut.card_start,
    card_end: laidOut.card_end,
    shots: laidOut.shots.map(({ shot, start, seconds, cut, trim_start, trim_end }) => {
      const id = shot.id!;
      const lipSynced = statuses.some((row) => row.step === "lipsync" && row.target.shot === id && row.state !== "skipped");
      const voice = taken(`voice/${id}`);
      const edit = shotEditOf(scene, editing, id);
      const planned = shot.line_start_seconds ?? 0;
      return {
        ...{ id, start, seconds, clip_seconds: shotSeconds(shot), trim_start, trim_end, cut },
        picture_step: lipSynced ? "lipsync" : "video",
        picture_take: taken(`${lipSynced ? "lipsync" : "video"}/${id}`),
        video_take: taken(`video/${id}`),
        line: shot.line
          ? { start: edit?.line_start_seconds ?? planned, planned_start: planned, take: voice,
              seconds: voice ? VOICE_SECONDS : null, gain_db: edit?.line_gain_db ?? 0, lip_synced: lipSynced }
          : null,
        effects: shot.sounds.map((sound) => {
          const cut = edit?.effects[sound.id!];
          return {
            ...{ id: sound.id!, description: sound.description, start: cut?.start_seconds ?? sound.start_seconds },
            ...{ planned_start: sound.start_seconds, take: taken(`sound_effect/${id}/${sound.id}`), seconds: sound.duration_seconds },
            ...{ trim_start: cut?.trim_start_seconds ?? 0, trim_end: cut?.trim_end_seconds ?? 0 },
            ...{ fade_out: cut?.fade_out_seconds ?? 0, gain_db: cut?.gain_db ?? 0, removed: cut?.removed ?? false },
          };
        }),
      };
    }),
    music: bed("music", false),
    ambience: bed("ambience", true),
    editing,
    problems: [],
  };
}

/** Gives shots and sound effects without an ID the next one, as prepare_script does. */
function prepareScript(scene: FakeScene, script: FakeScript): FakeScript {
  for (const shot of script.shots) {
    shot.id ??= `shot_${String(scene.nextShot++).padStart(2, "0")}`;
    for (const sound of shot.sounds) sound.id ??= `sfx_${String(scene.nextEffect++).padStart(2, "0")}`;
  }
  return script;
}

/** The script the text model "writes": the lighthouse at dusk, then the project's first character speaking. */
function writtenScript(project: Project, scene: FakeScene): FakeScript {
  const hero = project.characters[0];
  const location = project.locations[0]?.id ?? null;
  const shot = (fields: Partial<FakeShot>) => ({
    ...{ visual: "", camera: "", location, characters: [], props: [], images: {}, line: "", speaker: null },
    ...{ line_kind: "narration", sounds: [] },
    ...fields,
  });
  return prepareScript(scene, {
    summary: scene.direction ? `${scene.direction}.` : "The story goes on.",
    music: { needed: true, description: "Low strings" },
    ambience: { needed: false, description: "" },
    shots: [
      shot({ visual: "The lighthouse at dusk", camera: "Wide", line: "Nobody had lit the lamp in years.",
             sounds: [{ description: "A gull cries", start_seconds: 0.5, duration_seconds: 1.5 }] }),
      shot({ visual: `${hero?.name ?? "The keeper"} looks up`, camera: "Close-up", characters: hero ? [hero.id] : [],
             line: "Who's there?", speaker: hero?.id ?? null, line_kind: hero ? "dialogue" : "narration" }),
    ],
    new_characters: [],
    new_locations: [],
    new_props: [],
    new_images: [],
    rules: [...project.rules],
    sets: setsInWords(project),
  } as FakeScript);
}

/** What's where in the sets the project's locations have, as a script is told it: the fake's sets are all alike. */
function setsInWords(project: Project): Record<string, string[]> {
  if (project.workflowChoices.staging !== "three_d") return {};
  const made = Object.entries(project.sets ?? {}).filter(([location, each]) => each.length && !project.setsOff?.includes(location));
  return Object.fromEntries(made.map(([location]) => [location, ["6 m wide, 8 m deep and 3 m high"]]));
}

/** The scene's places, as places in staged.py says: those of its shots, in a project staged in 3D, whose sets aren't off. */
function placesOf(project: Project, script: FakeScript | null): string[] {
  if (project.workflowChoices.staging !== "three_d") return [];
  const there = new Set(script?.shots.flatMap(({ location }) => (location ? [location] : [])));
  return [...there].filter((id) => project.locations.some((each) => each.id === id) && !project.setsOff?.includes(id));
}

/** How a shot's keyframe is drawn as things are: in its place's set, where the scene is staged, or from the script; and where. */
function drawnAs(project: Project, scene: FakeScene, at: FakeTarget): string {
  const location = scriptOf(scene)?.shots.find((each) => each.id === at.shot)?.location ?? "";
  return `${stagedPlaces(project, scene).includes(location) ? "set" : "script"}/${location}`;
}

/** Has a keyframe's take in use, which was just made, uploaded or kept, count as made from what it's drawn from now. */
function countsAsNow(project: Project, scene: FakeScene, step: string, at: FakeTarget): void {
  const slot = scene.slots[slotKey(step, at)];
  if (step === "keyframe" && slot?.selected) slot.takes[slot.selected - 1].drawnAs = drawnAs(project, scene, at);
}

/** The locations scenes can be staged at, each with whether its set is in use ("town true"), as stageable in staged.py says. */
const stageable = (project: Project): string[] =>
  project.workflowChoices.staging !== "three_d" ? [] : project.locations.filter(({ id }) => !project.setsOff?.includes(id)).map(
    ({ id }) => `${id} ${!!project.sets?.[id]?.length}`);

/**
 * Makes a change that may give locations sets they don't have in use, or let them have one again, having written down
 * first that the scenes, those in the trash too, aren't staged where a picture is done without one
 * (Pipeline._keep_finished).
 */
function keepingFinished(project: Project, change: () => void): void {
  const before = stageable(project);
  const all = [...(scenes.get(project.id)?.values() ?? []), ...trashOf(project.id).values()];
  const done = all.map((scene) => {
    const drawn = sceneStatus(project, scene).filter(({ step, state, target: at }) => step === "keyframe" && state === "done" && !croppedShot(scene, at));
    return new Set(drawn.map(({ target: at }) => scriptOf(scene)?.shots.find(({ id }) => id === at.shot)?.location));
  });
  change();
  for (const place of stageable(project).filter((each) => !before.includes(each)).map((each) => each.split(" ")[0])) {
    for (const [index, scene] of all.entries()) {
      if (done[index].has(place)) slotOf(scene, slotKey("staging", placeTarget(scene.number, place))).settings = { needed: false };
    }
  }
}

/** Whether a shot at a location has a keyframe in use, so the place waits for no set. */
const anyDrawn = (scene: FakeScene, location: string): boolean =>
  !!scriptOf(scene)?.shots.some((shot) => shot.location === location && !shot.crop && scene.slots[`keyframe/${shot.id}`]?.selected);

/** Why the scene isn't staged at a location, in the real API's words, or null when it is, as why_unstaged says. */
function whyUnstaged(project: Project, scene: FakeScene, location: string): string | null {
  const script = scriptOf(scene);
  const places = placesOf(project, script);
  const name = entryOf(project, "location", location).name;
  if (project.setsOff?.includes(location)) return `${name} needs no set: its shots are drawn as without staging`;
  if (!places.includes(location)) return `No shot is drawn at ${name}`;
  const there = (place: string) => script!.shots.filter((shot) => shot.location === place && !croppedShot(scene, target({ shot: shot.id })));
  const needed = stagingSlot(scene, location)?.settings.needed;
  if (needed === false) return `${name} isn't staged in this scene: its shots are drawn from the script`;
  const most = Math.max(...places.map((place) => there(place).length));
  const main = places.find((place) => there(place).length === most);
  if (needed || project.sets?.[location]?.length || (location === main && !anyDrawn(scene, location))) return null;
  return `${name} has no set, so its shots are drawn as without staging`;
}

/** The locations the scene is staged at, in the order its shots come to them. */
const stagedPlaces = (project: Project, scene: FakeScene): string[] =>
  placesOf(project, scriptOf(scene)).filter((place) => whyUnstaged(project, scene, place) === null);

/** The locations whose sets the script was written before, as before_sets says; none when it doesn't say what it was told. */
function beforeSets(project: Project, scene: FakeScene, script: FakeScript | null): string[] {
  const now = setsInWords(project);
  return stagedPlaces(project, scene).filter(
    (place) => script?.sets && now[place] && JSON.stringify(script.sets[place]) !== JSON.stringify(now[place]));
}

/** The model a step's next take is made with ("platform/id"); a pretend one for a type of model the fake has none of. */
function modelOf(project: Project, step: string): string {
  const type = PROJECT_RULES.model_steps[step as keyof typeof PROJECT_RULES.model_steps];
  const fallback = type && defaultModel(type);
  const choice = kept.get(project.id)!.steps[step] ?? (fallback && { platform: fallback.platform, model_id: fallback.id });
  return choice ? `${choice.platform}/${choice.model_id}` : "fake/pretend";
}

/**
 * The seed a step's output uses and where it comes from, as StepContext.seed says: its own pinned one, its entry's (for
 * a reference image), or the project's for the model's type; none when the step's model takes no seed.
 */
function seedOf(project: Project, step: string, at: FakeTarget, pinned: number | null) {
  const type = PROJECT_RULES.model_steps[step as keyof typeof PROJECT_RULES.model_steps];
  const choice = kept.get(project.id)!.steps[step];
  const model = [...MODELS, ...DROPPED_MODELS].find((each) => each.platform === choice?.platform && each.id === choice?.model_id);
  if (!type || !model?.supports_seed) return { seed: null, seed_from: null };
  if (pinned !== null) return { seed: pinned, seed_from: "output" };
  const entry = at.scene === null && at.asset_kind ? entriesOf(project, at.asset_kind).find((each) => each.id === at.asset_id) : undefined;
  if (typeof entry?.seed === "number") return { seed: entry.seed, seed_from: "entry" };
  const seed = project.seeds[type];
  return seed === undefined ? { seed: null, seed_from: null } : { seed, seed_from: "project" };
}

/**
 * What a dialogue shot's lip sync needs before it runs, as LipSyncStep.needs says: nothing, since it finds the speaker
 * by their reference image, unless they're marked on another keyframe take than the one in use.
 */
function speakerNeeds(scene: FakeScene, at: FakeTarget): string | null {
  const mark = scene.slots[slotKey("lipsync", at)]?.settings.speaker;
  if (!mark) return null;
  const keyframe = scene.slots[slotKey("keyframe", at)]?.selected;
  if (keyframe && keyframe !== mark.keyframe) {
    return `The speaker's face was marked on keyframe take ${mark.keyframe}, and take ${keyframe} is in use; mark it again, or clear the mark to have lip sync find them`;
  }
  return null;
}

/** The model that making an output of a scene calls, or null for none: its step has none, or it's a crop of another's. */
function modelCalled(project: Project, scene: FakeScene | null, step: string, at: FakeTarget): string | null {
  if (!(step in PROJECT_RULES.model_steps) || (step === "keyframe" && scene && croppedShot(scene, at))) return null;
  return modelOf(project, step);
}

/** The shot at a target, when its keyframe is cropped out of the keyframe of the shot it matches. */
function croppedShot(scene: FakeScene, at: FakeTarget) {
  const shot = scriptOf(scene)?.shots.find((each) => each.id === at.shot);
  return shot?.crop && shot.match_shot ? shot : undefined;
}

/**
 * Where a cropped shot's keyframe is placed, as GET .../slots/keyframe/crop says: the fake places it in the same place
 * on every keyframe it's cut out of, once that one is made.
 */
function foundCropOf(scene: FakeScene, at: FakeTarget) {
  const shot = croppedShot(scene, at);
  if (!shot) throw new HttpError(400, `scene ${scene.number}, ${at.shot} isn't cropped out of another shot's keyframe`);
  const take = scene.slots[slotKey("keyframe", target({ scene: scene.number, shot: shot.match_shot! }))]?.selected ?? null;
  if (!take) return { source: shot.match_shot, take, box: null, message: "The shot it's cropped from has no keyframe yet" };
  return { source: shot.match_shot, take, box: [0.25, 0.1, 0.5, 0.5], message: null };
}

/**
 * Where lip sync finds a dialogue shot's speaker on its keyframe, as GET .../slots/lipsync/speaker says: the fake finds
 * them in the same place on every keyframe, once the speaker's reference image is made.
 */
function foundSpeakerOf(project: Project, scene: FakeScene, at: FakeTarget) {
  const shot = scriptOf(scene)?.shots.find((each) => each.id === at.shot);
  const speaker = project.characters.find((each) => each.id === shot?.speaker)?.name ?? null;
  const take = scene.slots[slotKey("keyframe", at)]?.selected ?? null;
  const notFound = (message: string) => ({ speaker, picture: "keyframe", take, box: null, message });
  if (!shot || shot.line_kind !== "dialogue" || !shot.line) return notFound("Only dialogue shots need lip sync");
  if (!speaker) return notFound("The shot's line has no speaker to look for");
  if (!take) return notFound("The shot has no keyframe yet");
  if (!project.images[`character/${shot.speaker}`]) return notFound(`${speaker}'s reference image isn't made yet`);
  return { speaker, picture: "keyframe", take, box: [0.4, 0.2, 0.2, 0.3], message: null };
}

/** Where every output of the scene stands, in the order of the steps, as GET .../status returns it. */
function sceneStatus(project: Project, scene: FakeScene): FakeStatus[] {
  const rows: FakeStatus[] = [];
  // By the whole target: slotKey leaves out a reference image's entry.
  const keyOf = (step: string, at: FakeTarget) => JSON.stringify([step, at.scene, at.shot, at.effect, at.asset_kind, at.asset_id, at.image]);
  const rowOf = (step: string, at: FakeTarget) => rows.find((row) => keyOf(row.step, row.target) === keyOf(step, at));
  const satisfied = (step: string, at: FakeTarget) => SATISFIED.includes(rowOf(step, at)?.state ?? "");
  // What a scene run doesn't make that an output made from deps waits for, as SlotStatus.waits_for says: reference
  // images that aren't done, and outputs that need the user or that their step refuses to make, directly or through what
  // it's made from.
  const waitsFrom = (deps: [string, FakeTarget][]) => {
    const found = new Map<string, { step: string; target: FakeTarget }>();
    for (const [step, at] of deps) {
      const row = rowOf(step, at);
      if (!row || SATISFIED.includes(row.state)) continue;
      const bible = step === "reference_image" || step === "set";
      const waits = bible || row.needs || row.refusal ? [{ step, target: at }, ...row.waits_for] : row.waits_for;
      for (const each of waits) found.set(keyOf(each.step, each.target), each);
    }
    return [...found.values()];
  };
  // skip: why the output isn't needed, as the real steps say; it's skipped from the start. needs: what the user has
  // to do first, which keeps it from being ready. deps: what it's made from, for what it waits for. refused: why its
  // step refuses to make it, said as its refusal once it's ready. changed: whether it was made from something else.
  const add = (step: string, at: FakeTarget, skip: string | false, ready: boolean, needs: string | null = null, deps: [string, FakeTarget][] = [], refused: string | null = null, changed = false) => {
    const slot = scene.slots[slotKey(step, at)];
    // A take in use that its step wouldn't make now is out of date.
    const stale = slot?.stale || (slot?.selected && (refused || changed));
    const state = skip ? "skipped" : slot?.error ? "failed" : stale ? "stale" : slot?.selected ? "done" : "pending";
    const message = skip || refused || slot?.error || (stale ? slot?.restage?.why ?? "What it was made from changed" : null);
    const seed = seedOf(project, step, at, slot?.seed ?? null);
    const row = { step, target: at, state, ready: ready && !needs, takes: slot?.takes.length ?? 0, selected: slot?.selected ?? null };
    const waits_for = NEEDS_WORK.includes(state) ? waitsFrom(deps) : [];
    const refusal = !skip && row.ready ? refused : null;
    // While it's done: what needs work that it's made from, directly or through others that are done.
    const sources = deps.flatMap(([from, where]) => rowOf(from, where) ?? []);
    const remade_after = state !== "done" ? [] : sources.flatMap((each) =>
      NEEDS_WORK.includes(each.state) ? [{ step: each.step, target: each.target }] : each.remade_after);
    // While it's done: which model made its take in use, when that's another than the step's now.
    const take = state === "done" ? slot!.takes[slot!.selected! - 1] : null;
    const now = modelOf(project, step);
    const other_model = take?.source === "generated" && take.model && take.model !== now ? { made_by: take.model, now } : null;
    const made_from = deps.map(([from, { shot, effect, asset_kind, asset_id, image }]) =>
      [from, asset_kind, asset_id, image, shot, effect].filter(Boolean).join("/"));
    rows.push({
      ...{ ...row, message, needs, refusal, settings: slot?.settings ?? {}, waits_for, remade_after, ...seed },
      ...{ other_model, made_from, made_before: [], failed_again: state === "failed" && !!slot?.selected && !slot.stale },
      run_changes: slot?.restage?.changes ?? null,
    });
  };
  const sceneTarget = target({ scene: scene.number });
  add("script", sceneTarget, false, true);
  const script = scriptOf(scene);
  const shots = script?.shots ?? [];
  const scripted = satisfied("script", sceneTarget);
  const written = rows[0];
  const unfitted = written.state === "done" ? beforeSets(project, scene, script) : [];
  written.made_before = unfitted.map((place) => ({ step: "set", target: target({ asset_kind: "location", asset_id: place }) }));
  const used = new Set(shots.flatMap((shot) => [
    ...shot.characters.map((id) => `character/${id}`),
    ...(shot.location ? [`location/${shot.location}`] : []),
    ...shot.props.map((id) => `prop/${id}`),
  ]));
  for (const key of used) {
    const [kind, id] = key.split("/");
    const made = project.images[key];
    const at = target({ asset_kind: kind, asset_id: id });
    // A must-match prop's image is uploaded, never made, so the shots that show it wait for the upload.
    const entry = entriesOf(project, kind).find((each) => each.id === id);
    const needs = !made && entry?.must_match
      ? `Upload a reference image of ${entry.name}: it must match the real object exactly, so it isn't generated`
      : null;
    rows.push({ step: "reference_image", target: at, state: made ? "done" : "pending", ready: !needs, takes: made ? 1 : 0,
                selected: made ? 1 : null, message: null, needs, refusal: null, settings: {}, waits_for: [], remade_after: [],
                other_model: null, made_from: [], made_before: [], failed_again: false, run_changes: null, ...seedOf(project, "reference_image", at, null) });
  }
  // A shot's reference images, which its keyframe and video are drawn with and wait for.
  const imagesOf = (shot: FakeShot): [string, FakeTarget][] => [
    ...shot.characters.map((id) => target({ asset_kind: "character", asset_id: id })),
    ...(shot.location ? [target({ asset_kind: "location", asset_id: shot.location })] : []),
    ...shot.props.map((id) => target({ asset_kind: "prop", asset_id: id })),
  ].map((at) => ["reference_image", at]);
  // A project staged in 3D: the scene is staged at each of its places, in the location's set; each shot there gets a
  // plate, which its keyframe is drawn on with its characters' images (not the location's). One it isn't staged at says
  // why, and the scene doesn't list its set; one whose set is turned off isn't listed at all.
  const setAt = (location: string) => target({ asset_kind: "location", asset_id: location });
  const stagedHere = (location: string) => placeTarget(scene.number, location);
  const stagings = stagedPlaces(project, scene);
  for (const location of placesOf(project, script)) {
    const why = whyUnstaged(project, scene, location);
    const set = setRow(project, location);
    if (!why) rows.push(set);
    add("staging", stagedHere(location), why ?? false, scripted && set.state === "done", null,
        why ? [] : [["script", sceneTarget], ["set", setAt(location)]]);
    rows.at(-1)!.settings = { needed: !why };
    if (!why && stagingSlot(scene, location)?.setChanged) rows.at(-1)!.made_before = [{ step: "set", target: setAt(location) }];
  }
  for (const shot of shots) {
    const at = target({ scene: scene.number, shot: shot.id });
    const staged = !!shot.location && stagings.includes(shot.location);
    const images = imagesOf(shot).filter(([, image]) => !staged || image.asset_kind !== "location");
    if (staged) {
      const [staging, set] = [stagedHere(shot.location!), setAt(shot.location!)];
      add("plate", at, false, satisfied("staging", staging), null, [["staging", staging], ["set", set]]);
    }
    const drawn = images.every(([step, image]) => satisfied(step, image)) && (!staged || satisfied("plate", at));
    add("voice", at, !shot.line && "The shot has no spoken line", scripted);
    // One drawn in its place's set is out of date once the scene isn't staged there, and the other way round.
    const slot = scene.slots[slotKey("keyframe", at)];
    const was = !croppedShot(scene, at) && slot?.selected && slot.takes[slot.selected - 1].drawnAs;
    const otherwise = !!was && was !== drawnAs(project, scene, at);
    // A run that finds the set of a place without one being made leaves the keyframe for after it (lacks_set).
    const lacks = !staged && !!shot.location && placesOf(project, script).includes(shot.location) && !anyDrawn(scene, shot.location)
      && !project.sets?.[shot.location]?.length && stagingSlot(scene, shot.location)?.settings.needed === undefined;
    const from: [string, FakeTarget][] = staged ? [["plate", at]] : lacks ? [["set", setAt(shot.location!)]] : [];
    add("keyframe", at, false, scripted && drawn, null, [...images, ...from], null, otherwise);
    // An end frame only for a shot that ends on one, drawn with its keyframe.
    if (shot.last_frame) add("end_frame", at, false, satisfied("keyframe", at), null, [["keyframe", at]]);
    const ended = !shot.last_frame || satisfied("end_frame", at);
    const frames: [string, FakeTarget][] = [["keyframe", at], ...(shot.last_frame ? [["end_frame", at] as [string, FakeTarget]] : [])];
    // The fake's video model takes no reference images: its video waits for them through its keyframe.
    add("video", at, false, satisfied("voice", at) && satisfied("keyframe", at) && ended, null, [["voice", at], ...frames]);
    const turnedOff = scene.slots[slotKey("lipsync", at)]?.settings.needed === false && "Turned off for this shot";
    const lipsync = ((shot.line_kind !== "dialogue" || !shot.line) && "Only dialogue shots need lip sync") || turnedOff;
    add("lipsync", at, lipsync, satisfied("video", at) && satisfied("voice", at), lipsync ? null : speakerNeeds(scene, at),
        [["video", at], ["voice", at]]);
  }
  // An effect that starts after its shot's clip ends is refused, and so are the subtitles, which caption it.
  let late: string | null = null;
  for (const [index, shot] of shots.entries()) {
    for (const [place, sound] of shot.sounds.entries()) {
      const shotTarget = target({ scene: scene.number, shot: shot.id });
      const refused = sound.start_seconds >= shotSeconds(shot)
        ? `Effect ${place + 1} starts at ${sound.start_seconds}s but Shot ${index + 1}'s clip is ${shotSeconds(shot)}s; move it or lengthen the shot`
        : null;
      late ??= refused;
      add("sound_effect", target({ scene: scene.number, shot: shot.id, effect: sound.id }), false, satisfied("voice", shotTarget), null, [], refused);
    }
  }
  const voiced = scripted && shots.every((shot) => satisfied("voice", target({ scene: scene.number, shot: shot.id })));
  add("ambience", sceneTarget, !!script && !script.ambience.needed && "The script says this scene has no background ambience", voiced);
  add("music", sceneTarget, !!script && !script.music.needed && "The script says this scene doesn't need music", voiced);
  add("subtitles", sceneTarget, false, voiced, null, [], late);
  // The whole scene is put together from every shot's picture and sound, and the scene's ambience and music.
  const shotOutputs: [string, FakeTarget][] = shots.flatMap((shot) => {
    const at = target({ scene: scene.number, shot: shot.id });
    const effects = shot.sounds.map((sound) => ["sound_effect", target({ scene: scene.number, shot: shot.id, effect: sound.id })] as [string, FakeTarget]);
    return [...["voice", "video", "lipsync"].map((step) => [step, at] as [string, FakeTarget]), ...effects];
  });
  const shotsMade = shotOutputs.every(([step, at]) => satisfied(step, at));
  add("assembly", sceneTarget, false, voiced && shotsMade && satisfied("ambience", sceneTarget) && satisfied("music", sceneTarget), null,
      [...shotOutputs, ["ambience", sceneTarget], ["music", sceneTarget], ["subtitles", sceneTarget]]);
  // In step order, as the API lists them.
  const order = PROJECT_RULES.steps.map((step) => step.name);
  return rows.sort((a, b) => order.indexOf(a.step) - order.indexOf(b.step));
}

// What a take of each step costs, in dollars, as the server prices one with its model (server/costs/).
const TAKE_COSTS: Record<string, number> = {
  script: 0.05,
  reference_image: 0.04,
  voice: 0.01,
  keyframe: 0.04,
  set: 0.3,
  staging: 0.1,
  plate: 0.05,
  video: 0.8,
  lipsync: 0.3,
  sound_effect: 0.02,
  ambience: 0.05,
  music: 0.1,
  subtitles: 0,
  assembly: 0,
  film_subtitles: 0,
  film: 0,
};
const NOTHING_SPENT = { cost: 0, unpriced: 0, unrecorded: 0 };

/** What an output's takes the model made cost each, and in all; skipped outputs cost nothing more. */
function outputCost(project: Project, scene: FakeScene | null, status: FakeStatus) {
  const slot = scene?.slots[slotKey(status.step, status.target)];
  const model = status.state === "skipped" ? null : modelCalled(project, scene, status.step, status.target);
  const perTake = model === null || free.includes(model) ? 0 : TAKE_COSTS[status.step];
  const takes = (slot?.takes ?? []).filter((take) => take.model).map((take) => ({ take: take.number, cost: TAKE_COSTS[status.step] }));
  const spent = { ...NOTHING_SPENT, cost: takes.reduce((sum, take) => sum + take.cost, 0) };
  // What it will have cost once made: what it did, and another take while it needs work.
  const needsWork = ["pending", "failed", "stale"].includes(status.state);
  const expected = spent.cost + (needsWork ? perTake : 0);
  const output = { step: status.step, target: status.target, spent, per_take: perTake, model, takes_per_output: 1, expected,
                   needs_work: needsWork, gap: (needsWork && perTake && gaps[status.step]) || null,
                   take_gap: (perTake && gaps[status.step]) || null };
  const changes = (slot?.takes ?? []).map((take) => changeCost(status.step, model, take.number));
  return { output, takes, changes };
}

/** What changing a take costs: in the fake, as much as making one, and for a text model at least that. */
const changeCost = (step: string, model: string | null, take: number) => ({
  take,
  cost: model === null || free.includes(model) ? 0 : TAKE_COSTS[step],
  gap: step === "script" ? "Script leaves out its output tokens until a take has been made" : null,
});

/** What the takes of a project's scenes cost in all. */
const spentOn = (project: Project) =>
  scenesInOrder(project.id).reduce((total, scene) => total + sceneCosts(project, scene).total.spent.cost, 0);

/** What a scene, its own outputs and each shot have cost and are expected to, as GET .../costs says. */
function sceneCosts(project: Project, scene: FakeScene) {
  const outputs = sceneStatus(project, scene).map((status) => outputCost(project, scene, status).output);
  const sum = (of: typeof outputs) => ({
    spent: { ...NOTHING_SPENT, cost: of.reduce((total, each) => total + each.spent.cost, 0) },
    expected: of.reduce((total, each) => total + each.expected, 0),
    complete: true,
    gaps: [] as string[],
    finished: !of.some((each) => each.needs_work && each.per_take !== 0),
  });
  const own = outputs.filter((each) => each.target.scene !== null);
  const shots = (scriptOf(scene)?.shots ?? []).map((shot) => ({ shot: shot.id, ...sum(own.filter((each) => each.target.shot === shot.id)) }));
  return {
    currency: "USD",
    total: sum(own),
    scene: sum(own.filter((each) => !each.target.shot)),
    shots,
    outputs,
    takes_per_output: {},
  };
}

/** Makes one output: a new take, selected; a reference image and the whole film's outputs are the project's. */
function make(project: Project, scene: FakeScene | null, step: string, at: FakeTarget): void {
  if (WHOLE_FILM.includes(step)) {
    // Made from each scene's video (its captions, for the film's), recorded as the take's inputs, as on the real API.
    addTake(filmSlotOf(project.id, step), "generated", null, { inputs: filmInputs(project.id, step), left_out: [] });
    filmSlotOf(project.id, step).takes.at(-1)!.model = null;
    return;
  }
  if (step === "set") {
    keepingFinished(project, () => addSet(project, at.asset_id!, "generated", madeSet()));
    return;
  }
  if (step === "reference_image") {
    const key = [at.asset_kind, at.asset_id, at.image].filter(Boolean).join("/");
    project.images[key] = { bytes: MEDIA_FILES.image.data.length, png: true };
    kept.get(project.id)!.files[key] = MEDIA_FILES.image;
    return;
  }
  const content =
    step === "script"
      ? (writtenScript(project, scene!) as unknown as Record<string, unknown>)
      : step === "staging"
        ? restagedOf(scene!, at.asset_id!)
        : null;
  // A cropped shot's keyframe is cut out of the matched one's, without the model.
  const cropped = step === "keyframe" && croppedShot(scene!, at);
  const slot = slotOf(scene!, slotKey(step, at));
  // Part of a staging the person had a hand in stays theirs, made from that take.
  const inUse = slot.restage && slot.selected ? slot.takes[slot.selected - 1] : null;
  const source = cropped ? "cropped" : inUse && inUse.source !== "generated" ? "changed" : "generated";
  const from = inUse ? { inputs: [{ output: slotKey(step, at), take: inUse.number }], left_out: [] } : madeFrom(project, scene!, step, at);
  addTake(slot, source, content, from, modelOf(project, step));
  countsAsNow(project, scene!, step, at);
  // Anything new in the scene puts the scene put together from it out of date.
  const assembled = scene!.slots.assembly;
  if (step !== "assembly" && assembled?.selected) assembled.stale = true;
}

/** The shared staging (STAGE) for the scene's shots at a location; a shot it hasn't gets shot_01's camera. */
function stagingOf(scene: FakeScene, location: string): FakeStaging {
  const shots = scriptOf(scene)?.shots ?? [];
  const { staging } = STAGE.inputs;
  // Whole, as the API gives it: the file leaves out what's a record's default.
  const placed = <T extends object>(each: T) => ({ facing: 0, pose: "standing", seat_height: 0, ...each });
  const staged = shots.filter((shot) => shot.location === location).map((shot): [string, FakeShotStaging] => {
    const doing = Object.fromEntries(shot.characters.map((id) => [id, "Looks towards the left of the picture."]));
    const { camera, moved = [] } = staging.shots[shot.id!] ?? { camera: staging.shots.shot_01.camera };
    return [shot.id!, { camera, moved: moved.map(placed), doing, extras: "Someone waiting.", add: "" }];
  });
  const [cast, extras] = [staging.cast.map(placed), staging.extras.map(placed)];
  return { ...staging, cast, extras, location, shots: Object.fromEntries(staged) };
}

/** Where a location's set stands: it waits for the location's main image, and one that's turned off has no take in use. */
function setRow(project: Project, location: string): FakeStatus {
  const at = target({ asset_kind: "location", asset_id: location });
  const [takes, off] = [project.sets?.[location]?.length ?? 0, project.setsOff?.includes(location) ?? false];
  const made = takes > 0;
  const ready = `location/${location}` in project.images;
  const name = entryOf(project, "location", location).name;
  return { step: "set", target: at, state: off ? "skipped" : made ? "done" : "pending", ready, takes,
           selected: made && !off ? takes : null, message: off ? `${name} needs no set: its shots are drawn as without staging` : null,
           needs: null, refusal: null, settings: off ? { needed: false } : {},
           waits_for: off || made || ready ? [] : [{ step: "reference_image", target: at }], remade_after: [],
           other_model: null, made_from: [], made_before: [], failed_again: false, seed: null, seed_from: null,
           run_changes: project.sets?.[location]?.at(-1)?.source === "edited"
             ? `Making it again loses what you changed in it; take ${takes} keeps that.` : null };
}

/** The shared scene's set, whole as the API gives it, with the signs cut out of the location's main image. */
function madeSet(): FakeSet {
  const { shapes, signs, ...rest } = STAGE.inputs.set;
  return {
    ...{ ...rest, shapes: shapes.map((shape) => ({ turn: 0, glow: false, ...shape })), cameras: [], look: "a cold lamp room" },
    signs: signs.filter(({ image = "main" }) => image === "main").map((sign) => ({ glow: false, ...sign, image: "main" })),
  };
}

/** The set as its take has it, with where each of the location's images as they are now was taken from. */
function setOf(project: Project, location: string, { content }: { content: FakeSet }): FakeSet {
  const camera = { position: [3, 0.3, 1.6], look_at: [2.8, 8, 1], vertical_fov: 40 };
  const images = [null, ...(project.extraImages[`location/${location}`] ?? [])];
  return { ...content, cameras: images.map((image) => ({ image: image?.id ?? "main", ...camera })) };
}

/** Puts another take of a location's set in use, and out of date what's made from the one there was. */
function addSet(project: Project, location: string, source: string, content: FakeSet): void {
  const before = project.sets?.[location] ?? [];
  project.sets = { ...project.sets, [location]: [...before, { source, content }] };
  if (!before.length) return;
  for (const { scene, unseated } of stagedIn(project, location, content)) {
    const staging = stagingSlot(scene, location)!;
    staging.setChanged = true;
    if (unseated) staging.stale = true;
    for (const shot of scriptOf(scene)?.shots ?? []) {
      const plate = scene.slots[`plate/${shot.id}`];
      if (shot.location === location && plate?.selected) plate.stale = true;
    }
  }
}

/**
 * The scenes staged at a location, each with why its staging wouldn't fit this set, or null: the first of who sits there
 * that would have no seat at their height under them, as the real API says it. Every plate sees the change.
 */
function stagedIn(project: Project, location: string, set: FakeSet): { scene: FakeScene; unseated: string | null }[] {
  const seated = (spot: number[], height: number) =>
    set.shapes.some(({ center, size }) => {
      const near = [0, 1].every((axis) => Math.abs(spot[axis] - center[axis]) <= size[axis] / 2);
      return near && Math.abs(center[2] + size[2] / 2 - height) <= 0.05;
    });
  return [...(scenes.get(project.id)?.values() ?? [])].flatMap((scene) => {
    const staging = stagingInUse(scene, location);
    if (!staging) return [];
    const sits = [...staging.cast, ...staging.extras] as { name?: string; character?: string; position: number[]; pose?: string; seat_height?: number }[];
    const gone = sits.find((who) => who.pose === "sitting" && !seated(who.position, who.seat_height!));
    const name = gone && (gone.name ?? project.characters.find(({ id }) => id === gone.character)?.name);
    return [{ scene, unseated: gone ? `${name} has no seat there any more` : null }];
  });
}

/** What a run stages: the shots that are to be staged again, in the staging in use, or all of it. */
function restagedOf(scene: FakeScene, location: string): FakeStaging {
  const made = stagingOf(scene, location);
  const { restage } = stagingSlot(scene, location) ?? {};
  const inUse = stagingInUse(scene, location);
  if (!restage || !inUse) return made;
  return { ...inUse, shots: { ...inUse.shots, ...Object.fromEntries(restage.shots.map((shot) => [shot, made.shots[shot]])) } };
}

/**
 * Puts the scene's staging at a location out of date for the shots there that an edited script has anew or in other
 * words, saying so as the real API does (restaging.py); the fake looks at their visuals alone.
 */
function restageShots(scene: FakeScene, location: string, before: FakeScript, script: FakeScript): void {
  const slot = stagingSlot(scene, location);
  if (!slot?.selected) return;
  const visualOf = new Map(before.shots.map((shot) => [shot.id, shot.visual]));
  const places = (chosen: (shot: FakeShot) => boolean) =>
    script.shots.flatMap((shot, index) => (shot.location === location && chosen(shot) ? [index + 1] : []));
  const named = (found: number[]) =>
    found.length === 1 ? `Shot ${found[0]}` : `Shots ${found.slice(0, -1).join(", ")} and ${found.at(-1)}`;
  const added = places(({ id }) => !visualOf.has(id));
  const reworded = places(({ id, visual }) => visualOf.has(id) && visualOf.get(id) !== visual);
  const again = [...added, ...reworded].sort((a, b) => a - b);
  if (!again.length) return;
  const why = [
    added.length ? `${named(added)} ${added.length === 1 ? "is" : "are"} new` : "",
    reworded.length ? `${named(reworded)} ${reworded.length === 1 ? "says" : "say"} something else now` : "",
  ].filter(Boolean).join("; ");
  const keeps = slot.takes[slot.selected - 1].source === "generated" ? "" : ` Take ${slot.selected} keeps it as you left it.`;
  const changes = `A run stages ${named(again)} again and leaves the rest as it is.${keeps}`;
  Object.assign(slot, { stale: true, restage: { shots: again.map((place) => script.shots[place - 1].id!), why, changes } });
}

/** The slot of the scene's staging at a location, if it has one. */
const stagingSlot = (scene: FakeScene, location: string): FakeSlot | undefined =>
  scene.slots[slotKey("staging", placeTarget(scene.number, location))];

/** The scene's staging in use at a location, or null while it has none there. */
function stagingInUse(scene: FakeScene, location: string): FakeStaging | null {
  const slot = stagingSlot(scene, location);
  return slot?.selected ? (slot.takes[slot.selected - 1].content as FakeStaging) : null;
}

/** Refuses what's asked of a staging in a project that isn't staged in 3D, as the real API does. */
function ensureStaged(project: Project): void {
  if (project.workflowChoices.staging !== "three_d") throw new HttpError(400, "Staging isn't part of this film's workflow (Film)");
}

/** A location's set alone, as it's drawn: a wall's picture only once the image it's cut out of is made. */
function partsIn(project: Project, location: string) {
  const made = (image: string | null | undefined) => ["location", location, image].filter(Boolean).join("/") in project.images;
  const set = project.sets?.[location]?.at(-1)?.content;
  if (!set) return [];
  const shapes = set.shapes.map(({ kind, size, turn, ...shape }) =>
    kind === "cylinder" ? { ...shape, kind, radius: size[0] / 2, height: size[2] } : { ...shape, kind, size, turn, prop: null });
  // Each sign as the shared scene's parts have it, but for what's changed in it; the fake keeps one take of each image.
  const { room } = set;
  const pictures = set.signs.flatMap(({ name, wall, at, size, glow }) => {
    const part = STAGE.parts.parts.find((each) => each.kind === "picture" && each.name === name)!;
    if (!made(part.image)) return [];
    const off = wall === "left" || wall === "right" ? 0 : 1;
    const moved = { right: room.width - STAGE.parts.room.size[0], back: room.depth - STAGE.parts.room.size[1] }[wall] ?? 0;
    const center = at.map((each, axis) => (axis === off ? part.center[axis] + moved : each));
    return [{ ...part, center, size, brightness: RULES.staging.sign_brightness[glow ? 1 : 0], take: 1 }];
  });
  // One that's cut out of another image isn't among the made set's signs (madeSet), and is there once that image is.
  const signed = madeSet().signs.map(({ name }) => name);
  const others = STAGE.parts.parts.filter((part) => part.kind === "picture" && !signed.includes(part.name) && made(part.image));
  return [...shapes, ...pictures, ...others.map((part) => ({ ...part, take: 1 }))];
}

/** The room of a location's set, as it's drawn. */
function roomIn(project: Project, location: string) {
  const { room, surfaces } = project.sets![location].at(-1)!.content;
  return { size: [room.width, room.depth, room.height], ...surfaces };
}

/** A placed prop as a box, by its name in the bible; the shared scene's radio isn't in the fake's projects. */
function boxOf(project: Project, { prop, size, center, turn = 0, colour = "#9a8f80" }: FakeProp) {
  const shared = STAGE.parts.parts.find((part) => part.prop === prop);
  const name = project.props.find(({ id }) => id === prop)?.name ?? shared?.name ?? prop;
  return { kind: "box", name, center, size, turn, colour, glow: false, prop };
}

/**
 * What there is to draw of the scene's staging at a location (null while it's staged nowhere), as GET .../staging/parts
 * gives it: of its shots that are there now.
 */
function stagingParts(project: Project, scene: FakeScene, location: string | null) {
  const staging = location === null ? null : stagingInUse(scene, location);
  if (!staging) throw new HttpError(409, `Scene ${scene.number} has no staging yet`);
  if (!setRow(project, staging.location).selected) {
    throw new HttpError(409, `${entryOf(project, "location", staging.location).name} has no set yet`);
  }
  const there = (shot: FakeShot) => shot.location === staging.location && staging.shots[shot.id!];
  const shots = (scriptOf(scene)?.shots ?? []).filter(there).map((shot) => {
    const people = STAGE.parts.shots[shot.id!] ?? STAGE.parts.shots.shot_01;
    return [shot.id, people.filter(({ character }) => character === null || shot.characters.includes(character))];
  });
  return {
    ...STAGE.parts,
    take: stagingSlot(scene, staging.location)!.selected,
    room: roomIn(project, staging.location),
    parts: [...partsIn(project, staging.location), ...staging.props.map((prop) => boxOf(project, prop))],
    // On the floor, in the middle of the room, as the API first places them.
    unplaced: project.props.filter(({ id }) => staging.props.every(({ prop }) => prop !== id))
      .map(({ id }) => boxOf(project, { prop: id, size: [0.3, 0.3, 0.3], center: [2, 3, 0.15] })),
    shots: Object.fromEntries(shots),
  };
}

/**
 * What's wrong with a staging changed by hand, of what the API checks and in its words: a camera outside the room, and a
 * shot at its location without one.
 */
function stagingProblems(scene: FakeScene, staging: FakeStaging): string[] {
  const outside = ({ position }: FakeCamera) =>
    position.some((each, axis) => each < -0.1 || each > STAGE.parts.room.size[axis] + 0.1);
  return (scriptOf(scene)?.shots ?? []).flatMap((shot, index) => {
    if (shot.location !== staging.location) return [];
    const staged = staging.shots[shot.id!];
    if (!staged) return [`Shot ${index + 1} has no camera`];
    return outside(staged.camera) ? [`Shot ${index + 1}'s camera is outside the room`] : [];
  });
}

/**
 * The outputs made straight from a staging that another in its place puts out of date: a shot's plate when its camera or
 * the placed props change, and its keyframe with anything of it, with the extras, or with where its characters are,
 * whether the shot or the cast says so.
 * (The real API finds a plate that takes its look from another's too.)
 */
function restaged(scene: FakeScene, staging: FakeStaging): { step: string; target: FakeTarget }[] {
  const before = stagingInUse(scene, staging.location);
  /** A shot of a staging with its characters where it has them, in place of whom it moves, and what's in every shot. */
  const resolved = ({ cast, extras, props, shots }: FakeStaging, id: string) => {
    const characters = scriptOf(scene)?.shots.find((each) => each.id === id)?.characters ?? [];
    const moved = characters.map((who) => [...(shots[id]?.moved ?? []), ...cast].find(({ character }) => character === who));
    return { shot: { ...shots[id], moved }, extras, plate: [shots[id]?.camera, props] };
  };
  return Object.keys(staging.shots).flatMap((shot) => {
    const [was, now] = [before && resolved(before, shot), resolved(staging, shot)];
    const at = target({ scene: scene.number, shot });
    const plate = JSON.stringify(was?.plate) === JSON.stringify(now.plate) ? [] : [{ step: "plate", target: at }];
    return JSON.stringify(was) === JSON.stringify(now) ? [] : [...plate, { step: "keyframe", target: at }];
  });
}

/**
 * What goes out of date with these plates and keyframes of a scene: what's made from them too. What's out of date already
 * neither goes nor takes anything with it. One that failed when it was made again isn't: its take in use is as good as it
 * was.
 */
function putOutBy(scene: FakeScene, starts: { step: string; target: FakeTarget }[]) {
  const found = new Map<string, { step: string; target: FakeTarget; asks: string | null; kept_by: number[] }>();
  const good = (each: { step: string; target: FakeTarget }) => {
    const slot = scene.slots[slotKey(each.step, each.target)];
    return !!slot?.selected && !slot.stale;
  };
  for (const each of starts.filter(good)) {
    const made = [
      { ...each, asks: null },
      { step: "keyframe", target: each.target, asks: null },
      ...dependentsOf(scene, "keyframe", each.target),
      // They're timed by the clips.
      { step: "subtitles", target: target({ scene: scene.number }), asks: null },
    ];
    for (const one of made.filter(good)) found.set(slotKey(one.step, one.target), { ...one, kept_by: [] });
  }
  return [...found.values()];
}

/**
 * Makes a changed take of a job's take, in use, as Pipeline.change_take does, which puts what's made from it out of
 * date; a reference image is made again (the fake keeps one take of each).
 */
function change(project: Project, scene: FakeScene | null, job: FakeJob, at: FakeTarget): void {
  const step = job.step!;
  if (!scene) return make(project, null, step, at);
  if (step === "script") return changeScript(project, scene, job);
  const slot = slotOf(scene, slotKey(step, at));
  const inputs = [{ output: slotKey(step, at), take: job.take! }, ...job.references];
  const content = step === "staging" ? stagingOf(scene, at.asset_id!) : null;
  addTake(slot, "changed", content, { inputs, left_out: [] }, modelOf(project, step));
  countsAsNow(project, scene, step, at);
  slot.takes.at(-1)!.prompt = `${job.change}\n\nKeep everything else in the ${step === "video" ? "video" : "image"} as it is.`;
  for (const each of dependentsOf(scene, step, at)) scene.slots[slotKey(each.step, each.target)].stale = true;
}

/**
 * Makes a changed take of a script, in use, as Pipeline.change_take does for one: the words kept as a rule first, if
 * asked, then each shot chosen "rewritten" (its visual says what it was changed for), which puts what's made from it
 * out of date. A change of every shot records the project's rules; one of some keeps the take's. What it's told of a set
 * is recorded once every shot there is changed.
 */
function changeScript(project: Project, scene: FakeScene, job: FakeJob): void {
  const words = job.change ?? "";
  if (job.keep_as_rule && !project.rules.includes(words)) project.rules.push(words);
  const slot = slotOf(scene, "script");
  const source = structuredClone(slot.takes[job.take! - 1].content as FakeScript);
  const chosen = job.shots ?? source.shots.map((shot) => shot.id!);
  for (const shot of source.shots) {
    if (!chosen.includes(shot.id!)) continue;
    shot.visual = `${shot.visual} (${words || (project.rules.length ? "kept to the rules" : "fitted to the set")})`;
    for (const name of ["keyframe", "video", "lipsync"]) {
      const output = scene.slots[`${name}/${shot.id}`];
      if (output?.selected) output.stale = true;
    }
  }
  if (!job.shots) source.rules = [...project.rules];
  for (const [location, inWords] of Object.entries(setsInWords(project))) {
    const there = source.shots.filter((shot) => shot.location === location);
    if (source.sets && there.every((shot) => chosen.includes(shot.id!))) source.sets[location] = inWords;
  }
  addTake(slot, "changed", source as unknown as Record<string, unknown>, { inputs: [{ output: "script", take: job.take! }], left_out: [] });
}

/**
 * What a change of one of an output's takes can send as references, as GET .../change-references says: the images
 * each take was made from (following changed takes back), and the take in use of the scene's keyframes and end frames
 * (for a scene's output) and of the bible's images; at most as many as the fake models take with a change.
 */
function changeReferencesOf(project: Project, scene: FakeScene | null, step: string, at: FakeTarget) {
  // A layout (a set, a staging) is changed by the text model with words alone.
  if (stepOf(step)?.media === "layout") return { max: 0, suggested: {}, available: [] };
  const own = scene ? slotKey(step, at) : ["reference_image", at.asset_kind, at.asset_id, at.image].filter(Boolean).join("/");
  const frames = scene
    ? (scriptOf(scene)?.shots ?? []).flatMap((shot) =>
        ["keyframe", "end_frame"].flatMap((name) => {
          const key = slotKey(name, target({ scene: scene.number, shot: shot.id! }));
          const selected = scene.slots[key]?.selected;
          return selected ? [{ output: key, take: selected }] : [];
        }),
      )
    : [];
  const bible = (["character", "location", "prop"] as const).flatMap((kind) =>
    entriesOf(project, kind).flatMap((entry) =>
      [null, ...(project.extraImages[`${kind}/${entry.id}`] ?? []).map(({ id }) => id)].flatMap((image) => {
        const key = [kind, entry.id, image].filter(Boolean).join("/");
        return project.images[key] ? [{ output: `reference_image/${key}`, take: 1 }] : [];
      }),
    ),
  );
  const takes = scene ? (scene.slots[own]?.takes ?? []) : [];
  const suggestedOf = (number: number, followed: number[] = []): { output: string; take: number }[] => {
    const inputs = takes[number - 1]?.inputs ?? [];
    const earlier = inputs.find((each) => each.output === own && !followed.includes(each.take));
    const others = inputs.filter((each) => each.output !== own && !each.output.startsWith("video/"));
    return [...others, ...(earlier ? suggestedOf(earlier.take, [...followed, number]) : [])];
  };
  return {
    max: step === "video" ? 2 : 3,
    suggested: scene ? Object.fromEntries(takes.map(({ number }) => [number, suggestedOf(number)])) : { 1: [] },
    available: [...frames, ...bible].filter((each) => each.output !== own),
  };
}

/**
 * The scene's outputs made from one, with a take in use, in step order, with what each asks of the user again, as
 * Pipeline.dependents finds them, as far as the fake pipeline goes: a keyframe's video and lip sync, a reference
 * image's keyframes, videos and lip sync of the shots that show its entry, and the scene put together from them (which
 * is all that's made from a lip sync); and
 * which of the output's other takes keep them (kept_by), for a keyframe only.
 */
function dependentsOf(
  scene: FakeScene,
  step: string,
  at: FakeTarget,
): { step: string; target: FakeTarget; asks: string | null; kept_by: number[] }[] {
  const entries = (shot: FakeShot): (string | null)[] =>
    ({ character: shot.characters, location: [shot.location], prop: shot.props })[at.asset_kind as "character" | "location" | "prop"];
  const shows = (shot: FakeShot) =>
    step === "reference_image" ? entries(shot).includes(at.asset_id) : ["keyframe", "video", "lipsync"].includes(step) && shot.id === at.shot;
  const shots = (scriptOf(scene)?.shots ?? []).filter(shows);
  const steps = { reference_image: ["keyframe", "video", "lipsync"], keyframe: ["video", "lipsync"], video: ["lipsync"] }[step] ?? [];
  const found = [
    ...steps.flatMap((name) => shots.map((shot) => ({ step: name, target: target({ scene: scene.number, shot: shot.id! }) }))),
    ...(shots.length ? [{ step: "assembly", target: target({ scene: scene.number }) }] : []),
  ];
  // A speaker marked on the keyframe is asked for again on the new one (the fake's shots all have keyframes).
  const asks = (each: { step: string; target: FakeTarget }) =>
    each.step === "lipsync" && step !== "video" && scene.slots[slotKey("lipsync", each.target)]?.settings.speaker
      ? "The speaker's face has to be marked again on the new keyframe."
      : null;
  // Another take of a keyframe keeps what's made from it when the shot's video in use was made from that take, as its
  // inputs say; the real API finds it by the video's plan. The fake keeps nothing else.
  const own = step === "keyframe" ? scene.slots[slotKey(step, at)] : undefined;
  const video = step === "keyframe" ? scene.slots[slotKey("video", at)] : undefined;
  const inputs = video?.selected ? (video.takes[video.selected - 1].inputs ?? []) : [];
  const videoFrom = (take: number) => inputs.some((each) => each.output === slotKey(step, at) && each.take === take);
  const keptBy = (own?.takes ?? [])
    .map((take) => take.number)
    .filter((number) => number !== own!.selected && videoFrom(number));
  return found
    .filter((each) => scene.slots[slotKey(each.step, each.target)]?.selected)
    .map((each) => ({ ...each, asks: asks(each), kept_by: keptBy }));
}

// The whole film: the project's scenes put together, in story order, as one video with its captions.

function filmSlotOf(projectId: string, step: string): FakeSlot {
  const slots = filmSlots.get(projectId) ?? {};
  filmSlots.set(projectId, slots);
  return (slots[step] ??= { takes: [], selected: null, error: null, seed: null, settings: {}, stale: false });
}

function scenesInOrder(projectId: string): FakeScene[] {
  return byPosition([...(scenes.get(projectId)?.values() ?? [])]);
}

/** What a film output is made from now: each scene's video in use, or its captions for the film's. */
function filmInputs(projectId: string, step: string): { output: string; take: number }[] {
  const from = step === "film" ? "assembly" : "subtitles";
  return scenesInOrder(projectId).map((scene) => ({ output: `scenes/${scene.number}/${from}`, take: scene.slots[from]?.selected ?? 0 }));
}

/**
 * Where the whole film's outputs stand, as GET /projects/{id}/film says, none for a workflow that doesn't make one: a
 * take is stale once what it was made from (a scene's video in use, the scenes themselves) isn't what it would be made
 * from now, as the plan's hash decides on the real API. Until every scene is put together, they wait for those that
 * aren't, which the film's job doesn't make.
 */
function filmStatus(project: Project): FakeStatus[] {
  if (project.workflow !== "film") return [];
  const all = scenesInOrder(project.id);
  const waiting = all
    .filter((scene) => !SATISFIED.includes(sceneStatus(project, scene).find((row) => row.step === "assembly")?.state ?? ""))
    .map((scene) => ({ step: "assembly", target: target({ scene: scene.number }) }));
  const unmade = all.findIndex((scene) => !scene.slots.assembly?.selected);
  const rows: FakeStatus[] = [];
  for (const step of WHOLE_FILM) {
    const slot = filmSlots.get(project.id)?.[step];
    const take = slot?.selected ? slot.takes[slot.selected - 1] : null;
    const upToDate = unmade < 0 && JSON.stringify(take?.inputs) === JSON.stringify(filmInputs(project.id, step));
    const state = !all.length ? "skipped" : slot?.error ? "failed" : take ? (upToDate ? "done" : "stale") : "pending";
    const message = !all.length ? "The film has no scenes yet" : slot?.error ?? (unmade >= 0 ? `Scene ${unmade + 1} isn't put together yet` : null);
    const captionsDone = step === "film_subtitles" || SATISFIED.includes(rows[0]?.state ?? "");
    rows.push({
      step, target: target({}), state, ready: !waiting.length && captionsDone, takes: slot?.takes.length ?? 0,
      selected: slot?.selected ?? null, message, seed: null, seed_from: null, needs: null, refusal: null, settings: {},
      waits_for: NEEDS_WORK.includes(state) ? waiting : [], remade_after: [], other_model: null, made_from: [], made_before: [], failed_again: false, run_changes: null,
    });
  }
  return rows;
}

const fields = (step: string, at: FakeTarget) => ({
  step,
  ...Object.fromEntries(Object.entries(at).filter(([, value]) => value !== null)),
});

/**
 * What a message calls a target, as on the real API (StepContext.describe): "scene 1, Shot 1, Effect 1", "scene 1,
 * Lighthouse" for one of its places, "character Mara, image Side view", or "the whole film".
 */
function nameOf(project: Project, at: FakeTarget): string {
  if (at.scene === null && at.asset_kind !== null) {
    const entries = { character: project.characters, location: project.locations, prop: project.props }[at.asset_kind];
    const entry = entries?.find((each) => each.id === at.asset_id);
    const image = project.extraImages[`${at.asset_kind}/${at.asset_id}`]?.find((each) => each.id === at.image);
    return `${at.asset_kind} ${entry?.name ?? at.asset_id}${image ? `, image ${image.label}` : ""}`;
  }
  if (at.scene === null) return "the whole film";
  const shots = scriptOf(sceneOf(project.id, at.scene))?.shots ?? [];
  const shot = shots.findIndex((each) => each.id === at.shot);
  const effect = shots[shot]?.sounds.findIndex((each) => each.id === at.effect) ?? -1;
  const place = scenesInOrder(project.id).findIndex((each) => each.number === at.scene) + 1;
  const location = at.asset_id && (project.locations.find((each) => each.id === at.asset_id)?.name ?? at.asset_id);
  return [`scene ${place}`, location, shot >= 0 && `Shot ${shot + 1}`, effect >= 0 && `Effect ${effect + 1}`].filter(Boolean).join(", ");
}

/**
 * Whether a run or a redo of one step is for an output: any of the step's, or only its shot's, its sound effect's or its
 * place's; for a redo that names its outputs, one of those while the take it's to replace is in use; for a run that names them, one of
 * those.
 */
const isOfStep = (job: FakeJob, row: FakeStatus) =>
  row.step === job.step &&
  (!job.remake || job.remake.outputs.some((each) =>
    each.shot === row.target.shot && (each.effect ?? null) === row.target.effect && each.take === row.selected)) &&
  (!job.only || job.only.outputs.some((each) =>
    (each.shot ?? null) === row.target.shot && (each.effect ?? null) === row.target.effect &&
    (!each.location || each.location === row.target.asset_id))) &&
  (job.asset_id === null || row.target.asset_id === job.asset_id) &&
  (job.shot === null || row.target.shot === job.shot) &&
  (job.effect === null || row.target.effect === job.effect);

/** What a run of a scene or of a step leaves out since its steps refuse to make it as things are, as the worker does. */
function refusedBy(job: FakeJob, project: Project): FakeStatus[] {
  if (!["run_all", "run", "redo"].includes(job.kind)) return [];
  const rows = sceneStatus(project, sceneOf(project.id, job.scene!));
  return rows.filter((row) => row.refusal && !job.without.includes(row.step) && (job.kind === "run_all" || isOfStep(job, row)));
}

/** The outputs a job makes, in order, given how the scene stands; run_all goes on until nothing is left it can make. */
function nextTarget(job: FakeJob, project: Project): FakeStatus | undefined {
  if (job.kind === "change_take") {
    const { scene, shot, effect, asset_kind, asset_id, asset_image: image } = job;
    const at = target({ scene, shot, effect, asset_kind, asset_id, image });
    return job.progress.length ? undefined : ({ step: job.step, target: at } as FakeStatus);
  }
  if (job.kind === "generate_asset") {
    const at = target({ asset_kind: job.asset_kind, asset_id: job.asset_id, image: job.asset_image });
    return job.progress.length ? undefined : { step: job.step ?? "reference_image", target: at } as FakeStatus;
  }
  if (job.kind === "make_film") {
    const done = (row: FakeStatus) => job.progress.some((each) => each.step === row.step);
    return filmStatus(project).find((row) => !done(row) && NEEDS_WORK.includes(row.state));
  }
  const scene = sceneOf(project.id, job.scene!);
  const done = (row: FakeStatus) => job.progress.some((each) => JSON.stringify(each) === JSON.stringify(fields(row.step, row.target)));
  return sceneStatus(project, scene).find((row) => {
    // No run makes what a step refuses to make, nor a scene run what it was asked to leave out.
    if (done(row) || row.refusal || job.without.includes(row.step)) return false;
    // A scene run doesn't make reference images, which have their own jobs.
    if (job.kind === "run_all") return NEEDS_WORK.includes(row.state) && row.ready && !["reference_image", "set"].includes(row.step);
    // Nor another take of the staging of a place it isn't staged at.
    return isOfStep(job, row) && ((job.kind === "redo" && (row.step !== "staging" || row.state !== "skipped")) || NEEDS_WORK.includes(row.state));
  });
}

function startJob(): FakeJob {
  const running = jobs.find((job) => job.status === "running");
  if (running) return running;
  const job = jobs.find((each) => each.status === "queued");
  if (!job) throw new HttpError(409, "No job is queued");
  job.status = "running";
  const next = nextTarget(job, projectOf(job.project_id));
  job.current = next ? [fields(next.step, next.target)] : [];
  // The script runs alone in its project, as on the real API.
  job.exclusive = next?.step === "script";
  job.waiting = refusedBy(job, projectOf(job.project_id)).map((row) => ({ ...fields(row.step, row.target), reason: row.refusal }));
  return job;
}

function enqueue(projectId: string, fieldsGiven: Partial<FakeJob>): FakeJob {
  const job: FakeJob = {
    ...{ id: jobs.length + 1, project_id: projectId, scene: null, kind: "run", step: null, shot: null, effect: null },
    ...{ asset_kind: null, asset_id: null, asset_image: null, take: null, change: null, references: [], without: [], remake: null, only: null },
    ...{ status: "queued", cancel_requested: false, progress: [] },
    ...{ current: [], exclusive: false, waiting: [], error: null, failure: null },
    ...fieldsGiven,
  };
  jobs.push(job);
  return job;
}

/**
 * Edits wait while one of the project's jobs makes the script, and an edit of an output, or deleting what holds it,
 * while that's being made (changes says which of a job's current targets the edit changes), as on the real API.
 */
function ensureEditable(projectId: string, changes: (current: Record<string, unknown>) => boolean = () => false): void {
  for (const job of jobs.filter((each) => each.project_id === projectId && each.status === "running")) {
    if (job.exclusive) {
      throw new HttpError(409, `Job ${job.id} is making the ${job.current[0].step}, and nothing else can be changed until it's done`);
    }
    const changed = job.current.find(changes);
    if (changed) throw new HttpError(409, `Job ${job.id} is making the ${changed.step} this changes; try again once it's done`);
  }
}

/** Whether a job's current target is the output. */
const isOutput = (step: string, at: FakeTarget) => (current: Record<string, unknown>) =>
  JSON.stringify(current) === JSON.stringify(fields(step, at));

/**
 * The scene and target of a slot route of a step: ?shot= and ?effect= pick a shot's or a sound effect's, and ?location=
 * one of the scene's places for its staging, which is the one it's staged at when it's left out (400 for several).
 */
function slotTarget(projectId: string, sceneNumber: string, step: string, query: string | undefined): FakeTarget {
  const params = new URLSearchParams(query ?? "");
  const location = params.get("location");
  if (stepOf(step)?.scope === "place") return stagingTarget(projectOf(projectId), sceneOf(projectId, Number(sceneNumber)), location);
  if (location) throw new HttpError(400, `${step} isn't per place`);
  return target({ scene: Number(sceneNumber), shot: params.get("shot"), effect: params.get("effect") });
}

/** The same for a route that edits the output: a scene's staging only where the scene is staged, as on the real API. */
function editedTarget(projectId: string, sceneNumber: string, step: string, query: string | undefined): FakeTarget {
  const at = slotTarget(projectId, sceneNumber, step, query);
  if (stepOf(step)?.scope === "place") ensureStagedAt(projectOf(projectId), sceneOf(projectId, Number(sceneNumber)), at.asset_id!);
  return at;
}

/** The scene's staging at a location, or without one at the place it's staged at, refused (400) when that's nowhere. */
function stagingTarget(project: Project, scene: FakeScene, location: string | null): FakeTarget {
  if (location && !project.locations.some((each) => each.id === location)) {
    throw new HttpError(400, `No location '${location}' in the bible`);
  }
  const place = location ?? onlyPlace(project, scene);
  if (!place) throw new HttpError(400, `Scene ${scene.number} has no staging: it isn't staged at any place`);
  return placeTarget(scene.number, place);
}

/** The one place the scene is staged at, or null when it's at none, refusing (400) to choose one of several. */
function onlyPlace(project: Project, scene: FakeScene): string | null {
  const [first, ...others] = stagedPlaces(project, scene);
  if (!others.length) return first ?? null;
  const names = [first, ...others].map((id) => entryOf(project, "location", id).name);
  const listed = `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  throw new HttpError(400, `Scene ${scene.number} has a staging at ${listed}: say which, by its location`);
}

/** Refuses (400) a place the scene isn't staged at. */
function ensureStagedAt(project: Project, scene: FakeScene, location: string): void {
  const why = whyUnstaged(project, scene, location);
  if (why === null) return;
  throw new HttpError(400, `Staging for ${nameOf(project, placeTarget(scene.number, location))} isn't needed: ${why}`);
}

/** The place a GET of the scene's staging is of (?location=, or where it's staged), or null while it's staged nowhere. */
function stagingAsked(project: Project, scene: FakeScene, query: string | undefined): string | null {
  const location = new URLSearchParams(query ?? "").get("location");
  if (location) ensureStagedAt(project, scene, location);
  return location ?? onlyPlace(project, scene);
}

type Handler = (request: IncomingMessage, params: string[]) => Promise<[number, unknown?]>;

// Routes after the first that needs no user require one who chose their own password, as in create_app.
const ROUTES: [string, RegExp, Handler, "public" | "user" | "active"][] = [
  ["GET", /^\/__health$/, async () => [200, {}], "public"],
  [
    "GET",
    /^\/__state$/,
    async () => [
      200,
      {
        ...{ projects: [...projects.values()], trashedProjects: [...trashedProjects.keys()], deletedProjects },
        ...{ suggestions, voiceLists, spokenSamples, jobs },
        ...{ scenes: sceneState(), workflowChanges, defaults, apiKeys, ownPlatforms, ownRates, ownLimits, planChecks },
        uploads,
      },
    ],
    "public",
  ],
  [
    "POST",
    /^\/__reset$/,
    async (request) => {
      const body = await readJson(request);
      const given = body.users as Omit<User, "id">[];
      users = new Map(given.map((user, index) => [user.username, { id: index + 1, ...user }]));
      sessions = new Map();
      tokensIssued = 0;
      projects = new Map();
      kept = new Map();
      trashedProjects = new Map();
      deletedProjects = [];
      suggestions = [];
      voiceLists = [];
      workflowChanges = [];
      spokenSamples = [];
      uploads = [];
      scenes = new Map();
      trash = new Map();
      lastDeleted = new Map();
      jobs = [];
      filmSlots = new Map();
      defaults = initialDefaults();
      apiKeys = {};
      ownPlatforms = {};
      ownRates = {};
      ownLimits = {};
      planChecks = {};
      failUploads = Boolean(body.failUploads);
      free = (body.free as string[] | undefined) ?? [];
      gaps = (body.gaps as Record<string, string> | undefined) ?? {};
      failModel = null;
      failCancels = new Set();
      demo = (body.demo as Record<string, number> | undefined) ?? null;
      rules = (body.rules as Record<string, unknown> | undefined) ?? {};
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/__fail-uploads$/,
    async () => {
      failUploads = true;
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/__fail-model\/(\w+)$/,
    async (_request, [step]) => {
      failModel = step;
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/__fail-cancel\/(\d+)$/,
    async (_request, [id]) => {
      failCancels.add(Number(id));
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/__script-uses\/([\w-]+)$/,
    async (request, [id]) => {
      const project = kept.get(id);
      if (!project) throw new HttpError(404, `No project '${id}'`);
      project.scriptUses = JSON.parse((await readBody(request)).toString());
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/auth\/login$/,
    async (request) => {
      const { username, password } = await readJson(request);
      if (typeof username !== "string" || typeof password !== "string") return [422, { detail: [{ msg: "Field required" }] }];
      const user = users.get(username);
      if (!user || user.password !== password) throw new HttpError(401, "Wrong username or password");
      const token = `token-${++tokensIssued}`;
      sessions.set(token, username);
      return [200, { token, user: publicUser(user) }];
    },
    "public",
  ],
  ["GET", /^\/deployment$/, async () => [200, { demo }], "public"],
  [
    "POST",
    /^\/auth\/guest$/,
    async () => {
      if (!demo) throw new HttpError(404, "This isn't a demo");
      const username = `guest-${users.size + 1}`;
      const user = { id: users.size + 1, username, password: "", must_change_password: false };
      users.set(username, { ...user, expires_at: GUEST_EXPIRES_AT });
      const token = `token-${++tokensIssued}`;
      sessions.set(token, username);
      return [201, { token, user: publicUser(users.get(username)!) }];
    },
    "public",
  ],
  ["GET", /^\/auth\/me$/, async (request) => [200, publicUser(userFor(request))], "user"],
  [
    "POST",
    /^\/auth\/password$/,
    async (request) => {
      const user = userFor(request);
      const body = await readJson(request);
      const current = String(body.current_password);
      const next = String(body.new_password);
      if (current !== user.password) throw new HttpError(401, "The current password is wrong");
      if (next.length < 12) throw new HttpError(400, "The new password must be at least 12 characters");
      if (next === current) throw new HttpError(400, "The new password must be different from the current one");
      user.password = next;
      user.must_change_password = false;
      for (const [token, username] of sessions) {
        if (username === user.username && token !== tokenOf(request)) sessions.delete(token);
      }
      return [200, publicUser(user)];
    },
    "user",
  ],
  [
    "POST",
    /^\/auth\/logout$/,
    async (request) => {
      sessions.delete(tokenOf(request)!);
      return [204];
    },
    "user",
  ],
  ["GET", /^\/models\?type=(\w+)$/, async (_request, [type]) => [200, listedModels(type)], "active"],
  ["GET", /^\/models$/, async () => [200, listedModels()], "active"],
  ["GET", /^\/models\/unavailable$/, async () => [200, unofferedModels()], "active"],
  ["GET", /^\/settings\/default-models$/, async () => [200, defaultModels()], "active"],
  ["GET", /^\/settings\/keys$/, async () => [200, keyInfos()], "active"],
  ["GET", /^\/settings\/prices$/, async () => [200, priceTable()], "active"],
  [
    "PUT",
    /^\/settings\/prices\/platforms\/([\w-]+)$/,
    async (request, [platform]) => {
      const listed = LIST_PLATFORMS[platform];
      if (!listed) throw new HttpError(404, `No client runs ${platform} models`);
      if (["free", "fake"].includes(listed.billing)) {
        throw new HttpError(400, `${platform}'s models cost nothing, so its billing can't be changed`);
      }
      const plan = await readJson(request);
      if (plan.billing === "allowance" && plan.plan_price === undefined && plan.plan_prices === undefined) {
        throw new HttpError(400, "an allowance needs plan_prices or plan_price");
      }
      ownPlatforms[platform] = plan;
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/settings\/prices\/platforms\/([\w-]+)$/,
    async (_request, [platform]) => {
      delete ownPlatforms[platform];
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/settings\/prices\/models\/([\w-]+)\/([\w.-]+)$/,
    async (request, [platform, id]) => {
      const { billing, rates } = (await readJson(request)) as { billing: string; rates: Record<string, number> };
      const name = `${platform}/${id}`;
      const mine = { ...ownRates[name], [billing]: rates };
      if (!Object.keys(rates).length) delete mine[billing];
      if (Object.keys(mine).length) ownRates[name] = mine;
      else delete ownRates[name];
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/settings\/prices\/models\/([\w-]+)\/([\w.-]+)$/,
    async (_request, [platform, id]) => {
      delete ownRates[`${platform}/${id}`];
      return [204];
    },
    "active",
  ],
  ["GET", /^\/settings\/limits$/, async () => [200, limitTable()], "active"],
  ["GET", /^\/settings\/plans$/, async () => [200, plans()], "active"],
  [
    "POST",
    /^\/settings\/plans\/([\w-]+)\/check$/,
    async (_request, [platform]) => {
      const plan = plans().find((each) => each.platform === platform);
      if (!plan) throw new HttpError(404, `No client runs ${platform} models`);
      planChecks[platform] = (planChecks[platform] ?? 0) + 1;
      return [200, plan];
    },
    "active",
  ],
  [
    "PUT",
    /^\/settings\/limits\/(?:groups\/([\w-]+)|models\/([\w-]+\/[\w.-]+))$/,
    async (request, [group, model]) => {
      const name = group ?? model;
      if (model && Object.values(LIST_GROUPS).some((each) => each.models.includes(model))) {
        throw new HttpError(400, `${model} shares its group's limit; set the group's instead`);
      }
      ownLimits[name] = (await readJson(request)) as Record<string, number>;
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/settings\/limits\/(?:groups\/([\w-]+)|models\/([\w-]+\/[\w.-]+))$/,
    async (_request, [group, model]) => {
      delete ownLimits[group ?? model];
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/settings\/keys\/([\w-]+)$/,
    async (request, [platform]) => {
      keyPlatform(platform);
      const key = String((await readJson(request)).key ?? "").trim();
      if (!key) throw new HttpError(400, "The key is empty");
      if (/\s/.test(key)) throw new HttpError(400, "The key has a space or a line break in it; paste the key alone");
      apiKeys[platform] = { hint: key.length >= 9 ? key.slice(-4) : null, updated_at: new Date(0).toISOString() };
      return [200, keyInfos().find((each) => each.platform === platform)];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/settings\/keys\/([\w-]+)$/,
    async (_request, [platform]) => {
      keyPlatform(platform);
      delete apiKeys[platform];
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/settings\/keys\/([\w-]+)\/test$/,
    async (request, [platform]) => {
      const { provider } = keyPlatform(platform);
      const given = (await readJson(request)).key as string | undefined;
      if (given === undefined && !apiKeys[platform]) throw new HttpError(400, `No key is set for ${provider}`);
      // The fake keeps only the hint, so the saved key works when it ends as the good one does.
      const works = given !== undefined ? given === GOOD_KEY : apiKeys[platform].hint === GOOD_KEY.slice(-4);
      return works
        ? [200, { works: true, message: `${provider} took the key.` }]
        : [200, { works: false, message: `${provider} refused the key. Check that it was copied whole and is still active.` }];
    },
    "active",
  ],
  [
    "PUT",
    /^\/settings\/default-models\/(\w+)$/,
    async (request, [type]) => {
      const body = await readJson(request);
      // The real API refuses a dropped one; here it's how a test has the catalog keep it as the default.
      const model = [...MODELS, ...DROPPED_MODELS].find((each) => each.platform === body.platform && each.id === body.model_id);
      if (!model) throw new HttpError(404, `${body.platform} has no model '${body.model_id}'`);
      if (model.type !== type) {
        throw new HttpError(400, `The default ${type} model needs a ${type} model, not ${model.type}`);
      }
      defaults[type] = modelName(model);
      return [200, defaultModels().find((each) => each.type === type)];
    },
    "active",
  ],
  ["GET", /^\/project-rules$/, async () => [200, { ...PROJECT_RULES, ...rules }], "active"],
  ["GET", /^\/workflows$/, async () => [200, WORKFLOWS], "active"],
  [
    "GET",
    /^\/workflows\/([\w-]+)\/resolved(?:\?(.*))?$/,
    async (_request, [id, query = ""]) => [200, resolvedWorkflow(id, Object.fromEntries(new URLSearchParams(query)))],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/workflow$/,
    async (_request, [id]) => {
      const project = projectOf(id);
      return [200, resolvedWorkflow(project.workflow, project.workflowChoices)];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/workflow$/,
    async (request, [id]) => {
      const project = projectOf(id);
      const { workflow, choices = {} } = (await readJson(request)) as { workflow: string; choices?: Record<string, string> };
      const resolved = resolvedWorkflow(workflow, choices);
      keepingFinished(project, () => Object.assign(project, { workflow, workflowChoices: resolved.choices }));
      workflowChanges.push({ project: id, workflow, choices: resolved.choices });
      return [200, resolved];
    },
    "active",
  ],
  [
    "GET",
    /^\/models\/([\w-]+)\/([\w-]+)\/voices$/,
    async (_request, [platform, id]) => {
      const voices = VOICES_BY_MODEL[`${platform}/${id}`];
      if (!voices) throw new HttpError(404, `${platform} has no model '${id}'`);
      voiceLists.push(`${platform}/${id}`);
      return [200, voices];
    },
    "active",
  ],
  [
    "POST",
    /^\/models\/([\w-]+)\/([\w-]+)\/voices\/([\w-]+)\/sample$/,
    async (_request, [platform, id, voice]) => {
      const voices = VOICES_BY_MODEL[`${platform}/${id}`];
      if (!voices) throw new HttpError(404, `${platform} has no model '${id}'`);
      if (!voices.some((known) => known.id === voice)) throw new HttpError(404, `${platform}/${id} has no voice '${voice}'`);
      spokenSamples.push(`${platform}/${id}/${voice}`);
      return [200, { audio_base64: SILENT_MP3, duration_seconds: 2.5 }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects$/,
    async (request) => {
      const body = await readJson(request);
      const { title, premise, style, aspect_ratio, loudness = "web" } = body as Record<string, string>;
      const models = (body.models ?? {}) as Project["models"];
      // Left out, none (the real API picks one at random for every type), so the tests that don't send them have none.
      const seeds = (body.seeds ?? {}) as Project["seeds"];
      const workflow = (body.workflow as string | undefined) ?? "film";
      const workflowChoices = (body.workflow_choices ?? {}) as Record<string, string>;
      resolvedWorkflow(workflow, workflowChoices);
      // A deleted project's ID is never given again, so the next has a number.
      const [made, taken] = [idOf(title, "project", "-"), new Set([...trashedProjects.keys(), ...deletedProjects])];
      let id = made;
      for (let number = 2; taken.has(id); number += 1) id = `${made}-${number}`;
      const existing = projects.get(id);
      if (existing) throw new HttpError(400, `Project '${existing.title}' already exists`);
      const project = {
        ...{ id, title, premise, style, aspect_ratio, loudness, models, seeds, workflow, workflowChoices },
        ...{ characters: [], locations: [], props: [], tracks: [], graphics: [], documents: [], rules: [], voices: {}, voiceSamples: {}, extraImages: {}, images: {} },
      };
      projects.set(id, project);
      // Created a second apart, so the newest is first whatever the clock.
      const before = projects.size + trashedProjects.size + deletedProjects.length;
      const created = new Date(Date.UTC(2026, 9, 1) + before * 1000).toISOString();
      const guests = Boolean(userFor(request).expires_at);
      kept.set(id, { created, guests, version: 1, steps: stepModels(models), scriptUses: [], files: {} });
      return [201, publicProject(project)];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)$/,
    async (_request, [id]) => {
      const project = projectOf(id);
      ensureEditable(id, () => true);
      trashedProjects.set(id, { project, spent: spentOn(project) });
      projects.delete(id);
      for (const job of jobs.filter((each) => each.project_id === id)) {
        if (job.status === "queued") job.status = "cancelled";
        else if (job.status === "running") job.cancel_requested = true;
      }
      if (kept.get(id)!.guests) deleteForGood(id);
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/trash\/projects$/,
    async () => {
      const trashed = [...trashedProjects.values()].reverse().map(({ project: { id, title, workflow }, spent }) => ({
        ...{ id, title, names: WORKFLOWS.find((each) => each.id === workflow)!.names, scenes: scenes.get(id)?.size ?? 0 },
        ...{ currency: "USD", spent: { ...NOTHING_SPENT, cost: spent } },
        trashed_until: new Date(Date.now() + TRASHED_FOR).toISOString(),
      }));
      return [200, trashed];
    },
    "active",
  ],
  [
    "POST",
    /^\/trash\/projects\/([\w-]+)\/restore$/,
    async (_request, [id]) => {
      projects.set(id, trashedProject(id));
      trashedProjects.delete(id);
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/trash\/projects\/([\w-]+)$/,
    async (_request, [id]) => {
      trashedProject(id);
      deleteForGood(id);
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/(character|location|prop)s$/,
    async (request, [projectId, kind]) => {
      const project = projectOf(projectId);
      const { name, description, must_match } = (await readJson(request)) as Omit<Entry, "id">;
      const entries = { character: project.characters, location: project.locations, prop: project.props }[kind]!;
      const entry: Entry = { id: idOf(name, kind), name, description, seed: null };
      if (kind === "prop") entry.must_match = Boolean(must_match);
      const existing = entries.find((other) => other.id === entry.id);
      if (existing) {
        throw new HttpError(400, `${kind[0].toUpperCase()}${kind.slice(1)} '${existing.name}' already exists`);
      }
      entries.push(entry);
      return [201, entry];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/(characters\/\w+|narrator)\/voices\/([\w-]+)$/,
    async (request, [projectId, speaker, platform]) => {
      const project = projectOf(projectId);
      const characterId = speaker.split("/")[1];
      if (characterId && !project.characters.some((character) => character.id === characterId)) {
        throw new HttpError(404, `No character '${characterId}'`);
      }
      const { voice_id } = (await readJson(request)) as Record<string, string>;
      const key = characterId ? `character/${characterId}` : "narrator";
      project.voices[key] = { ...project.voices[key], [platform]: voice_id };
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/(characters\/\w+|narrator)\/voice-sample$/,
    async (request, [projectId, speaker]) => {
      const project = projectOf(projectId);
      const characterId = speaker.split("/")[1];
      if (characterId && !project.characters.some((character) => character.id === characterId)) {
        throw new HttpError(404, `No character '${characterId}'`);
      }
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const file = form.get("file");
      if (!(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      if (form.get("consent") !== "true") {
        throw new HttpError(400, "Confirm that you have the speaker's permission to clone their voice");
      }
      const key = characterId ? `character/${characterId}` : "narrator";
      const voiceId = `clone-of-${file.name}`;
      project.voices[key] = { ...project.voices[key], fake: voiceId };
      project.voiceSamples[key] = { file: file.name, bytes: file.size, consent: true };
      kept.get(projectId)!.files[`voice/${key}`] = { data: Buffer.from(await file.arrayBuffer()), type: file.type };
      return [200, { platform: "fake", voice_id: voiceId, duration_seconds: 1 }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/takes(?:\?image=(\w+))?$/,
    async (request, [projectId, kind, assetId, image]) => {
      const project = projectOf(projectId);
      if (failUploads) throw new HttpError(409, "Can't upload reference_image for the asset yet");
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const file = form.get("file");
      if (!(file instanceof Blob)) return [422, { detail: [{ msg: "Field required" }] }];
      const data = Buffer.from(await file.arrayBuffer());
      const key = image ? `${kind}/${assetId}/${image}` : `${kind}/${assetId}`;
      project.images[key] = { bytes: data.length, png: data.subarray(0, 8).equals(PNG_SIGNATURE) };
      kept.get(projectId)!.files[key] = { data, type: "image/png" };
      return [201, {}];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/images$/,
    async (request, [projectId, kind, assetId]) => {
      const project = projectOf(projectId);
      const { label, description = "" } = (await readJson(request)) as { label: string; description?: string };
      const image = { id: idOf(label, "image"), label, description };
      const images = (project.extraImages[`${kind}/${assetId}`] ??= []);
      const existing = image.id === "main" ? "main" : images.find(({ id }) => id === image.id)?.label;
      if (existing) throw new HttpError(400, `Image '${existing}' already exists`);
      images.push(image);
      return [201, image];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/tracks$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const [name, description, file] = [form.get("name"), form.get("description"), form.get("file")];
      if (typeof name !== "string" || !(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      const [ownerKind, ownerId] = [form.get("owner_kind"), form.get("owner_id")];
      const owner = typeof ownerKind === "string" ? { kind: ownerKind, id: String(ownerId) } : null;
      // The real API reads the audio; this one only refuses files whose name says they aren't.
      if (!/\.(mp3|wav|m4a|ogg|opus|flac)$/i.test(file.name)) {
        throw new HttpError(400, "The file isn't MP3, WAV, M4A, Ogg or FLAC audio");
      }
      const track = {
        ...{ id: idOf(name, "track"), name, description: String(description ?? ""), kind: String(form.get("kind")) },
        ...{ owner, file: file.name, bytes: file.size },
      };
      project.tracks.push(track);
      kept.get(projectId)!.files[`track/${track.id}`] = { data: Buffer.from(await file.arrayBuffer()), type: "audio/mpeg" };
      return [201, { ...track, duration_seconds: 1 }];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/rules$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      ensureEditable(projectId);
      const rules = ((await readJson(request)).rules as string[]).map((rule) => rule.trim());
      if (rules.some((rule) => !rule)) throw new HttpError(400, "A rule can't be empty");
      project.rules = rules;
      return [200, rules];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/documents$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      const { name, text } = (await readJson(request)) as Record<string, string>;
      const document = { id: idOf(name, "document"), name, text };
      project.documents.push(document);
      return [201, document];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects$/,
    async () => {
      const summaries = [...projects.values()].map(({ id, title, premise, aspect_ratio, workflow }) => ({
        ...{ id, title, premise, aspect_ratio, created_at: kept.get(id)!.created },
        ...{ workflow, workflow_name: WORKFLOWS.find((each) => each.id === workflow)?.name ?? workflow },
      }));
      return [200, summaries.sort((a, b) => b.created_at.localeCompare(a.created_at))];
    },
    "active",
  ],
  ["GET", /^\/projects\/([\w-]+)$/, async (_request, [id]) => [200, publicProject(projectOf(id))], "active"],
  [
    "GET",
    /^\/projects\/([\w-]+)\/script-uses$/,
    async (_request, [id]) => {
      projectOf(id);
      return [200, kept.get(id)!.scriptUses];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/shot-references$/,
    async (request, [id]) => {
      projectOf(id);
      const { shots } = (await readJson(request)) as {
        shots: Pick<FakeShot, "characters" | "location" | "props" | "images" | "last_frame">[];
      };
      // A pretend rule: the keyframe takes every image, the video only the first.
      const limits = [
        { step: "keyframe", label: "Keyframe", max_reference_images: 4 },
        { step: "end_frame", label: "End frame", max_reference_images: 4 },
        { step: "video", label: "Video", max_reference_images: 1 },
      ];
      const references = ({ characters, location, props, images }: (typeof shots)[number]) => {
        const shown = [
          ...characters.map((entry) => ["character", entry]),
          ...(location ? [["location", location]] : []),
          ...props.map((entry) => ["prop", entry]),
        ];
        const chosen = shown.flatMap(([kind, entry]) =>
          (images[entry]?.length ? images[entry] : ["main"]).map((image) => ({ kind, id: entry, image: image === "main" ? null : image })),
        );
        return chosen.map((reference, index) => ({ ...reference, steps: index ? ["keyframe"] : ["keyframe", "video"] }));
      };
      const picturedBy = shots.map((shot) => (shot.last_frame ? ["keyframe", "end_frame", "video"] : ["keyframe", "video"]));
      return [200, { limits, shots: shots.map(references), pictured_by: picturedBy }];
    },
    "active",
  ],
  [
    "PATCH",
    /^\/projects\/([\w-]+)$/,
    async (request, [id]) => {
      const project = projectOf(id);
      Object.assign(project, await readJson(request));
      return [200, publicProject(project)];
    },
    "active",
  ],
  ["GET", /^\/projects\/([\w-]+)\/models$/, async (_request, [id]) => [200, projectStepModels(projectOf(id))], "active"],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/models\/(\w+)$/,
    async (request, [id, step]) => {
      projectOf(id);
      if (!(step in PROJECT_RULES.model_steps)) throw new HttpError(400, `Unknown step '${step}'`);
      if (failModel === step) {
        failModel = null;
        throw new HttpError(409, `Project '${id}' was changed by someone else since it was loaded`);
      }
      kept.get(id)!.steps[step] = (await readJson(request)) as { platform: string; model_id: string };
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/seeds\/(\w+)$/,
    async (request, [id, type]) => {
      const project = projectOf(id);
      if (!PROJECT_RULES.model_types.includes(type)) throw new HttpError(422, `Unknown model type '${type}'`);
      const { seed } = (await readJson(request)) as { seed: number | null };
      if (seed === null) delete project.seeds[type];
      else project.seeds[type] = seed;
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/(character|location|prop)s\/(\w+)\/seed$/,
    async (request, [projectId, kind, id]) => {
      const entry = entryOf(projectOf(projectId), kind, id);
      const { seed } = (await readJson(request)) as { seed: number | null };
      if (seed !== null && entry.must_match) {
        throw new HttpError(400, `Upload a reference image of ${entry.name}: it must match the real object exactly`);
      }
      entry.seed = seed;
      return [204];
    },
    "active",
  ],
  [
    "PATCH",
    /^\/projects\/([\w-]+)\/(character|location|prop)s\/(\w+)$/,
    async (request, [projectId, kind, id]) => {
      const entry = entryOf(projectOf(projectId), kind, id);
      Object.assign(entry, await readJson(request));
      return [200, entry];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/(character|location|prop)s\/(\w+)$/,
    async (_request, [projectId, kind, id]) => {
      const project = projectOf(projectId);
      const entries = entriesOf(project, kind);
      entries.splice(entries.indexOf(entryOf(project, kind, id)), 1);
      // Its images, extra images, voice and recording go with it, and its tracks become the project's.
      const files = kept.get(projectId)!.files;
      for (const key of Object.keys(project.images)) if (key.startsWith(`${kind}/${id}`)) delete project.images[key];
      for (const key of Object.keys(files)) if (key.startsWith(`${kind}/${id}`)) delete files[key];
      delete project.extraImages[`${kind}/${id}`];
      delete project.voices[`${kind}/${id}`];
      delete project.voiceSamples[`${kind}/${id}`];
      for (const track of project.tracks) if (track.owner?.kind === kind && track.owner.id === id) track.owner = null;
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/images\/(\w+)$/,
    async (_request, [projectId, kind, id, imageId]) => {
      const project = projectOf(projectId);
      const images = project.extraImages[`${kind}/${id}`] ?? [];
      const index = images.findIndex((image) => image.id === imageId);
      if (index < 0) throw new HttpError(404, `No image '${imageId}'`);
      images.splice(index, 1);
      if (images.length === 0) delete project.extraImages[`${kind}/${id}`];
      delete project.images[`${kind}/${id}/${imageId}`];
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/tracks\/(\w+)\/file$/,
    async (request, [projectId, id]) => {
      const project = projectOf(projectId);
      const track = project.tracks.find((other) => other.id === id);
      if (!track) throw new HttpError(404, `No track '${id}'`);
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const file = form.get("file");
      if (!(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      Object.assign(track, { file: file.name, bytes: file.size });
      kept.get(projectId)!.files[`track/${id}`] = { data: Buffer.from(await file.arrayBuffer()), type: "audio/mpeg" };
      return [200, { ...track, duration_seconds: 1 }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)(?:\?image=(\w+))?$/,
    async (_request, [projectId, kind, id, image]) => {
      const project = projectOf(projectId);
      entryOf(project, kind, id);
      // One take at most: the image uploaded or made last.
      const uploaded = project.images[image ? `${kind}/${id}/${image}` : `${kind}/${id}`];
      const take = { number: 1, content: null, prompt: "", source: "uploaded", duration_seconds: null, seed: null, model: null, inputs: null, left_out: [], created_at: null };
      return [200, { status: {}, slot: { takes: uploaded ? [take] : [], selected: uploaded ? 1 : null, error: null, seed: null } }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/file\?(.*)$/,
    async (_request, [projectId, kind, id, query]) => {
      const image = new URLSearchParams(query).get("image");
      return fileOf(projectId, image ? `${kind}/${id}/${image}` : `${kind}/${id}`);
    },
    "active",
  ],
  [
    "PATCH",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/images\/(\w+)$/,
    async (request, [projectId, kind, id, imageId]) => {
      const image = projectOf(projectId).extraImages[`${kind}/${id}`]?.find((other) => other.id === imageId);
      if (!image) throw new HttpError(404, `No image '${imageId}'`);
      // What's left out stays as it is.
      const { label, description } = (await readJson(request)) as { label?: string; description?: string };
      if (label !== undefined) image.label = label;
      if (description !== undefined) image.description = description;
      return [200, image];
    },
    "active",
  ],
  [
    "PATCH",
    /^\/projects\/([\w-]+)\/(track|document)s\/(\w+)$/,
    async (request, [projectId, kind, id]) => {
      const project = projectOf(projectId);
      const items: { id: string }[] = kind === "track" ? project.tracks : project.documents;
      const item = items.find((other) => other.id === id);
      if (!item) throw new HttpError(404, `No ${kind} '${id}'`);
      Object.assign(item, await readJson(request));
      return [200, item];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/(track|document)s\/(\w+)$/,
    async (_request, [projectId, kind, id]) => {
      const project = projectOf(projectId);
      const items: { id: string }[] = kind === "track" ? project.tracks : project.documents;
      const index = items.findIndex((other) => other.id === id);
      if (index < 0) throw new HttpError(404, `No ${kind} '${id}'`);
      items.splice(index, 1);
      return [204];
    },
    "active",
  ],
  ["GET", /^\/projects\/([\w-]+)\/tracks\/(\w+)\/file$/, async (_request, [id, track]) => fileOf(id, `track/${track}`), "active"],
  [
    "POST",
    /^\/projects\/([\w-]+)\/graphics$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      ensureEditable(projectId);
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const [name, file] = [form.get("name"), form.get("file")];
      if (typeof name !== "string" || !(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      const data = Buffer.from(await file.arrayBuffer());
      const id = idOf(name, "graphic");
      const existing = project.graphics.find((other) => other.id === id);
      if (existing) throw new HttpError(400, `Graphic '${existing.name}' already exists`);
      const graphic = { id, name, ...pngSize(data), content_hash: createHash("sha256").update(data).digest("hex") };
      project.graphics.push(graphic);
      kept.get(projectId)!.files[`graphic/${id}`] = { data, type: "image/png" };
      return [201, { ...graphic, media_key: `${projectId}/graphics/${id}/graphic.png` }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/graphics\/(\w+)\/file$/,
    async (_request, [id, graphic]) => fileOf(id, `graphic/${graphic}`),
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/graphics\/(\w+)$/,
    async (_request, [projectId, id]) => {
      const project = projectOf(projectId);
      ensureEditable(projectId);
      const index = project.graphics.findIndex((other) => other.id === id);
      if (index < 0) throw new HttpError(404, `No graphic '${id}'`);
      project.graphics.splice(index, 1);
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/(?:characters\/(\w+)|narrator)\/voice-sample\/file$/,
    async (_request, [id, character]) => fileOf(id, `voice/${character ? `character/${character}` : "narrator"}`),
    "active",
  ],
  [
    "POST",
    /^\/__jobs\/start$/,
    async () => [200, startJob()],
    "public",
  ],
  [
    "POST",
    /^\/__jobs\/finish$/,
    async () => {
      const job = startJob();
      const project = projectOf(job.project_id);
      const inUse = job.if_current ? slotOf(sceneOf(project.id, job.scene!), "script").selected : null;
      if (job.if_current && inUse !== job.take) {
        const reason = `take ${inUse} is in use now`;
        const error = `Take ${job.take} of the script for scene ${job.scene} wasn't changed: ${reason}`;
        const failure = { ...fields("script", target({ scene: job.scene })), reason, more: 0, rest_made: false };
        Object.assign(job, { status: "failed", current: [], exclusive: false, waiting: [], error, failure });
        return [200, job];
      }
      // Another model was chosen for the step since, which nobody was shown: it makes nothing.
      if (job.remake && modelOf(project, job.step!) !== job.remake.model) {
        const now = `${stepOf(job.step!)!.label} is made with ${modelOf(project, job.step!)} now`;
        const error = `${now}, so nothing more was made again with ${job.remake.model}`;
        Object.assign(job, { status: "failed", current: [], exclusive: false, waiting: [], error });
        return [200, job];
      }
      // A run's too, as far as what it's still to make calls a model.
      const next = job.only && nextTarget(job, project);
      const called = next && modelCalled(project, sceneOf(project.id, job.scene!), next.step, next.target);
      if (job.only && called && called !== job.only.model) {
        const error = `${stepOf(job.step!)!.label} is made with ${called} now, so nothing more was made` +
          (job.only.model ? ` with ${job.only.model}` : "");
        Object.assign(job, { status: "failed", current: [], exclusive: false, waiting: [], error });
        return [200, job];
      }
      const makeOne = (step: string, at: FakeTarget) => {
        const scene = job.scene === null ? null : sceneOf(project.id, job.scene);
        if (job.kind === "change_take") change(project, scene, job, at);
        else make(project, scene, step, at);
        job.progress.push(fields(step, at));
      };
      if (job.cancel_requested) {
        // Asked to cancel, it finishes what it's making and starts nothing more.
        for (const { step, ...at } of job.current) makeOne(String(step), target(at));
      } else {
        for (let next = nextTarget(job, project); next; next = nextTarget(job, project)) makeOne(next.step, next.target);
      }
      // It ends cancelled only when that left something of it unmade: something to make, or that a step refuses.
      const left = job.cancel_requested && (nextTarget(job, project) !== undefined || refusedBy(job, project).length > 0);
      Object.assign(job, { status: left ? "cancelled" : "succeeded", current: [], exclusive: false, waiting: [] });
      // What it left out fails it at the end, named as on the real API, unless it was asked to cancel.
      const [refused, ...others] = job.cancel_requested ? [] : refusedBy(job, project);
      if (refused) {
        const { step, target: at, refusal } = refused;
        const lead = job.progress.length ? "Everything else it could make is made, but " : "";
        const more = others.length ? ` (and ${others.length} more failed)` : "";
        // Its step by its label, as the pages show it: in lower case after the lead, which it follows in the sentence.
        const label = stepOf(step)?.label ?? step;
        const said = lead ? label.toLowerCase() : label;
        Object.assign(job, {
          status: "failed",
          error: `${lead}${said} failed for ${nameOf(project, at)}: ${refusal}${more}`,
          // The same in parts, with the refusal as the output's status says it.
          failure: { ...fields(step, at), reason: refusal, more: others.length, rest_made: job.progress.length > 0 },
        });
      }
      return [200, job];
    },
    "public",
  ],
  [
    "POST",
    /^\/__jobs\/fail$/,
    async (request) => {
      const job = startJob();
      const { reason } = (await readJson(request)) as { reason: string };
      const [making] = job.current;
      let ended: Pick<FakeJob, "error" | "failure"> = { error: reason, failure: null };
      if (making) {
        const { step: made, ...where } = making;
        const [step, at] = [String(made), target(where)];
        // A failed change of a take leaves its output as it was, as Pipeline.change_take and fail_change do.
        if (job.scene !== null && job.kind !== "change_take") {
          slotOf(sceneOf(job.project_id, job.scene), slotKey(step, at)).error = reason;
        }
        // The sentence names the output, as the real API's does; the parts leave that to the page's own words.
        const label = stepOf(step)?.label ?? step;
        const name = nameOf(projectOf(job.project_id), at);
        const error =
          job.kind === "change_take"
            ? `Changing take ${job.take} of the ${label.toLowerCase()} for ${name} failed: ${reason}`
            : `${label} failed for ${name}: ${reason}`;
        ended = { error, failure: { ...making, reason, more: 0, rest_made: false } };
      }
      Object.assign(job, { status: "failed", current: [], exclusive: false, waiting: [], ...ended });
      return [200, job];
    },
    "public",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes$/,
    async (_request, [projectId]) => {
      const project = projectOf(projectId);
      const summaries = scenesInOrder(projectId).map((scene) => {
        const rows = sceneStatus(project, scene);
        const states: Record<string, number> = {};
        for (const row of rows) states[row.state] = (states[row.state] ?? 0) + 1;
        const script = scriptOf(scene);
        const cover = script?.shots.find((shot) => scene.slots[`keyframe/${shot.id}`]?.selected)?.id ?? null;
        const take = scene.slots.script?.selected;
        const state = rows.find((row) => row.step === "script")!.state;
        const inUse = script && take ? { take, state, rules: script.rules ?? [] } : null;
        const { number, direction } = scene;
        // Everything in a scene goes into its video here, so whatever needs work leaves the video behind, but for what
        // only failed at another take.
        const needsWork = rows.filter((row) => NEEDS_WORK.includes(row.state));
        const current = (row: FakeStatus) => row.state === "failed" && !!row.selected && !scene.slots[slotKey(row.step, row.target)]?.stale;
        const video_behind = scene.slots.assembly?.selected
          ? [...new Set(needsWork.filter((row) => !current(row)).map((row) => row.step))]
          : null;
        const remade = rows.filter((row) => row.remade_after.length > 0);
        const update_can_cost = !!video_behind?.length && [...needsWork, ...remade].some((row) => TAKE_COSTS[row.step] > 0);
        return { number, direction, summary: script?.summary ?? null, shots: script?.shots.length ?? 0, cover_shot: cover, states,
                 script: inUse, video_behind, update_can_cost };
      });
      return [200, summaries];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/numbering$/,
    async (_request, [projectId]) => {
      projectOf(projectId);
      const numbering = scenesInOrder(projectId).map((scene) => ({
        number: scene.number,
        shots: (scriptOf(scene)?.shots ?? []).map((shot) => ({
          id: shot.id!,
          effects: (shot.sounds ?? []).map((effect) => effect.id!),
        })),
      }));
      return [200, numbering];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes$/,
    async (request, [projectId]) => {
      projectOf(projectId);
      ensureEditable(projectId);
      const body = (await readJson(request)) as { direction?: string | null; target_seconds?: number | null; after?: number | null };
      const { direction = null, target_seconds = null, after } = body;
      const byNumber = scenes.get(projectId) ?? new Map<number, FakeScene>();
      scenes.set(projectId, byNumber);
      // Never the number of one in the trash, which has it back once it's restored, nor of one deleted for good.
      const number = Math.max(lastDeleted.get(projectId) ?? 0, ...byNumber.keys(), ...trashOf(projectId).keys()) + 1;
      const editing: FakeEditing = {
        ...{ opening: { fade_seconds: 0, black_seconds: 0 }, ending: { fade_seconds: 1, black_seconds: 0 }, cuts: {} },
        ...{ shots: {}, music: UNPLACED, ambience: UNPLACED, end_card: null },
      };
      const position = Math.max(0, ...[...byNumber.values(), ...trashOf(projectId).values()].map((scene) => scene.position)) + 1;
      const scene = { number, position, direction, target_seconds, editing, slots: {}, nextShot: 1, nextEffect: 1 };
      // Left out, it's at the end.
      if (after !== undefined) putAfter(projectId, scene, after);
      byNumber.set(number, scene);
      return [201, { number }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)$/,
    async (_request, [projectId, number]) => {
      const { direction, target_seconds, editing, slots } = sceneOf(projectId, Number(number));
      return [200, { number: Number(number), direction, target_seconds, editing, slots }];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)$/,
    async (_request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      // The whole film is made from every scene's video.
      ensureEditable(projectId, (current) => current.scene === Number(number) || WHOLE_FILM.includes(String(current.step)));
      scenes.get(projectId)!.delete(Number(number));
      trashOf(projectId).set(Number(number), scene);
      for (const job of jobs.filter((each) => each.project_id === projectId && each.scene === Number(number))) {
        if (job.status === "queued") job.status = "cancelled";
        else if (job.status === "running") job.cancel_requested = true;
      }
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/trash\/scenes$/,
    async (_request, [projectId]) => {
      const trashed = [...trashOf(projectId).values()].reverse().map((scene) => {
        const [{ number, direction }, script] = [scene, scriptOf(scene)];
        const [summary, shots] = [script?.summary ?? null, script?.shots.length ?? 0];
        return { number, direction, summary, shots, trashed_until: new Date(Date.now() + TRASHED_FOR).toISOString() };
      });
      return [200, trashed];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/trash\/scenes\/(\d+)\/restore$/,
    async (_request, [projectId, number]) => {
      scenes.get(projectId)!.set(Number(number), outOfTrash(projectId, Number(number)));
      return [204];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)\/trash\/scenes\/(\d+)$/,
    async (_request, [projectId, number]) => {
      outOfTrash(projectId, Number(number));
      lastDeleted.set(projectId, Math.max(lastDeleted.get(projectId) ?? 0, Number(number)));
      jobs = jobs.filter((job) => !(job.project_id === projectId && job.scene === Number(number)));
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/place$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const { after } = (await readJson(request)) as { after: number | null };
      if (after === scene.number) throw new HttpError(400, "A scene can't go after itself");
      putAfter(projectId, scene, after);
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/direction$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      scene.direction = ((await readJson(request)) as { direction: string | null }).direction;
      // The script was written from it.
      if (scene.slots.script?.selected) scene.slots.script.stale = true;
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/edges$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const { opening, ending } = (await readJson(request)) as { opening: FakeEdge; ending: FakeEdge };
      scene.editing = { ...scene.editing, opening, ending };
      markEdited(scene);
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/cuts\/(\w+)$/,
    async (request, [projectId, number, shot]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const shots = scriptOf(scene)?.shots.map((each) => each.id) ?? [];
      if (!shots.includes(shot)) throw new HttpError(404, `Scene ${number}'s script has no shot '${shot}'`);
      if (shot === shots[0]) throw new HttpError(400, `${shot} is the scene's first shot, so no shot comes before it`);
      const cut = (await readJson(request)) as { kind: string; seconds: number };
      const cuts = Object.fromEntries(Object.entries(scene.editing.cuts).filter(([key]) => key !== shot));
      scene.editing = { ...scene.editing, cuts: cut.kind === "cut" ? cuts : { ...cuts, [shot]: cut } };
      markEdited(scene);
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/target-length$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const seconds = ((await readJson(request)) as { target_seconds: number | null }).target_seconds;
      if (seconds !== null && !(Number.isInteger(seconds) && seconds > 0)) {
        return [422, { detail: [{ msg: "Input should be greater than 0" }] }];
      }
      // The script was written to it, as to the direction.
      if (seconds !== scene.target_seconds && scene.slots.script?.selected) scene.slots.script.stale = true;
      scene.target_seconds = seconds;
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/length$/,
    async (_request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      const script = scriptOf(scene);
      if (!script) throw new HttpError(409, `Scene ${number} has no script yet`);
      const shots = Object.fromEntries(script.shots.map((shot) => [shot.id!, shotSeconds(shot)]));
      return [200, { seconds: layOut(scene, script).seconds, target_seconds: scene.target_seconds, shots }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/timeline$/,
    async (_request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      const script = scriptOf(scene);
      if (!script) throw new HttpError(409, `Scene ${number} has no script yet`);
      return [200, timelineOf(projectOf(projectId), scene, script)];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/editing$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const script = scriptOf(scene);
      if (!script) throw new HttpError(409, `Scene ${number} has no script yet`);
      const body = (await readJson(request)) as {
        editing: FakeEditing;
      };
      const { editing } = body;
      // One of the API's checks, as it words it: a transition takes at most half of each shot it touches.
      script.shots.forEach((shot, index) => {
        const cut = editing.cuts[shot.id!];
        if (!cut || index === 0) return;
        const used = cut.kind === "dissolve" ? cut.seconds : cut.seconds / 2;
        const name = cut.kind === "dissolve" ? "dissolve" : "fade through black";
        for (const other of [script.shots[index - 1], shot]) {
          const edit = shotEditOf(scene, editing, other.id!);
          const plays = shotSeconds(other) - (edit?.trim_start_seconds ?? 0) - (edit?.trim_end_seconds ?? 0);
          if (used > plays / 2) {
            throw new HttpError(400, `The ${name} into ${shot.id} is ${cut.seconds}s, but a transition can take at most half ` +
              `of a shot, and ${other.id}'s clip is ${plays}s`);
          }
        }
      });
      // The mouth was synced to where the line was: a line that moves for the video take in use puts lip sync out of
      // date. The script stays as it is.
      for (const shot of script.shots) {
        const line = (edits: FakeEditing) => shotEditOf(scene, edits, shot.id!)?.line_start_seconds ?? shot.line_start_seconds ?? 0;
        const lipsync = scene.slots[`lipsync/${shot.id}`];
        if (lipsync?.selected && line(editing) !== line(scene.editing)) lipsync.stale = true;
      }
      scene.editing = editing;
      markEdited(scene);
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/status$/,
    async (_request, [projectId, number]) => [200, sceneStatus(projectOf(projectId), sceneOf(projectId, Number(number)))],
    "active",
  ],
  // A project staged in 3D: a location's set (the asset routes with ?step=set), a scene's staging, what there is to draw
  // of either, and the pictures of them, which are the fake's image.
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/location\/([\w-]+)\?step=set$/,
    async (_request, [projectId, id]) => {
      const project = projectOf(projectId);
      entryOf(project, "location", id);
      const { selected, settings } = setRow(project, id);
      const made = (project.sets?.[id] ?? []).map((take, index) => ({
                     number: index + 1, content: setOf(project, id, take), prompt: "", source: take.source,
                     duration_seconds: null, seed: null, model: "fake/pretend", inputs: null, left_out: [], created_at: null }));
      return [200, { status: {}, slot: { takes: made, selected, error: null, seed: null, settings } }];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/assets\/location\/([\w-]+)\/settings\?step=set$/,
    async (request, [projectId, id]) => {
      const project = projectOf(projectId);
      entryOf(project, "location", id);
      ensureEditable(projectId, isOutput("set", target({ asset_kind: "location", asset_id: id })));
      const { needed = true } = (await readJson(request)) as { needed?: boolean };
      keepingFinished(project, () => {
        project.setsOff = [...(project.setsOff ?? []).filter((each) => each !== id), ...(needed ? [] : [id])];
      });
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/locations\/([\w-]+)\/set\/parts$/,
    async (_request, [projectId, id]) => {
      const project = projectOf(projectId);
      const { selected } = setRow(project, id);
      if (!selected) throw new HttpError(409, `${entryOf(project, "location", id).name} has no set yet`);
      return [200, { take: selected, room: roomIn(project, id), look: STAGE.parts.look, parts: partsIn(project, id) }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/locations\/([\w-]+)\/set$/,
    async (_request, [projectId, id]) => {
      const project = projectOf(projectId);
      entryOf(project, "location", id);
      ensureStaged(project);
      // One that's turned off has no take in use.
      const take = setRow(project, id).selected && project.sets?.[id]?.at(-1);
      return [200, take ? setOf(project, id, take) : null];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/locations\/([\w-]+)\/set(?:\?take=(\d+))?$/,
    async (request, [projectId, id, take]) => {
      const project = projectOf(projectId);
      const { name } = entryOf(project, "location", id);
      ensureEditable(projectId, isOutput("set", target({ asset_kind: "location", asset_id: id })));
      const inUse = setRow(project, id).selected;
      if (take && Number(take) !== inUse) {
        const now = inUse ? `${name}'s set is take ${inUse} now` : `${name} has no set now`;
        throw new HttpError(409, `Nothing was saved: ${now}, and this was changed from take ${take}`);
      }
      const content = (await readJson(request)) as FakeSet;
      keepingFinished(project, () => addSet(project, id, "edited", content));
      return [204];
    },
    "active",
  ],
  // What saving a set would do in every scene staged there; it saves nothing.
  [
    "POST",
    /^\/projects\/([\w-]+)\/locations\/([\w-]+)\/set\/check$/,
    async (request, [projectId, id]) => {
      const project = projectOf(projectId);
      entryOf(project, "location", id);
      const set = (await readJson(request)) as FakeSet;
      // Where the images' cameras stood is the fake's own.
      const written = (each: FakeSet | undefined) => JSON.stringify({ ...each, cameras: null });
      // With the set turned off, nothing is made from it.
      const inUse = setRow(project, id).selected;
      const same = !inUse || written(set) === written(project.sets?.[id]?.at(-1)?.content);
      const scenesThere = same ? [] : stagedIn(project, id, set).filter(({ scene }) => whyUnstaged(project, scene, id) === null);
      const found = scenesThere.flatMap(({ scene, unseated }) => {
        // Not one that has left the place since, though the staging still has its camera.
        const shots = scriptOf(scene)!.shots.flatMap((shot) => (shot.location === id ? [shot.id!] : []));
        const staging = { step: "staging", target: placeTarget(scene.number, id), asks: null, kept_by: [], why: unseated };
        const plates = shots.map((shot) => ({ step: "plate", target: target({ scene: scene.number, shot }) }));
        return [...(unseated && !stagingSlot(scene, id)?.stale ? [staging] : []), ...putOutBy(scene, plates)];
      });
      const cost = found.reduce((sum, { step }) => sum + (TAKE_COSTS[step] ?? 0), 0);
      return [200, { out_of_date: found.map((each) => ({ why: null, ...each })), cost, unknown: 0, currency: "USD", take: inUse }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/location\/([\w-]+)\/jobs\?step=set$/,
    async (_request, [projectId, id]) => {
      entryOf(projectOf(projectId), "location", id);
      return [202, enqueue(projectId, { kind: "generate_asset", step: "set", asset_kind: "location", asset_id: id, asset_image: null })];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/location\/([\w-]+)\/(costs|change-references|dependents)\?step=set(?:&newest=\d+)?$/,
    async (_request, [projectId, id, what]) => {
      entryOf(projectOf(projectId), "location", id);
      if (what === "dependents") return [200, []];
      // A set is changed with words alone.
      if (what === "change-references") return [200, { max: 0, suggested: {}, available: [] }];
      const output = { step: "set", target: target({ asset_kind: "location", asset_id: id }), spent: NOTHING_SPENT,
                       per_take: TAKE_COSTS.set, model: modelOf(projectOf(projectId), "set"), takes_per_output: 1, expected: 0, needs_work: false, gap: null, take_gap: null };
      return [200, { currency: "USD", output, takes: [], changes: [1, 2, 3].map((take) => changeCost(output.step, output.model, take)) }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/staging(?:\?(.*))?$/,
    async (_request, [projectId, number, query]) => {
      const scene = sceneOf(projectId, Number(number));
      const location = stagingAsked(projectOf(projectId), scene, query);
      return [200, location === null ? null : stagingInUse(scene, location)];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/staging(?:\?take=(\d+))?$/,
    async (request, [projectId, number, take]) => {
      const scene = sceneOf(projectId, Number(number));
      const staging = (await readJson(request)) as FakeStaging;
      const at = placeTarget(scene.number, staging.location);
      ensureEditable(projectId, isOutput("staging", at));
      ensureStaged(projectOf(projectId));
      const inUse = stagingSlot(scene, staging.location)?.selected;
      if (take && Number(take) !== inUse) {
        throw new HttpError(409, `Nothing was saved: the scene is staged as take ${inUse} now, and this was changed from take ${take}`);
      }
      const problems = stagingProblems(scene, staging);
      if (problems.length) throw new HttpError(400, problems.join("; "));
      ensureStagedAt(projectOf(projectId), scene, staging.location);
      const changed = restaged(scene, staging);
      addTake(slotOf(scene, slotKey("staging", at)), "edited", staging);
      for (const each of changed) {
        const slot = scene.slots[slotKey(each.step, each.target)];
        if (slot?.selected) slot.stale = true;
      }
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/staging\/parts(?:\?(.*))?$/,
    async (_request, [projectId, number, query]) => {
      const project = projectOf(projectId);
      const scene = sceneOf(projectId, Number(number));
      ensureStaged(project);
      return [200, stagingParts(project, scene, stagingAsked(project, scene, query))];
    },
    "active",
  ],
  // What saving a staging would do; it saves nothing.
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/staging\/check$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureStaged(projectOf(projectId));
      const staging = (await readJson(request)) as FakeStaging;
      const why = whyUnstaged(projectOf(projectId), scene, staging.location);
      const name = nameOf(projectOf(projectId), placeTarget(scene.number, staging.location));
      const wrong = stagingProblems(scene, staging);
      const problems = !wrong.length && why ? [`Staging for ${name} isn't needed: ${why}`] : wrong;
      const found = problems.length ? [] : putOutBy(scene, restaged(scene, staging));
      return [200, { problems, out_of_date: found, take: stagingSlot(scene, staging.location)?.selected ?? null }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/(?:scenes\/\d+\/shots\/[\w-]+|locations\/[\w-]+\/set)\/view(?:\?.*)?$/,
    async () => [200, { file: MEDIA_FILES.image.data, type: MEDIA_FILES.image.type }],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/script$/,
    async (_request, [projectId, number]) => {
      const script = scriptOf(sceneOf(projectId, Number(number)));
      if (!script) throw new HttpError(409, `Scene ${number} has no script yet`);
      return [200, script];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/script$/,
    async (request, [projectId, number]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId);
      const before = scriptOf(scene);
      const script = prepareScript(scene, (await readJson(request)) as FakeScript);
      if (!Array.isArray(script.shots)) return [422, { detail: [{ msg: "Field required" }] }];
      const missing = script.shots.find((shot) => shot.line_kind === "dialogue" && !shot.speaker);
      if (missing) throw new HttpError(400, `${missing.id} is dialogue, so it needs a speaker`);
      // What it was told of the sets is the server's to say.
      script.sets = before ? before.sets : setsInWords(projectOf(projectId));
      addTake(slotOf(scene, "script"), "edited", script as unknown as Record<string, unknown>);
      // What a changed shot made goes out of date.
      for (const shot of script.shots) {
        const old = before?.shots.find((each) => each.id === shot.id);
        if (!old || (old.visual === shot.visual && old.line === shot.line)) continue;
        for (const step of ["voice", "keyframe", "video", "lipsync"]) {
          const slot = scene.slots[`${step}/${shot.id}`];
          if (slot?.selected) slot.stale = true;
        }
      }
      for (const { id } of before ? projectOf(projectId).locations : []) restageShots(scene, id, before!, script);
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/changes(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      const scene = sceneOf(projectId, Number(number));
      const at = editedTarget(projectId, number, step, query);
      type Body = { take: number; change?: string; references?: FakeJob["references"]; shots?: string[] | null; keep_as_rule?: boolean; if_current?: boolean };
      const { take, change: words = "", references = [], shots = null, keep_as_rule = false, if_current = false } = (await readJson(request)) as Body;
      if (step === "script") {
        const script = slotOf(scene, "script").takes[take - 1]?.content as FakeScript | undefined;
        if (!script) throw new HttpError(404, `The script of scene ${number} has no take ${take}`);
        if (keep_as_rule && !words.trim()) throw new HttpError(400, "Describe the rule to keep");
        const project = projectOf(projectId);
        if (!words.trim() && !project.rules.length && !beforeSets(project, scene, script).length) throw new HttpError(400, "Describe the change to make");
        if (shots && !shots.length) throw new HttpError(400, "Choose the shots to change");
        const fieldsGiven = { scene: scene.number, kind: "change_take", step, take, change: words.trim(), shots, keep_as_rule, if_current };
        return [202, enqueue(projectId, fieldsGiven)];
      }
      if (!words.trim()) throw new HttpError(400, "Describe the change to make");
      const info = stepOf(step);
      if (!info?.changeable) {
        throw new HttpError(400, `Only images and videos can be changed by describing the change, not a ${info?.label.toLowerCase() ?? step} take`);
      }
      if (!slotOf(scene, slotKey(step, at)).takes[take - 1]) throw new HttpError(404, `${step} has no take ${take}`);
      const fieldsGiven = { scene: scene.number, kind: "change_take", step, shot: at.shot, effect: at.effect, take, change: words.trim() };
      const place = { asset_kind: at.asset_kind, asset_id: at.asset_id };
      return [202, enqueue(projectId, { ...fieldsGiven, ...place, references })];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/costs$/,
    async (_request, [projectId, number]) => [200, sceneCosts(projectOf(projectId), sceneOf(projectId, Number(number)))],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/costs$/,
    async (_request, [projectId]) => {
      const project = projectOf(projectId);
      const each = scenesInOrder(projectId).map((scene) => ({ number: scene.number, ...sceneCosts(project, scene).total }));
      const references = { spent: NOTHING_SPENT, expected: 0, complete: true, gaps: [], finished: true };
      const spent = { ...NOTHING_SPENT, cost: spentOn(project) };
      const expected = each.reduce((total, scene) => total + scene.expected, 0);
      const finished = each.every((scene) => scene.finished);
      return [200, { currency: "USD", total: { spent, expected, complete: true, gaps: [], finished }, scenes: each,
                     references, other: NOTHING_SPENT }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/costs(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => {
      const project = projectOf(projectId);
      const scene = sceneOf(projectId, Number(number));
      const at = slotTarget(projectId, number, step, query);
      const status = sceneStatus(project, scene).find((each) => each.step === step && slotKey(step, each.target) === slotKey(step, at));
      if (!status) throw new HttpError(400, `Scene ${number} has no ${step} for that`);
      return [200, { currency: "USD", ...outputCost(project, scene, status) }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/costs(?:\?image=([\w-]+))?$/,
    async (_request, [projectId, kind, id]) => {
      entryOf(projectOf(projectId), kind, id);
      // The fake's reference images count as uploaded, so they cost nothing.
      const output = { step: "reference_image", target: target({ asset_kind: kind, asset_id: id }), spent: NOTHING_SPENT,
                       per_take: TAKE_COSTS.reference_image, model: modelOf(projectOf(projectId), "reference_image"), takes_per_output: 1, expected: 0, needs_work: false, gap: null, take_gap: null };
      return [200, { currency: "USD", output, takes: [], changes: [1, 2, 3].map((take) => changeCost(output.step, output.model, take)) }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/change-references(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => [
      200,
      changeReferencesOf(projectOf(projectId), sceneOf(projectId, Number(number)), step, slotTarget(projectId, number, step, query)),
    ],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/change-references(?:\?image=([\w-]+))?$/,
    async (_request, [projectId, kind, id, image]) => {
      const project = projectOf(projectId);
      entryOf(project, kind, id);
      return [200, changeReferencesOf(project, null, "reference_image", target({ asset_kind: kind, asset_id: id, image: image ?? null }))];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/keyframe\/crop(?:\?(.*))?$/,
    async (_request, [projectId, number, query]) => [200, foundCropOf(sceneOf(projectId, Number(number)), slotTarget(projectId, number, "keyframe", query))],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/lipsync\/speaker(?:\?(.*))?$/,
    async (_request, [projectId, number, query]) => [
      200,
      foundSpeakerOf(projectOf(projectId), sceneOf(projectId, Number(number)), slotTarget(projectId, number, "lipsync", query)),
    ],
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/dependents(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => [
      200,
      dependentsOf(sceneOf(projectId, Number(number)), step, slotTarget(projectId, number, step, query)),
    ],
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/changes(?:\?image=([\w-]+))?$/,
    async (request, [projectId, kind, id, image]) => {
      entryOf(projectOf(projectId), kind, id);
      type Body = { take: number; change?: string; references?: FakeJob["references"] };
      const { take, change: words = "", references = [] } = (await readJson(request)) as Body;
      if (!words.trim()) throw new HttpError(422, "change: String should have at least 1 character");
      const fieldsGiven = { kind: "change_take", step: "reference_image", asset_kind: kind, asset_id: id, asset_image: image ?? null };
      return [202, enqueue(projectId, { ...fieldsGiven, take, change: words.trim(), references })];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/dependents(?:\?image=([\w-]+))?$/,
    async (_request, [projectId, kind, id, image]) => {
      entryOf(projectOf(projectId), kind, id);
      const at = target({ asset_kind: kind, asset_id: id, image: image ?? null });
      return [200, scenesInOrder(projectId).flatMap((scene) => dependentsOf(scene, "reference_image", at))];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => {
      const slot = slotOf(sceneOf(projectId, Number(number)), slotKey(step, slotTarget(projectId, number, step, query)));
      const { takes, selected, error, seed, settings } = slot;
      return [200, { takes, selected, error, seed, settings, skipped_hash: null }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/file(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => {
      const params = new URLSearchParams(query ?? "");
      const slot = sceneOf(projectId, Number(number)).slots[slotKey(step, slotTarget(projectId, number, step, query))];
      const take = Number(params.get("take")) || slot?.selected;
      if (!take || !slot?.takes[take - 1]) throw new HttpError(404, `No take ${take ?? ""}`.trim());
      const media = stepOf(step)!.media;
      const srt = params.get("format") === "srt";
      if (srt && media !== "captions") throw new HttpError(400, `Only captions can be converted to srt`);
      // As the API converts them: the fake captions' one cue, numbered and with a comma before the milliseconds.
      const file = srt ? Buffer.from("1\n00:00:00,000 --> 00:00:02,500\nNobody had lit the lamp in years.\n") : MEDIA_FILES[media].data;
      const type = srt ? "application/x-subrip" : MEDIA_FILES[media].type;
      // Named as the API names the scene's video and captions; the fake has no other downloads.
      const extensions: Record<string, string> = { video: "mp4", captions: "vtt", audio: "mp3", image: "png" };
      const extension = srt ? "srt" : extensions[media];
      const disposition = params.get("download") === "true" ? `attachment; filename="${projectId}-scene-${number}.${extension}"` : undefined;
      return [200, { file, type, disposition }];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/selected(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId, isOutput(step, editedTarget(projectId, number, step, query)));
      const slot = slotOf(scene, slotKey(step, editedTarget(projectId, number, step, query)));
      const { take } = (await readJson(request)) as { take: number };
      if (!slot.takes[take - 1]) throw new HttpError(404, `No take ${take}`);
      Object.assign(slot, { selected: take, error: null });
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/accept(?:\?(.*))?$/,
    async (_request, [projectId, number, step, query]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId, isOutput(step, editedTarget(projectId, number, step, query)));
      const at = editedTarget(projectId, number, step, query);
      const place = step === "keyframe" && scriptOf(scene)?.shots.find(({ id }) => id === at.shot)?.location;
      const staged = !!place && stagedPlaces(projectOf(projectId), scene).includes(place);
      // What it counts as made from then is what it would be made from now.
      if (staged && !scene.slots[slotKey("plate", at)]?.selected) {
        throw new HttpError(409, `Can't accept keyframe for ${nameOf(projectOf(projectId), at)}: No plate selected for it`);
      }
      Object.assign(slotOf(scene, slotKey(step, at)), { stale: false, error: null });
      countsAsNow(projectOf(projectId), scene, step, at);
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/seed(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId, isOutput(step, editedTarget(projectId, number, step, query)));
      const { seed } = (await readJson(request)) as { seed: number | null };
      const slot = slotOf(scene, slotKey(step, editedTarget(projectId, number, step, query)));
      slot.seed = seed;
      if (slot.selected) slot.stale = true;
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/settings(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      const scene = sceneOf(projectId, Number(number));
      // A place the scene isn't staged at is where it's turned on, if it's one of the scene's.
      const at = slotTarget(projectId, number, step, query);
      ensureEditable(projectId, isOutput(step, at));
      if (!stepOf(step)?.settings.length) throw new HttpError(400, `${step} takes no settings`);
      if (step === "staging" && !placesOf(projectOf(projectId), scriptOf(scene)).includes(at.asset_id!)) {
        ensureStagedAt(projectOf(projectId), scene, at.asset_id!);
      }
      const settings = (await readJson(request)) as FakeSlot["settings"];
      const unknown = Object.keys(settings).filter((name) => !(stepOf(step)!.settings as string[]).includes(name));
      if (unknown.length) throw new HttpError(400, `Unknown settings: ${unknown.join(", ")}`);
      const shot = scriptOf(scene)?.shots.find((each) => each.id === at.shot);
      if (step === "lipsync" && (shot?.line_kind !== "dialogue" || !shot.line)) {
        throw new HttpError(400, `lipsync for scene ${number} ${at.shot} isn't needed: Only dialogue shots need lip sync`);
      }
      const mark = settings.speaker;
      const slot = slotOf(scene, slotKey(step, at));
      if (mark && JSON.stringify(mark) !== JSON.stringify(slot.settings.speaker)) {
        if (![mark.x, mark.y].every((value) => value >= 0 && value <= 1)) throw new HttpError(400, "x and y are from 0 to 1");
        const keyframe = scene.slots[slotKey("keyframe", at)]?.selected;
        if (!keyframe) throw new HttpError(409, `scene ${number} ${at.shot} has no keyframe to mark the speaker on yet`);
        if (keyframe !== mark.keyframe) throw new HttpError(400, `Keyframe take ${keyframe} is in use; mark the speaker on that one`);
      }
      if (settings.crop) {
        if (!croppedShot(scene, at)) throw new HttpError(400, `scene ${number}, ${at.shot} isn't cropped out of another shot's keyframe`);
        const { x, y, width } = settings.crop;
        if (width < PROJECT_RULES.min_crop_width || x < 0 || y < 0 || x + width > 1) throw new HttpError(400, "The crop doesn't fit the keyframe");
      }
      const speakerMoved =
        JSON.stringify(slot.settings.speaker ?? null) !== JSON.stringify(settings.speaker ?? null) ||
        JSON.stringify(slot.settings.crop ?? null) !== JSON.stringify(settings.crop ?? null);
      const wasOff = slot.settings.needed === false;
      slot.settings = settings;
      // Turned off, it's not needed at once, keeping its takes; on again, its last take is back in use, as the
      // pipeline does when it still fits. A staging's that was in use is, whether it does or not.
      if (step === "staging") {
        if (!settings.needed) Object.assign(slot, { beforeOff: slot.selected ?? slot.beforeOff, selected: null });
        else slot.selected ??= slot.beforeOff ?? (slot.takes.length || null);
      } else if (settings.needed === false) Object.assign(slot, { selected: null, stale: false });
      else if (wasOff && slot.takes.length && !speakerMoved) slot.selected = slot.takes.length;
      else if (speakerMoved && slot.selected) slot.stale = true;
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/takes(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      // The file isn't read, only noted: a test that sets a scene up may send none.
      const file = await sentFile(request);
      if (file) uploads.push({ output: slotKey(step, editedTarget(projectId, number, step, query)), name: file.name, bytes: file.size });
      const scene = sceneOf(projectId, Number(number));
      ensureEditable(projectId, isOutput(step, editedTarget(projectId, number, step, query)));
      if (step === "script") throw new HttpError(400, "Use edit_script for scripts");
      const slot = slotOf(scene, slotKey(step, editedTarget(projectId, number, step, query)));
      addTake(slot, "uploaded");
      countsAsNow(projectOf(projectId), scene, step, editedTarget(projectId, number, step, query));
      const { takes, selected, error, seed } = slot;
      return [201, { takes, selected, error, seed, skipped_hash: null }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/slots\/(\w+)\/crops(?:\?(.*))?$/,
    async (request, [projectId, number, step, query]) => {
      // A take of a shot's keyframe or end frame cut where the crop is drawn, as a new take in use, without a model.
      const scene = sceneOf(projectId, Number(number));
      const at = editedTarget(projectId, number, step, query);
      ensureEditable(projectId, isOutput(step, at));
      if (!stepOf(step)?.croppable) throw new HttpError(400, `A take of ${step} can't be cropped; only a shot's keyframe and end frame can`);
      const { take, crop } = (await readJson(request)) as { take: number; crop: { x: number; y: number; width: number } };
      if (crop.width < PROJECT_RULES.min_crop_width || crop.x < 0 || crop.y < 0 || crop.x + crop.width > 1) {
        throw new HttpError(422, "The crop doesn't fit the picture");
      }
      const slot = slotOf(scene, slotKey(step, at));
      if (!slot.takes[take - 1]) throw new HttpError(404, `${step} has no take ${take}`);
      const madeOf = { inputs: [{ output: slotKey(step, at), take }], left_out: [] };
      addTake(slot, "cropped", null, madeOf);
      countsAsNow(projectOf(projectId), scene, step, at);
      const { takes, selected, error, seed } = slot;
      return [201, { takes, selected, error, seed, skipped_hash: null }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/scenes\/(\d+)\/jobs$/,
    async (request, [projectId, number]) => {
      sceneOf(projectId, Number(number));
      const body = await readJson(request);
      const { action = "run", step = null, shot = null, effect = null, location = null } = body as Record<string, string>;
      if (action !== "run_all" && body.without_picture) {
        throw new HttpError(400, "Only a run of everything (run_all) can leave out the shots' picture");
      }
      if (action !== "run_all" && !stepOf(step ?? "")) throw new HttpError(400, `Unknown step '${step}'`);
      const only = (body.only ?? null) as FakeJob["only"];
      if (stepOf(step ?? "")?.scope !== "place" && (location || only?.outputs.some((each) => each.location))) {
        throw new HttpError(400, `${step} isn't per place`);
      }
      const without = body.without_picture ? PROJECT_RULES.steps.filter((each) => each.from_picture).map((each) => each.name) : [];
      const remake = (body.remake ?? null) as FakeJob["remake"];
      const runs = jobs.some((job) => job.kind === "run_all" && job.project_id === projectId && job.scene === Number(number) &&
        ["queued", "running"].includes(job.status) && !job.cancel_requested);
      if (remake && runs) {
        throw new HttpError(409, "Wait until the run of the scene is done: it would make, and pay for, what the new takes put out of date");
      }
      if (remake && (action !== "redo" || shot)) throw new HttpError(400, "Only a redo can name the outputs it makes again");
      if (only && (action !== "run" || shot || location)) throw new HttpError(400, "Only a run of a step can name the outputs it's for");
      const place = { asset_kind: location && "location", asset_id: location };
      return [202, enqueue(projectId, { scene: Number(number), kind: action, step, shot, effect, ...place, without, remake, only })];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/film$/,
    async (_request, [projectId]) => [200, filmStatus(projectOf(projectId))],
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/film\/jobs$/,
    async (_request, [projectId]) => {
      const rows = filmStatus(projectOf(projectId));
      if (!rows.length) throw new HttpError(400, "This project's workflow doesn't put its scenes together as one");
      const waiting = [...new Set(rows.flatMap((row) => row.waits_for.map((each) => each.target.scene!)))];
      const places = scenesInOrder(projectId).map((scene) => scene.number);
      if (waiting.length) {
        const listed = waiting.map((number) => places.indexOf(number) + 1).sort((a, b) => a - b).join(" and ");
        throw new HttpError(409, `Put scene${waiting.length > 1 ? "s" : ""} ${listed} together first`);
      }
      if (!rows.some((row) => NEEDS_WORK.includes(row.state))) throw new HttpError(400, "The film is up to date");
      return [202, enqueue(projectId, { kind: "make_film" })];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/slots\/(film|film_subtitles)$/,
    async (_request, [projectId, step]) => {
      projectOf(projectId);
      const { takes, selected, error, seed, settings } = filmSlotOf(projectId, step);
      return [200, { takes, selected, error, seed, settings, skipped_hash: null }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/slots\/(film|film_subtitles)\/costs$/,
    async (_request, [projectId, step]) => {
      const status = filmStatus(projectOf(projectId)).find((each) => each.step === step);
      if (!status) throw new HttpError(400, `This project has no ${step}`);
      return [200, { currency: "USD", ...outputCost(projectOf(projectId), null, status) }];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/slots\/(film|film_subtitles)\/file(?:\?(.*))?$/,
    async (_request, [projectId, step, query]) => {
      projectOf(projectId);
      const params = new URLSearchParams(query ?? "");
      const slot = filmSlotOf(projectId, step);
      const take = Number(params.get("take")) || slot.selected;
      if (!take || !slot.takes[take - 1]) throw new HttpError(404, `No take ${take ?? ""}`.trim());
      const srt = params.get("format") === "srt";
      if (srt && step !== "film_subtitles") throw new HttpError(400, "Only captions can be converted to srt");
      const media = MEDIA_FILES[step === "film" ? "video" : "captions"];
      const file = srt ? Buffer.from("1\n00:00:00,000 --> 00:00:02,500\nNobody had lit the lamp in years.\n") : media.data;
      // Named after the project, as the API names the film's video and captions.
      const extension = srt ? "srt" : step === "film" ? "mp4" : "vtt";
      const disposition = params.get("download") === "true" ? `attachment; filename="${projectId}.${extension}"` : undefined;
      return [200, { file, type: srt ? "application/x-subrip" : media.type, disposition }];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/slots\/(film|film_subtitles)\/selected$/,
    async (request, [projectId, step]) => {
      projectOf(projectId);
      ensureEditable(projectId, isOutput(step, target({})));
      const slot = filmSlotOf(projectId, step);
      const { take } = (await readJson(request)) as { take: number };
      if (!slot.takes[take - 1]) throw new HttpError(404, `No take ${take}`);
      Object.assign(slot, { selected: take, error: null });
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/jobs(?:\?image=([\w-]+))?$/,
    async (_request, [projectId, kind, id, image]) => {
      const entry = entryOf(projectOf(projectId), kind, id);
      if (entry.must_match) throw new HttpError(400, `Upload a reference image of ${entry.name}: it must match the real object exactly`);
      const fieldsGiven = { kind: "generate_asset", step: "reference_image", asset_kind: kind, asset_id: id, asset_image: image ?? null };
      return [202, enqueue(projectId, fieldsGiven)];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/([\w-]+)\/(selected|seed)(?:\?image=([\w-]+))?$/,
    async (_request, [projectId, kind, id, , image]) => {
      entryOf(projectOf(projectId), kind, id);
      ensureEditable(projectId, isOutput("reference_image", target({ asset_kind: kind, asset_id: id, image: image ?? null })));
      return [204];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/assets$/,
    async (_request, [projectId]) => {
      const project = projectOf(projectId);
      const rows = (["character", "location", "prop"] as const).flatMap((kind) =>
        entriesOf(project, kind).flatMap((entry) =>
          [null, ...(project.extraImages[`${kind}/${entry.id}`] ?? []).map(({ id }) => id)].map((image) => {
            const made = project.images[[kind, entry.id, image].filter(Boolean).join("/")];
            const at = target({ asset_kind: kind, asset_id: entry.id, image });
            const needs = !made && entry.must_match
              ? `Upload a reference image of ${entry.name}: it must match the real object exactly, so it isn't generated`
              : null;
            return { step: "reference_image", target: at, state: made ? "done" : "pending", ready: !needs,
                     takes: made ? 1 : 0, selected: made ? 1 : null, message: null, needs, refusal: null, settings: {}, waits_for: [], remade_after: [],
                     other_model: null, made_from: [], made_before: [], failed_again: false, run_changes: null, ...seedOf(project, "reference_image", at, null) };
          }),
        ),
      );
      const staged = project.workflowChoices.staging === "three_d";
      return [200, [...rows, ...(staged ? project.locations.map(({ id }) => setRow(project, id)) : [])]];
    },
    "active",
  ],
  [
    "GET",
    /^\/projects\/([\w-]+)\/jobs(?:\?(.*))?$/,
    async (_request, [projectId, query]) => {
      projectOf(projectId);
      const statuses = new URLSearchParams(query ?? "").getAll("status");
      // Those of a scene in the trash went with it.
      const kept = jobs.filter((job) => job.project_id === projectId && !trashOf(projectId).has(job.scene ?? 0));
      return [200, kept.filter((job) => !statuses.length || statuses.includes(job.status))];
    },
    "active",
  ],
  [
    "GET",
    /^\/jobs\/(\d+)$/,
    async (_request, [id]) => {
      const job = jobs.find((each) => each.id === Number(id) && projects.has(each.project_id));
      if (!job) throw new HttpError(404, `No job ${id}`);
      return [200, job];
    },
    "active",
  ],
  [
    "POST",
    /^\/jobs\/(\d+)\/cancel$/,
    async (_request, [id]) => {
      // The API itself fails: the job is left as it was, and what the answer says isn't for the person.
      if (failCancels.delete(Number(id))) throw new HttpError(500, "Internal Server Error");
      const job = jobs.find((each) => each.id === Number(id) && projects.has(each.project_id));
      if (!job) throw new HttpError(404, `No job ${id}`);
      if (!["queued", "running"].includes(job.status)) throw new HttpError(409, `Job ${id} already finished (${job.status})`);
      if (job.status === "queued") job.status = "cancelled";
      else job.cancel_requested = true;
      return [200, job];
    },
    "active",
  ],
  [
    "POST",
    /^\/suggestions$/,
    async (request) => {
      const suggestion = (await readJson(request)) as Suggestion;
      suggestions.push(suggestion);
      const { field, draft, entry } = suggestion;
      if (field === "image") {
        const target = { character: draft.characters, location: draft.locations, prop: draft.props }[entry!.kind][
          entry!.index
        ];
        if (target.must_match) {
          throw new HttpError(400, `Upload a reference image of ${target.name}: it must match the real object exactly`);
        }
        if (!target.name.trim() && !target.description.trim()) {
          throw new HttpError(400, `Give the ${entry!.kind} a name or description before suggesting an image`);
        }
        // fake-image takes a seed: the one asked for, or a new one.
        const seed = suggestion.models?.image?.model_id === "fake-image" ? (suggestion.seed ?? 4242) : null;
        return [200, { field, text: null, image_base64: SUGGESTED_IMAGE, seed }];
      }
      if (field === "voice") {
        // A voice of the draft's speech model: on fake-speech, the narrator gets the storyteller.
        const speech = suggestion.models?.speech;
        const voices = VOICES_BY_MODEL[speech ? `${speech.platform}/${speech.model_id}` : "fake/fake-speech"];
        const { id, name, description, sample_url } =
          voices.find((voice) => voice.id === (entry ? "gravel" : "warm")) ?? voices[0];
        return [200, { field, text: id, image_base64: null, voice: { id, name, description, sample_url } }];
      }
      const { track } = suggestion;
      if (field === "audio") {
        const { name, description, seconds } = draft.tracks[track!];
        if (!name.trim() && !description.trim()) {
          throw new HttpError(400, "Give the track a name or description before generating its audio");
        }
        return [200, { field, text: null, image_base64: null, audio_base64: SILENT_MP3, audio_extension: ".mp3",
                       duration_seconds: seconds }];
      }
      if (track !== undefined) {
        return [200, { field, text: `Suggested ${field} of track ${track + 1}`, image_base64: null }];
      }
      const text = entry ? `Suggested ${field} of ${entry.kind} ${entry.index + 1}` : `Suggested ${field}`;
      return [200, { field, text, image_base64: null }];
    },
    "active",
  ],
];

// A scene's number in a route's path, as the real API reads it (SceneNumber in server/api/deps.py): a whole number from
// 1 to the largest its database can give a scene, and a 422 for 0 or one past that, in a project that's there, before
// the route looks for the scene. (The real API answers 422 for what isn't a whole number too; here only digits are read
// as a scene's number, and anything else finds no route.) The limit is written out here because the fake stands in for
// the server, which has it; the client has no copy of it, and goes by the 422.
const LARGEST_SCENE_NUMBER = 2 ** 31 - 1;
const SCENE_IN_PATH = /^\/projects\/[\w-]+(?:\/trash)?\/scenes\/(\d+)(?=[/?]|$)/;

/** What the real API says of a scene's number it refuses; null for one a scene can have. */
function sceneProblem(number: number): string | null {
  if (number < 1) return "Input should be greater than or equal to 1";
  if (number > LARGEST_SCENE_NUMBER) return `Input should be less than or equal to ${LARGEST_SCENE_NUMBER}`;
  return null;
}

async function handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
  for (const [method, pattern, handler, access] of ROUTES) {
    const match = request.url!.match(pattern);
    if (request.method !== method || !match) continue;
    if (access === "active" && userFor(request).must_change_password) {
      throw new HttpError(403, `${userFor(request).username} has to change their password first`);
    }
    if (access === "user") userFor(request);
    // Once the user is known, as the real API checks the session before it reads the path; and then the project, which
    // is a 404 whatever else is wrong with the request, one in the trash too.
    const named = access === "active" && request.url!.match(/^\/projects\/([\w-]+)(?=[/?]|$)/)?.[1];
    if (named) projectOf(named);
    const scene = request.url!.match(SCENE_IN_PATH)?.[1];
    const problem = scene === undefined ? null : sceneProblem(Number(scene));
    if (problem) return send(response, 422, { detail: [{ loc: ["path", "scene"], msg: problem }] });
    const [status, body] = await handler(request, match.slice(1));
    // Every change to a project saves it, which counts its versions, as the real API does; asking which reference
    // images shots send, or what saving a staging or a set would do, changes nothing.
    const changed = request.url!.match(/^\/projects\/([\w-]+)(?:\/(?!shot-references$|scenes\/\d+\/staging\/check$|locations\/[\w-]+\/set\/check$)|$)/)?.[1];
    if (method !== "GET" && changed && kept.has(changed)) kept.get(changed)!.version += 1;
    if (body && typeof body === "object" && "file" in body && Buffer.isBuffer(body.file)) {
      const { file, type, disposition } = body as { file: Buffer; type: string; disposition?: string };
      response.writeHead(status, {
        "Content-Type": type,
        "Content-Length": file.length,
        ...(disposition && { "Content-Disposition": disposition }),
      });
      return void response.end(file);
    }
    return send(response, status, body);
  }
  send(response, 404, { detail: `No route ${request.method} ${request.url}` });
}

createServer((request, response) => {
  handle(request, response).catch((error) => {
    if (error instanceof HttpError) send(response, error.status, { detail: error.message });
    else send(response, 500, { detail: String(error) });
  });
}).listen(Number(process.env.PORT), "127.0.0.1");
