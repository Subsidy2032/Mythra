import type {
  Dependent,
  Job,
  JobFailure,
  JobTarget,
  Numbering,
  Only,
  Output,
  Project,
  Remake,
  SceneSummary,
  Script,
  Shot,
  SlotRef,
  SlotState,
  SlotStatus,
  StateInfo,
  StepInfo,
  Target,
} from "@/lib/api";
import { outputPlace, sceneLabels, scenePlace, type SceneLabels } from "@/lib/numbering";
import { andList, type EntryKind } from "@/lib/project-form";
import { sameValue } from "@/lib/same-value";
import { plateStep, setStep } from "@/lib/workflow";

// A scene's outputs laid out as a storyboard: the script, the reference images it uses, a row of cells per shot (one
// per step, or one per sound effect), and the scene's own sound. What the steps are and how their outputs look comes
// from the API's rules (StepInfo), so a new step needs no change here.

/**
 * Where a cell stands: the API's state, or one the board works out itself: waiting, when it needs work but what it's
 * made from isn't done yet (the status's ready), and, while a job covers it and doesn't leave it out (leavesOut),
 * queued or making.
 */
export type CellState = SlotState | "waiting" | "queued" | "making";

// What a badge calls the states the board works out itself. They say what the page is following (whether what an
// output is made from is done, and what the jobs that haven't finished are doing with it), not a state an output is
// in, so the API has none of them and their words are the client's. What its own states are called comes with its
// rules (stateLabel).
const BOARD_STATE_LABELS: Record<Exclude<CellState, SlotState>, string> = {
  waiting: "Waiting",
  queued: "Queued",
  making: "Making…",
};

/**
 * What a badge calls a state: the board's own word for one it works out itself, and for the API's states the label
 * the API gives each (states: ProjectRules.states, such as "Not made yet"). The words are the API's, which its
 * messages say too, so none are kept here: a state the rules don't name is said by its name ("stale"). With an API
 * older than the client, which gives no states, that's every one of them.
 */
export function stateLabel(states: StateInfo[] | undefined, state: CellState): string {
  // Its own states only: a state the API names like something every object has ("constructor") isn't one of them.
  const labels: Partial<Record<CellState, string>> = BOARD_STATE_LABELS;
  const own = Object.hasOwn(labels, state) ? labels[state] : undefined;
  return own ?? states?.find((each) => each.name === state)?.label ?? state;
}

const NEEDS_WORK: SlotState[] = ["pending", "failed", "stale"];

/** Whether the API's state needs a run: not made yet, failed, or out of date. */
export const needsWork = (state: SlotState) => NEEDS_WORK.includes(state);

/**
 * What's wrong with an output that needs work, for a player to say under its video: why its last run failed, or what
 * keeps it from being made, such as a transition that doesn't fit. Null for nothing, and for one that only waits for
 * what it's made from, whose message is about that.
 */
export const problemOf = (status: SlotStatus) =>
  needsWork(status.state) && (status.ready || status.state === "failed") ? status.message : null;

/**
 * What's wrong with the scene's video, or with its captions: they're made before it and time the scene as it does, so
 * they're the first to be refused for a transition that doesn't fit, while the video only waits for them. Null while
 * it's being made again.
 */
export function sceneProblem({ sceneVideo, captions }: Board): string | null {
  for (const cell of [sceneVideo, captions]) {
    if (!cell || cell.state === "queued" || cell.state === "making" || cell.state === "waiting") continue;
    const problem = problemOf(cell.status);
    if (problem) return problem;
  }
  return null;
}

/**
 * Whether a scene run stops before the output: it waits, directly or through what it's made from, for reference
 * images (which a run doesn't make), for something the user has to do or for what a step refuses to make
 * (SlotStatus.waits_for), or needs the user or is refused itself. coming: whether a reference image (or set) is queued
 * or being made, which a run waits for, so what waits only for those isn't held. Don't pass held itself to filter or
 * some: the index would become coming.
 */
export const held = (status: SlotStatus, coming: (image: Output) => boolean = () => false) =>
  status.needs !== null || status.refusal !== null ||
  !status.waits_for.every((each) => ofBible(each.target) && coming(each));

/**
 * Whether the user turned the output off (its needed setting), so it isn't needed: unlike one the script makes
 * unnecessary, it opens its takes, to turn it back on.
 */
export const turnedOff = (status: SlotStatus) => status.state === "skipped" && status.settings.needed === false;

/**
 * Whether the scene is staged at a staging's place, as the API says (its needed setting), whoever decided it. The shots at
 * a place it isn't staged at are drawn from the script.
 */
export const stagedThere = (status: SlotStatus) => status.settings.needed !== false;

/** One output: its status, what the board shows, and its key (see outputKey). */
export type Cell = { status: SlotStatus; state: CellState; key: string };

/** A shot's row: the shot from the script (null if the script doesn't have it any more), and its cells by step. */
export type ShotRow = { id: string; shot: Shot | null; cells: Record<string, Cell[]> };

/**
 * How far a step is: its outputs (cells), how many are done (or not needed) out of all, the state that matters most,
 * the outputs its button makes now (they need work, what they're made from is done, and no job has them), and those the
 * step refuses to make as things are (SlotStatus.refusal), which it leaves out.
 */
export type StepProgress = {
  step: StepInfo;
  cells: Cell[];
  done: number;
  total: number;
  state: CellState | null;
  runnable: Cell[];
  refused: Cell[];
};

export type Board = {
  // The steps the project's workflow runs, in order.
  steps: StepInfo[];
  script: Cell | null;
  // The scene's stagings, each at a place of the scene, in the place's set, for a project staged in 3D: also those of the
  // places it isn't staged at (stagedThere), which are skipped and say why.
  stagings: Cell[];
  // The bible's outputs the scene uses: reference images, and for a project staged in 3D, the sets of the places it's staged at.
  references: Cell[];
  // The sets being made, or queued, of the places the scene isn't staged at for want of one, by key: it's staged there
  // once they're made.
  setsComing: string[];
  // The steps with a cell per shot (or per sound effect in it), in order: the storyboard's columns.
  shotSteps: StepInfo[];
  shots: ShotRow[];
  // The scene's own outputs after the script, such as its ambience, music and subtitles, but not its video.
  sceneCells: Cell[];
  // The scene put together as one video, which the page plays, and the captions it plays with.
  sceneVideo: Cell | null;
  captions: Cell | null;
  progress: StepProgress[];
};

// Which state a step shows when its outputs differ: the first of these that one is in, so what can be done comes
// before what waits.
const PRIORITY: CellState[] = ["making", "failed", "queued", "stale", "pending", "waiting", "done", "skipped"];

/**
 * Whether an output is the bible's, which every scene uses: a reference image, or a location's set. A scene's staging
 * names a location too (locationOf), but it's the scene's.
 */
export const ofBible = <T extends Partial<Target>>(target: T): target is T & { asset_kind: EntryKind; asset_id: string } =>
  target.asset_kind != null && target.scene == null;

/** The place of its scene that an output is of, as its staging there is, by its location's ID; null for any other output. */
export const locationOf = (target: Partial<Target>): string | null =>
  target.scene == null ? null : (target.asset_id ?? null);

const TARGET_FIELDS = ["scene", "shot", "effect", "asset_kind", "asset_id", "image"] as const;

/** Whether a job's target (one of its current or its progress) is the output, such as a status's. */
function isTarget(jobTarget: JobTarget, output: Output): boolean {
  return (
    jobTarget.step === output.step &&
    TARGET_FIELDS.every((field) => (jobTarget[field] ?? null) === (output.target[field] ?? null))
  );
}

/**
 * The one output of a job that makes a reference image's new take or changes a take, which it works on whatever state
 * that's in; null for a job that looks for what to make.
 */
function ownOutput(job: Job): JobTarget | null {
  if (job.kind !== "generate_asset" && job.kind !== "change_take") return null;
  const { scene, shot, effect, asset_kind, asset_id, asset_image: image } = job;
  return { step: job.step ?? "", scene, shot, effect, asset_kind, asset_id, image };
}

/**
 * Whether a job will work on the output, if it hasn't yet: what it runs, as far as the output needs it. One asked to
 * stop will work on nothing more: once the API has answered that request, the queue starts no target of the job,
 * whatever its worker was about to do (JobQueue.start_generation in server/production/jobs.py), so a job read with
 * cancel_requested is making all it ever will, which shows from its current (cellState). The server decides what waits
 * for earlier jobs the same way (Job.covers there), but still counts a job asked to stop until it ends.
 */
function covers(job: Job, status: SlotStatus): boolean {
  if (job.cancel_requested) return false;
  if (job.progress.some((done) => isTarget(done, status))) return false;
  const { target } = status;
  const own = ownOutput(job);
  if (own) return isTarget(own, status);
  // The whole film's: its outputs, as far as they need work, never a scene's.
  if (job.kind === "make_film") return isProject(target) && needsWork(status.state);
  if (job.scene !== target.scene) return false;
  // A scene run makes everything that needs work, but for the steps it was asked to leave out; a redo makes new takes
  // even of what's done. One of a step makes only the outputs it names, when it names some.
  if (job.kind === "run_all") return needsWork(status.state) && !job.without?.includes(status.step);
  return (
    job.step === status.step &&
    (job.shot === null || job.shot === target.shot) &&
    (job.effect === null || job.effect === target.effect) &&
    (job.asset_id === null || job.asset_id === locationOf(target)) &&
    (!job.remake || remakes(job.remake, status)) &&
    (!job.only || names(job.only, target)) &&
    (job.kind === "redo" || needsWork(status.state))
  );
}

/** Whether a run that names the outputs it's for names this one. One named without its place is every place's. */
const names = ({ outputs }: Only, target: Target) =>
  outputs.some(
    ({ shot, effect, location = null }) =>
      shot === target.shot && effect === target.effect && (location === null || location === locationOf(target)),
  );

/** Whether a redo that names its outputs makes this one: it's named, and the take it's to replace is still in use. */
const remakes = ({ outputs }: Remake, { target, selected }: SlotStatus) =>
  outputs.some((each) => each.shot === target.shot && (each.effect ?? null) === target.effect && each.take === selected);

/**
 * Whether a run of several outputs leaves out one it covers, as things are (held): it then shows as it stands, and its
 * takes say why. What waits for something the run makes first isn't held, so it's queued. If that changes while the run
 * goes on, its status says so by then. A job of that one output is still its own, though it may fail at once, so it
 * isn't queued twice. jobs: the project's that haven't finished: the run waits for a reference image that one of them
 * is making now, or that one queued before the run is to make, as the worker does (_candidates and _claim in
 * server/production/worker.py), but not for one queued after it. Nor for one whose job was asked to stop, unless that
 * job is making it: it starts nothing more (covers), so nobody is to make the image. The board is ahead of the worker
 * there: the worker goes on counting such a job until it ends (Job.covers in server/production/jobs.py), and only then
 * leaves the output out. The output isn't made meanwhile either way, so saying it sooner costs nothing.
 */
function leavesOut(job: Job, status: SlotStatus, jobs: Job[]): boolean {
  if (job.kind !== "run_all" && job.kind !== "run" && job.kind !== "redo") return false;
  const { shot, effect } = status.target;
  const own = job.shot === shot && job.effect === effect && job.asset_id === locationOf(status.target);
  if (job.kind !== "run_all" && own) return false;
  return held(status, (image) =>
    jobs.some((each) => {
      const own = ownOutput(each);
      if (own === null || !isTarget(own, image)) return false;
      const making = each.current.some((target) => isTarget(target, image));
      return making || (each.id < job.id && !each.cancel_requested);
    }),
  );
}

/**
 * Whether a run going on leaves the output out for now. It would still go on from it once it's done, so a take changed
 * or cropped meanwhile could have the run make, and pay for, what "Run scene" said it leaves out, and then make the
 * output itself again. Making it is another matter: it's what the run would do, and only one of the two does. A scene
 * run makes again what it made already, once an edit puts that out of date, so what it has done doesn't count here. One
 * asked to stop goes on from nothing: once that's answered it starts no more (covers), so a take changed since can't
 * set it off.
 */
export function leftOutOfRun(status: SlotStatus, jobs: Job[]): boolean {
  return jobs.some((job) => {
    const ahead = job.kind === "run_all" ? { ...job, progress: [] } : job;
    return covers(ahead, status) && leavesOut(job, status, jobs);
  });
}

/** Why a take can't be changed or cropped while leftOutOfRun. */
export const LEFT_OUT_WAITS = "Wait until the run that leaves it out is done, since it would go on from the new take";

/**
 * Whether a job is making an exclusive step's output (the script), which the API saves no edit of the project beside.
 * Otherwise edits wait only for an output being made (cellState "making"), and deleting a scene for any of its outputs
 * (makingInScene): the run would undo the edit, as JobQueue.ensure_editable in server/production/jobs.py says.
 */
export function editsWait(jobs: Job[]): boolean {
  return jobs.some((job) => job.status === "running" && job.exclusive);
}

/** Why a control is disabled while editsWait. */
export const EDITS_WAIT = "Wait until the script being written is done";

/**
 * Whether saving a location's set waits: while a job makes it, or one of the location's reference images, or a script
 * (see editsWait).
 */
export function setWaits(jobs: Job[], location: string): boolean {
  const isLocations = ({ asset_kind, asset_id }: JobTarget) => asset_kind === "location" && asset_id === location;
  return editsWait(jobs) || jobs.some((job) => job.status === "running" && job.current.some(isLocations));
}

/** Why deleting a scene or the project waits, while something in it is being made (makingInScene, makingAny). */
export const MAKING = "Wait until what's being made in it is done";

/**
 * The job that is writing the scene's script now, or null: one of the scene's that is making an exclusive step's output
 * (see editsWait), whether it writes the script again or changes a take of it.
 */
export function writingScript(jobs: Job[], scene: number): Job | null {
  return jobs.find((job) => job.status === "running" && job.exclusive && job.scene === scene) ?? null;
}

/**
 * Why turning on or off where the scene is staged waits, or null when it doesn't: while a job makes the scene's outputs,
 * which would go on to what that puts out of date, or to the staging itself, without having said so. A change of a take
 * makes that take alone. sceneName: what the project's workflow calls a scene.
 */
export function placesWait(jobs: Job[], scene: number | null, sceneName: string): string | null {
  const goesOn = jobs.some((job) => scene !== null && job.scene === scene && job.kind !== "change_take" && !job.cancel_requested);
  return goesOn
    ? `Wait until what's being made in the ${sceneName} is done, since it would go on from this, and pay for it, without ` +
        "having said so"
    : null;
}

/** Whether saving the scene's staging at a location waits: while a job makes it, or a script (see editsWait). */
export function stagingWaits(jobs: Job[], scene: number, location: string): boolean {
  const making = (each: JobTarget) => each.step === "staging" && each.scene === scene && locationOf(each) === location;
  return editsWait(jobs) || jobs.some((job) => job.status === "running" && job.current.some(making));
}

/** What the script editor knows of why writing the scene's script failed, from one look at the page to the next. */
export type ScriptFailure = {
  // The reason it shows now, or null when it shows none.
  shown: string | null;
  // Whether that's news, to be announced: it came, or came again, while the editor was open.
  news: boolean;
  // The reason the script's output had when the editor last looked with nothing hiding it, or when it opened: what the
  // one that shows next is told from.
  last: string | null;
  // The jobs that have hidden it since, by ID and kind: each one seen writing the script, until all of them have ended.
  hiddenBy: { id: number; kind: Job["kind"] }[];
};

/**
 * What the script editor says of why writing the scene's script last failed, as the page is now. before: what it knew
 * at its last look, null at its first, when nothing is news: a reason the editor opened with is part of the page.
 * failure: the reason the script's output keeps (its slot's error), null for none. jobs: the project's unfinished ones.
 *
 * The reason is hidden from when a job is seen writing the script (writingScript) until that job has ended, so is no
 * longer among jobs: how it ends is what there'll be to say. That's between its tries too: a run put off for its
 * model's limit stays running with nothing current, and the output still has the reason of the failure before.
 *
 * Showing again, a reason in other words is news. In the same words it's news only if one of the jobs that hid it keeps
 * its failure on the script's output, as a run of the scene or of the script does: failing the same way is a second
 * failure. A change of a take (change_take) leaves the output's reason as it was, and its own failure is the job's, so
 * after one the old reason is back as part of the page.
 */
export function scriptFailure(
  before: ScriptFailure | null,
  failure: string | null,
  jobs: Job[],
  scene: number,
): ScriptFailure {
  const hiddenBy = [...(before?.hiddenBy ?? [])];
  const writing = writingScript(jobs, scene);
  if (writing && !hiddenBy.some(({ id }) => id === writing.id)) hiddenBy.push({ id: writing.id, kind: writing.kind });
  const last = before ? before.last : failure;
  if (hiddenBy.some(({ id }) => jobs.some((job) => job.id === id))) return { shown: null, news: false, last, hiddenBy };
  const failedAgain = hiddenBy.some(({ kind }) => kind !== "change_take");
  // With nothing hidden and nothing new, it's as it was: what was announced isn't taken back.
  const told = before !== null && !hiddenBy.length && before.news;
  const news = before !== null && failure !== null && (failure !== last || failedAgain || told);
  return { shown: failure, news, last: failure, hiddenBy: [] };
}

/**
 * Whether a job is making one of the scene's outputs now, or the whole film (made from every scene's video), so
 * deleting the scene waits.
 */
export function makingInScene(jobs: Job[], scene: number): boolean {
  return jobs.some(
    (job) => job.status === "running" && job.current.some((each) => each.scene === scene || isProject(each)),
  );
}

/** Whether a job is making any of the project's outputs now, so deleting the project waits. */
export function makingAny(jobs: Job[]): boolean {
  return jobs.some((job) => job.status === "running" && job.current.length > 0);
}

/** Whether a target is the project itself (the whole film's outputs): in no scene, and no asset. */
export function isProject(target: Partial<Target>): boolean {
  return TARGET_FIELDS.every((field) => (target[field] ?? null) === null);
}

/** What the board shows for an output, given the project's jobs that haven't finished. */
export function cellState(status: SlotStatus, jobs: Job[]): CellState {
  // Not needed whatever a job does: a run of it only says so again.
  if (status.state === "skipped") return "skipped";
  const making = jobs.some((job) => job.status === "running" && job.current.some((each) => isTarget(each, status)));
  if (making) return "making";
  if (jobs.some((job) => covers(job, status) && !leavesOut(job, status, jobs))) return "queued";
  if (needsWork(status.state) && !status.ready) return "waiting";
  return status.state;
}

/**
 * An output's key, as the page's URL names the one whose takes are open: the step, then the shot and sound effect
 * ("video/shot_02", "sound_effect/shot_02/sfx_01", "music"), the place of a scene's staging ("staging/location/bar"),
 * the entry and image of a reference image ("reference_image/character/mara",
 * "reference_image/character/mara/side_view"), or the step alone for the whole film's ("film").
 */
export function outputKey({ step, target }: { step: string; target: Target }): string {
  const parts = target.asset_kind
    ? [target.asset_kind, target.asset_id, target.image]
    : [target.shot, target.effect];
  return [step, ...parts.filter((part) => part != null)].join("/");
}

/**
 * The step and target an output key names, read in a scene (null for a reference image's), or null if it doesn't name
 * one of the steps' outputs in the shape their scope has. A take names an output of another scene with its scene first
 * ("scenes/2/keyframe/shot_01"), as server/production/outputs.py says.
 */
export function parseOutputKey(
  key: string,
  steps: StepInfo[],
  scene: number | null,
): { step: StepInfo; target: Target } | null {
  const inScene = /^scenes\/(\d+)\/(.+)$/.exec(key);
  if (inScene) {
    const parsed = parseOutputKey(inScene[2], steps, Number(inScene[1]));
    // The whole film's is in no scene, so no key names one before it.
    return parsed?.step.scope === "project" ? null : parsed;
  }
  const [name, ...parts] = key.split("/");
  const step = steps.find((each) => each.name === name);
  const empty: Target = { scene, shot: null, effect: null, asset_kind: null, asset_id: null, image: null };
  if (!step || parts.some((part) => !part)) return null;
  if (step.scope === "asset") {
    const [kind, id, image = null, ...rest] = parts;
    if (!["character", "location", "prop"].includes(kind) || !id || rest.length) return null;
    return { step, target: { ...empty, scene: null, asset_kind: kind as EntryKind, asset_id: id, image } };
  }
  // The whole film's is in no scene, wherever it's named from.
  if (step.scope === "project") return parts.length ? null : { step, target: { ...empty, scene: null } };
  const length = { scene: 0, place: 2, shot: 1, effect: 2 }[step.scope];
  // A place's key and an effect's have as many parts; "location" is no shot's ID.
  if (scene === null || parts.length !== length || (step.scope === "place") !== (parts[0] === "location")) return null;
  if (step.scope === "place") return { step, target: { ...empty, asset_kind: "location", asset_id: parts[1] } };
  return { step, target: { ...empty, shot: parts[0] ?? null, effect: parts[1] ?? null } };
}

/** The slot of a scene's output, or of the project's own (the whole film's). */
export function slotOf(step: string, target: Target): SlotRef {
  const location = locationOf(target);
  return { scene: target.scene, step, shot: target.shot, effect: target.effect, ...(location !== null && { location }) };
}

/** What the project calls a place of a scene (locationOf), or its ID once it's deleted; null for none. */
export const placeName = (project: Project, location: string | null): string | null =>
  location === null ? null : (project.locations.find(({ id }) => id === location)?.name ?? location);

/** The state that matters most of several, or null for none. */
export function mostPressing(states: CellState[]): CellState | null {
  return PRIORITY.find((state) => states.includes(state)) ?? null;
}

/** A scene's outputs, given its status (in step order), the steps, its script (null without one) and active jobs. */
export function buildBoard(steps: StepInfo[], statuses: SlotStatus[], script: Script | null, jobs: Job[]): Board {
  const byName = new Map(steps.map((step) => [step.name, step]));
  const cell = (status: SlotStatus): Cell => ({ status, state: cellState(status, jobs), key: outputKey(status) });
  const board: Board = {
    steps,
    script: null,
    stagings: [],
    references: [],
    setsComing: [],
    shotSteps: [],
    shots: [],
    sceneCells: [],
    sceneVideo: null,
    captions: null,
    progress: [],
  };

  // Shots in the script's order; one the status has but the script doesn't comes after them.
  const rows = new Map<string, ShotRow>();
  for (const shot of script?.shots ?? []) {
    if (shot.id) rows.set(shot.id, { id: shot.id, shot, cells: {} });
  }
  const cellsOf = new Map<string, Cell[]>();
  for (const status of statuses) {
    const step = byName.get(status.step);
    if (!step) continue;
    const made = cell(status);
    cellsOf.set(step.name, [...(cellsOf.get(step.name) ?? []), made]);
    if (step.scope === "asset") board.references.push(made);
    else if (step.media === "layout") board.stagings.push(made);
    else if (step.media === "script") board.script = made;
    else if (step.scope === "scene" && step.media === "video") board.sceneVideo = made;
    else if (step.scope === "scene") {
      board.sceneCells.push(made);
      if (step.media === "captions") board.captions = made;
    }
    else {
      const id = status.target.shot!;
      const row = rows.get(id) ?? { id, shot: null, cells: {} };
      rows.set(id, row);
      row.cells[step.name] = [...(row.cells[step.name] ?? []), made];
    }
  }
  board.shots = [...rows.values()];
  // The scene doesn't list them, since it doesn't wait for them.
  board.setsComing = jobs.flatMap((job) => {
    const own = ownOutput(job);
    if (!own || own.step !== setStep(steps)?.name || (job.cancel_requested && !job.current.length)) return [];
    const key = outputKey({ step: own.step, target: own as Target });
    return board.references.some((each) => each.key === key) ? [] : [key];
  });
  board.shotSteps = steps.filter((step) => step.scope === "shot" || step.scope === "effect");
  board.progress = steps
    .filter((step) => cellsOf.has(step.name))
    .map((step) => {
      const cells = cellsOf.get(step.name)!;
      const done = cells.filter((each) => each.state === "done" || each.state === "skipped").length;
      const free = cells.filter((each) => NEEDS_WORK.includes(each.state as SlotState));
      const runnable = free.filter((each) => each.status.refusal === null);
      const refused = free.filter((each) => each.status.refusal !== null);
      const state = mostPressing(cells.map((each) => each.state));
      return { step, cells, done, total: cells.length, state, runnable, refused };
    });
  return board;
}

/**
 * What a step's button in the strip makes, in words, and what it leaves out since the step refuses to make it, with
 * why: "Make the 2 sound effects that can be made now; 1 can't be made as the scene is now: Effect 2 starts at 5s…".
 * With none it can make, how many it can't, unless that's all of them. sceneName: what the project's workflow calls a
 * scene. price: what the outputs it makes cost, said after them ("…, about $0.04; 1 can't be made…"); "" for nothing.
 */
export function stepRunTitle(progress: StepProgress, sceneName: string, price = ""): string {
  const { step, total, refused, runnable: makes } = progress;
  const count = makes.length === 1 ? "the one" : `the ${makes.length}`;
  const title = `Make ${count} ${step.label.toLowerCase()} that can be made now${price && `, ${price}`}`;
  if (!refused.length) return title;
  const why = whyRefused(refused, sceneName);
  if (makes.length) return `${title}; ${refused.length} ${why}`;
  return refused.length < total ? `${step.label}: ${refused.length} ${why}` : `${step.label} ${why}`;
}

/**
 * What the title of "Make the reference images" or "Make the sets" says: makes, which is what it makes, then how many
 * their step refuses to make, with why. With none it can make, it says that the others are being made, or that they
 * can't be. what: what they are ("The sets").
 */
export function toMakeTitle(
  { toMake, making, refused }: { toMake: Output[]; making: boolean; refused: { count: number; why: string } | null },
  what: string,
  makes: string,
): string {
  if (toMake.length) return refused ? `${makes} ${refused.count} ${refused.why}` : makes;
  if (refused && !making) return `${what} ${refused.why}`;
  const onTheirWay = `${what} it waits for are being made`;
  return refused ? `${onTheirWay}; ${refused.count} ${refused.why}` : onTheirWay;
}

/**
 * Why outputs that their step refuses to make (at least one) aren't made, to say after what they are, with the first
 * one's reason: "can't be made as the scene is now: Effect 2 starts at 5s… (and 1 more)". sceneName: as in stepRunTitle.
 */
export function whyRefused(refused: Cell[], sceneName: string): string {
  const more = refused.length > 1 ? ` (and ${refused.length - 1} more)` : "";
  return `can't be made as the ${sceneName} is now: ${refused[0].status.refusal}${more}`;
}

/** Every one of a scene's outputs on the board but its reference images and set, and those of the steps in without. */
export function boardOutputs(board: Board, without: string[] = []): Cell[] {
  return [
    ...[board.script, ...board.stagings, board.sceneVideo].filter((each): each is Cell => each !== null),
    ...board.shots.flatMap((row) => Object.values(row.cells).flat()),
    ...board.sceneCells,
  ].filter((each) => !without.includes(each.status.step));
}

/**
 * What running the whole scene would make now: each step with outputs that need work and that the run doesn't stop
 * before (held), how many, and their keys (see outputKey). Reference images aren't among them: a scene run doesn't make
 * them. Steps after the script only know their outputs once it exists, so before that it's the script and the scene's
 * own outputs. without: the steps the run is asked to leave out, by name.
 */
export function runSummary(board: Board, without: string[] = []): StepCount[] {
  return byStep(board, runMakes(board, without).map(({ key }) => key));
}

/** How many of a step's outputs, and their keys (see outputKey). */
export type StepCount = { step: StepInfo; count: number; keys: string[] };

function runMakes(board: Board, without: string[]): Cell[] {
  // What's made from a set that's coming (Board.setsComing), directly or through others, which the run leaves for after
  // it: in step order, each after what it's made from.
  const later = new Set(board.setsComing);
  for (const { status, key } of board.progress.flatMap(({ cells }) => cells)) {
    if (needsWork(status.state) && status.made_from.some((each) => later.has(each))) later.add(key);
  }
  return boardOutputs(board, without).filter(
    ({ status, key }) => needsWork(status.state) && !held(status) && !later.has(key),
  );
}

/**
 * Whether the scene is staged at a place, by its staging's key, once the set that's being made for it is
 * (Board.setsComing): where a shot there is made from it, which none is that goes on without one.
 */
export const setComesTo = (board: Board, staging: string) =>
  board.shots.flatMap(({ cells }) => Object.values(cells).flat()).some(({ status }) =>
    status.made_from.some((each) => board.setsComing.includes(each) && staging.endsWith(each.slice(each.indexOf("/")))),
  );

/**
 * What's made of the places whose sets are coming (Board.setsComing) once those are, by key: their stagings, and their
 * shots' plates, which the scene doesn't list until then, and keyframes. What they cost isn't known either: the API
 * prices them as they are without a set.
 */
export function stagedOnceMade(board: Board): string[] {
  const plates = plateStep(board.shotSteps)?.name;
  const keyframes = board.shots.flatMap(({ id, cells }) =>
    Object.values(cells).flat()
      .filter(({ status }) => status.made_from.some((each) => board.setsComing.includes(each)))
      .map(({ key }) => ({ id, key })),
  );
  return [
    ...board.stagings.map(({ key }) => key).filter((key) => setComesTo(board, key)),
    ...keyframes.flatMap(({ id, key }) => [`${plates}/${id}`, key]),
  ];
}

/**
 * What running the whole scene may go on to make, and pay for, besides its summary, by step: what's done but made from
 * something it makes, which that may put out of date, or left out by an edit that a new video take won't have
 * (SlotStatus.remade_after), and what waits only for reference images (or sets) that are queued or being made, since
 * the run waits for those and then goes on, without waiting for anyone to check them: also what comes of staging a
 * place once it has the set that's being made for it (Board.setsComing). Not all of it need be made: a line that comes
 * out as long as the last one leaves its video as it is. without: as for
 * runSummary, so what only follows from a video, such as an effect removed from the last take, isn't among them either.
 */
export function runMayMake(board: Board, without: string[] = []): StepCount[] {
  const coming = new Set(
    board.references.filter(({ state }) => state === "queued" || state === "making").map(({ key }) => key),
  );
  const outputs = boardOutputs(board, without);
  const now = new Set(runMakes(board, without));
  const next = outputs.filter(
    (each) =>
      needsWork(each.status.state) && !now.has(each) && !held(each.status, (image) => coming.has(outputKey(image))),
  );
  const made = new Set([...now, ...next].map(({ key }) => key));
  for (const key of coming) made.add(key);
  const again = outputs.filter(
    ({ status }) => status.remade_after.some((each) => made.has(outputKey(each))),
  );
  return byStep(board, [...new Set([...stagedOnceMade(board), ...[...next, ...again].map(({ key }) => key)])]);
}

function byStep(board: Board, outputs: string[]): StepCount[] {
  return board.steps
    .map((step) => {
      const keys = outputs.filter((key) => key.split("/")[0] === step.name);
      return { step, count: keys.length, keys };
    })
    .filter(({ count }) => count > 0);
}

/**
 * Whether one of the script's shots has no video in use yet, up to date or not, so the scene's editor plays its
 * keyframe in its place. picture: the step that makes a shot's video.
 */
export function unfilmed(board: Board, picture: string): boolean {
  return board.shots.some((row) => row.shot && (row.cells[picture]?.[0]?.status.selected ?? null) === null);
}

/** The steps, by name, that a run without the videos leaves out: the one that makes them, and all that's made from it. */
export const fromPicture = (board: Board): string[] =>
  board.progress.filter(({ step }) => step.from_picture).map(({ step }) => step.name);

/**
 * Whether running the whole scene makes the videos, which cost the most and which the scene can be previewed without:
 * - "asked": it makes, or may go on to make, some shot's first video, as with a script it writes (first), and there's
 *   anything else to make, so it can leave them out.
 * - "left" out without asking: some shot has none, and it lists no video or lip sync, as while no shot's images are
 *   made. If they were made while it runs, it would go on to videos nobody was told of.
 * - "made": there's nothing to ask.
 * picture: the step that makes a shot's video.
 */
export function videosOfRun(board: Board, picture: string): { videos: "asked" | "left" | "made"; first: boolean } {
  const steps = (without: string[] = []) =>
    [...runSummary(board, without), ...runMayMake(board, without)].map(({ step }) => step);
  const runs = steps();
  const writes = runs.some((step) => step.media === "script");
  const lacks = unfilmed(board, picture);
  const first = writes || (lacks && runs.some((step) => step.name === picture));
  const listed = runs.some((step) => step.from_picture && step.media === "video");
  if (lacks && !writes && !listed) return { videos: "left", first };
  return { videos: first && steps(fromPicture(board)).length ? "asked" : "made", first };
}

/** The reference images that some of cells wait for, by key (see outputKey), in the order they're first waited for. */
function waitedFor(cells: Cell[]): Set<string> {
  return new Set(
    cells.flatMap((cell) => (needsWork(cell.status.state) ? cell.status.waits_for : []))
      .filter((each) => ofBible(each.target))
      .map(outputKey),
  );
}

/**
 * The bible's outputs that the scene's outputs wait for, in the order the board shows them: reference images, sets, and
 * the reference images a set they wait for is made from (a location's, which a staged shot doesn't send).
 */
export function waitingImages(board: Board): Cell[] {
  const keys = waitedFor(boardOutputs(board));
  const sets = board.references.filter((cell) => keys.has(cell.key));
  for (const key of waitedFor(sets)) keys.add(key);
  return board.references.filter((cell) => keys.has(cell.key));
}

/**
 * Of the reference images (or sets) a scene waits for, those "Make the reference images" ("Make the sets") queues: not
 * made yet, failed or out of date. One that's queued or being made is left out, so it isn't queued twice, and so is
 * one that waits itself: a must-match prop's image, which waits for the user to upload it, and a set, which waits for
 * its location's images. So is one its step refuses to make (imagesRefused), whose job would only fail.
 */
export function imagesToMake(images: Cell[]): Cell[] {
  return images.filter((cell) => NEEDS_WORK.includes(cell.state as SlotState) && cell.status.refusal === null);
}

/**
 * Of the reference images (or sets) asked for, those that are still to be made (imagesToMake) as the scene and the
 * project's jobs are now: a job of one makes a new take whatever its state.
 */
export function stillToMake(asked: Output[], statuses: SlotStatus[], jobs: Job[]): Output[] {
  const keys = asked.map(outputKey);
  const cells = statuses.map((status) => ({ status, state: cellState(status, jobs), key: outputKey(status) }));
  return imagesToMake(cells.filter(({ key }) => keys.includes(key))).map(({ status: { step, target } }) => ({ step, target }));
}

/**
 * Of the reference images (or sets) a scene waits for, those no job has that need work and that their step refuses to
 * make as things are (SlotStatus.refusal).
 */
export function imagesRefused(images: Cell[]): Cell[] {
  return images.filter((cell) => NEEDS_WORK.includes(cell.state as SlotState) && cell.status.refusal !== null);
}

/** Of the reference images that outputs wait for, those a scene run doesn't wait for: neither queued nor being made. */
export function imagesToAskFor(images: Cell[]): Cell[] {
  return images.filter((cell) => cell.state !== "queued" && cell.state !== "making");
}

/** The reference images a shot's outputs wait for. */
export function shotWaitsFor(board: Board, row: ShotRow): Cell[] {
  const keys = waitedFor(Object.values(row.cells).flat());
  return board.references.filter((cell) => keys.has(cell.key));
}

/**
 * The outputs that wait for the user before they can be made (SlotStatus.needs), with what to do: a shot's, such as
 * lip sync for a shot whose speaker isn't marked ("Lip sync · Shot 2"), and a reference image that has to be uploaded
 * ("Reference images · Fizz"). A run of the whole scene stops before them. without: the steps the run is asked to leave
 * out, whose outputs it doesn't come to.
 */
export function waitingOnUser(
  board: Board, labels: SceneLabels, project: Project, without: string[] = [],
): { output: string; needs: string }[] {
  const asked = (cell: Cell) => cell.status.needs !== null && cell.state !== "skipped";
  const referenceStep = board.progress.find(({ step }) => step.scope === "asset")?.step;
  return [
    ...board.references
      .filter(asked)
      .map((cell) => ({
        output: [referenceStep?.label, referenceName(project, cell.status.target)].filter(Boolean).join(" · "),
        needs: cell.status.needs!,
      })),
    ...board.shots.flatMap((row) =>
      board.shotSteps.filter((step) => !without.includes(step.name)).flatMap((step) =>
        (row.cells[step.name] ?? [])
          .filter(asked)
          .map((cell) => ({ output: `${step.label} · ${labels.shot(row.id)}`, needs: cell.status.needs! })),
      ),
    ),
  ];
}

/**
 * The scene's outputs that their steps refuse to make as things are (SlotStatus.refusal), in step order, together where
 * the reason is the same: a sound effect that starts after its clip ends keeps the subtitles from being made too
 * ("Sound effects · Shot 1, Effect 2 and Subtitles"). A run of the whole scene leaves them out. without: as for
 * waitingOnUser.
 */
export function refusedOutputs(
  board: Board, labels: SceneLabels, without: string[] = [],
): { outputs: string; reason: string }[] {
  const refused: { output: string; reason: string }[] = [];
  const cells = boardOutputs(board, without);
  for (const { step } of board.progress) {
    for (const { status } of cells.filter((each) => each.status.step === step.name)) {
      if (status.refusal === null) continue;
      refused.push({ output: labelled(step.label, outputPlace(labels, status.target)), reason: status.refusal });
    }
  }
  return byReason(refused);
}

/** Outputs that aren't made, by name, together where the reason is the same: "Shot 1 and Shot 3". */
export function byReason(rows: { output: string; reason: string }[]): { outputs: string; reason: string }[] {
  const outputs = new Map<string, string[]>();
  for (const { output, reason } of rows) outputs.set(reason, [...(outputs.get(reason) ?? []), output]);
  return [...outputs].map(([reason, of]) => ({ outputs: andList(of), reason }));
}

/** What a reference image is called: its character's, location's or prop's name, and an extra image's label. */
export type ReferenceParts = { name: string; label: string | null };

/**
 * A reference image's name in its parts, for where each is shown in its own direction (ReferenceName): both are typed
 * text. An entry that isn't in the project is called by its ID.
 */
export function referenceParts(project: Project, target: Target): ReferenceParts {
  const { asset_kind, asset_id, image } = target;
  const entries = { character: project.characters, location: project.locations, prop: project.props };
  const entry = asset_kind && entries[asset_kind].find((each) => each.id === asset_id);
  if (!entry) return { name: asset_id ?? "", label: null };
  const extra = image && entry.extra_images.find((each) => each.id === image);
  return { name: entry.name, label: extra ? extra.label : null };
}

/** A reference image by its character's, location's or prop's name, with an extra image's label: "Mara: Side view". */
export function referenceName(project: Project, target: Target): string {
  const { name, label } = referenceParts(project, target);
  return label === null ? name : `${name}: ${label}`;
}

/** A scene's outputs by how far along they are, for a progress bar: finished, out of date, failed, and the rest. */
export function progressOf(states: Partial<Record<SlotState, number>>) {
  const count = (state: SlotState) => states[state] ?? 0;
  const finished = count("done") + count("skipped");
  const total = Object.values(states).reduce((sum, n) => sum + (n ?? 0), 0);
  return { finished, stale: count("stale"), failed: count("failed"), pending: count("pending"), total };
}

/**
 * Where a target is, in words, numbered as people number them (see numbering.ts): "Scene 2, Shot 3, Effect 1", a place
 * of a scene by its ID, "Scene 2, lucky-dog", or for a reference image, "mara, side_view"; nothing for the whole film's,
 * which its step's label says.
 */
export function describeTarget(target: Partial<Target>, numbering: Numbering): string {
  if (target.scene == null) return [target.asset_id, target.image].filter(Boolean).join(", ");
  const labels = sceneLabels(numbering, target.scene);
  return [
    `Scene ${scenePlace(numbering, target.scene)}`,
    locationOf(target),
    target.shot && labels.shot(target.shot),
    target.effect && labels.effect(target.effect),
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * What a job is doing, or will do, in a few words: "Video · Scene 2, Shot 3", or "… and 2 more" while it makes more;
 * "Film" for the whole film's. A run that names several outputs says how many: "Video ×2 · Scene 2".
 */
export function describeJob(job: Job, steps: StepInfo[], numbering: Numbering): string {
  const label = (name: string | null) => steps.find((step) => step.name === name)?.label ?? name ?? "";
  const [first, ...others] = job.status === "running" ? job.current : [];
  if (first) {
    const more = others.length ? ` and ${others.length} more` : "";
    return labelled(label(first.step), describeTarget(first, numbering)) + more;
  }
  if (job.kind === "make_film") return filmStep(steps)?.label ?? "Film";
  const where = describeTarget({ scene: job.scene, ...placeOf(job), image: job.asset_image }, numbering);
  if (job.kind === "run_all") return `Everything${job.without?.length ? " but the videos" : ""} in ${where}`;
  if (job.kind === "redo") {
    const count = job.remake?.outputs.length;
    const takes = count ? `${count} new ${count === 1 ? "take" : "takes"}` : "New take";
    return `${takes} of ${label(job.step).toLowerCase()} · ${where}`;
  }
  if (job.kind === "change_take") return `Change of ${label(job.step).toLowerCase()} take ${job.take} · ${where}`;
  const named = job.only?.outputs.length ?? 0;
  return `${label(job.step)}${named > 1 ? ` ×${named}` : ""} · ${where}`;
}

/**
 * The shot, the sound effect, and the place or the bible's entry (asset_id) a job is of, if it's of one: a run that
 * names a single output is that one's.
 */
function placeOf(job: Job): Pick<Target, "shot" | "effect" | "asset_id"> {
  const [first, ...others] = job.only?.outputs ?? [];
  if (!first || others.length) return { shot: job.shot, effect: job.effect, asset_id: job.asset_id };
  return { shot: first.shot, effect: first.effect, asset_id: first.location ?? null };
}

/**
 * Outputs (such as what another take of one puts out of date) in a few words, by step in the steps' order, with the
 * scenes they're in: "Keyframe ×3, Video ×3 and Scene ×2, in scenes 1 and 2"; null for none.
 */
export function describeOutputs(outputs: Output[], steps: StepInfo[], numbering: Numbering): string | null {
  if (!outputs.length) return null;
  const counted = steps
    .map((step) => ({ step, count: outputs.filter((each) => each.step === step.name).length }))
    .filter(({ count }) => count > 0);
  const names = counted.map(({ step, count }) => (count > 1 ? `${step.label} ×${count}` : step.label));
  const scenes = [
    ...new Set(outputs.flatMap(({ target }) => (target.scene === null ? [] : [scenePlace(numbering, target.scene)]))),
  ];
  scenes.sort((a, b) => a - b);
  const where = scenes.length ? `, in scene${scenes.length > 1 ? "s" : ""} ${andList(scenes.map(String))}` : "";
  return andList(names) + where;
}

/**
 * What a take of an output puts out of date once it's in use, for the take panel to say before it is: the outputs,
 * summed up (describeOutputs), whether making them again calls a model (costs), which putting a scene together and its
 * subtitles don't, and what they then ask of the user again, in the API's words, each once.
 */
export type OutOfDate = { outputs: string; costs: boolean; asks: string[] };

/**
 * What a take of an output puts out of date, of what's made from the output as the API lists it; null for nothing.
 * take: one of the output's takes that isn't in use, which keeps what the API says it does (kept_by: what was made
 * from it); left out for a take there isn't yet, which nothing was made from.
 */
export function outOfDateWith(
  dependents: Dependent[],
  steps: StepInfo[],
  numbering: Numbering,
  take?: number,
): OutOfDate | null {
  const put = take === undefined ? dependents : dependents.filter((each) => !each.kept_by.includes(take));
  const outputs = describeOutputs(put, steps, numbering);
  if (outputs === null) return null;
  const costs = put.some((each) => steps.some((step) => step.name === each.step && step.model_type !== null));
  return { outputs, costs, asks: [...new Set(put.flatMap((each) => (each.asks ? [each.asks] : [])))] };
}

/**
 * The take panel's warning before a take is put in use, the same wherever it's said: before, the words that come to the
 * outputs ("The new take is used at once, which puts out of date"), then the outputs, that making them again costs when
 * it calls a model, and what it asks of the user again.
 */
export function outOfDateNotice(before: string, { outputs, costs, asks }: OutOfDate): string {
  const cost = costs ? ["Making them again calls their models, at a cost."] : [];
  return [`${before}: ${outputs}.`, ...cost, ...asks].join(" ");
}

/** How another take of an output can come to be, as the take panel's buttons do it. */
export type AnotherTake = "Making" | "Uploading" | "Making or uploading";

/**
 * What the take panel says under its takes' buttons before one is pressed. using: the take looked at, when it isn't
 * the one in use and using it puts something out of date, with what; another: how there can be another take, and what
 * it puts out of date, or null. It says "can": what's made after an output that's made again may come out the same,
 * such as the video of a line whose next reading is as long. One sentence says both when they come to the same.
 */
export function takeNotices(
  using: { take: number; outOfDate: OutOfDate } | null,
  another: { how: AnotherTake; outOfDate: OutOfDate } | null,
): string[] {
  const use = using ? `Using take ${using.take}` : "";
  if (using && another && sameValue(using.outOfDate, another.outOfDate)) {
    const both = `${use}, or ${another.how.toLowerCase()} another, can put out of date`;
    return [outOfDateNotice(both, another.outOfDate)];
  }
  return [
    ...(using ? [outOfDateNotice(`${use} can put out of date`, using.outOfDate)] : []),
    ...(another ? [outOfDateNotice(`${another.how} another take can put out of date`, another.outOfDate)] : []),
  ];
}

/**
 * What running jobs wait to start and why, in a few words, from the first that waits: "Video · Scene 1, Shot 2: Waits
 * for kling/kling-4.0, which runs 1 at a time", "… (and 3 more waiting)"; null when none waits.
 */
export function describeWaits(jobs: Job[], steps: StepInfo[], numbering: Numbering): string | null {
  const waits = jobs.filter((job) => job.status === "running").flatMap((job) => job.waiting);
  const [first, ...others] = waits;
  if (!first) return null;
  const label = steps.find((step) => step.name === first.step)?.label ?? first.step;
  const more = others.length ? ` (and ${others.length} more waiting)` : "";
  return `${labelled(label, describeTarget(first, numbering))}: ${first.reason}${more}`;
}

/**
 * How a failed job ended, for after its own words (describeJob): "failed: …" and why. Where the API tells the output it
 * failed at apart from why (Job.failure), the output is said only as far as the job's words don't say it: not at all
 * for a job of that one output ("New take of script · Scene 1" "failed: The model's script isn't JSON"), by its shot
 * or effect for a step's run ("failed at Shot 2: …"), and with its step for a scene's run or the film's ("failed at
 * Voice · Shot 2: …", "failed at Film subtitles: …"). Then how many more failed, and that the rest is made when the
 * job went on past it. Without the parts, the API's whole sentence, which names what failed itself. A redo that names
 * its outputs says how many of them it made, either way, since the others are as they were: "(1 of 3 made)".
 */
export function describeFailure(job: Job, steps: StepInfo[], numbering: Numbering): string {
  const failure = job.failure;
  const named = job.remake?.outputs.length;
  const count = named !== undefined && `${job.progress.length} of ${named} made`;
  if (!failure) return `failed: ${job.error ?? "no reason was given"}${count ? ` (${count})` : ""}`;
  const at = failedAt(job, failure, steps, numbering);
  const notes = [
    count,
    failure.more > 0 && `and ${failure.more} more failed`,
    failure.rest_made && "everything else it could make is made",
  ].filter(Boolean);
  return `failed${at ? ` at ${at}` : ""}: ${failure.reason}${notes.length ? ` (${notes.join("; ")})` : ""}`;
}

/** The output a job failed at, as far as the job's own words (describeJob) don't say it; "" when they say it all. */
function failedAt(job: Job, failure: JobFailure, steps: StepInfo[], numbering: Numbering): string {
  const labels = failure.scene == null ? null : sceneLabels(numbering, failure.scene);
  const { shot, effect, asset_id } = placeOf(job);
  const where = [
    asset_id === null && locationOf(failure),
    labels && failure.shot && !shot && labels.shot(failure.shot),
    labels && failure.effect && !effect && labels.effect(failure.effect),
  ]
    .filter(Boolean)
    .join(", ");
  // The job's words say its step, or for the film's job, the film's.
  const ownStep = job.kind === "make_film" ? filmStep(steps)?.name : job.step;
  if (failure.step === ownStep) return where;
  return labelled(steps.find((step) => step.name === failure.step)?.label ?? failure.step, where);
}

/** A step's label and where its output is ("Video · Scene 2, Shot 3"), or the label alone for the whole film's. */
function labelled(label: string, where: string): string {
  return where ? `${label} · ${where}` : label;
}

/** The step that makes the whole film's video, or undefined for a workflow that doesn't put its scenes together. */
export function filmStep(steps: StepInfo[]): StepInfo | undefined {
  return steps.find((step) => step.scope === "project" && step.media === "video");
}

/**
 * The scenes the whole film waits for, by number, of the project's (scenes: all of them, in order), in their order:
 * those whose assembled video isn't done (not made, or out of date), from its outputs' statuses.
 */
export function filmWaitsFor(statuses: SlotStatus[], scenes: number[]): number[] {
  const waited = new Set(statuses.flatMap((status) => status.waits_for.map(({ target }) => target.scene)));
  return scenes.filter((scene) => waited.has(scene));
}

/**
 * The scenes the whole film shows, or would if it were made now, as they were last put together though they aren't up to
 * date (SceneSummary.video_behind), by number, in the order of scenes, each with whether bringing it up to date can cost
 * something. waiting: the scenes the film waits for (filmWaitsFor), which are left out, since they're said already.
 */
export function filmBehind(
  scenes: Pick<SceneSummary, "number" | "video_behind" | "update_can_cost">[],
  waiting: number[],
): { scene: number; costs: boolean }[] {
  return scenes
    .filter(({ number, video_behind }) => video_behind?.length && !waiting.includes(number))
    .map(({ number, update_can_cost }) => ({ scene: number, costs: update_can_cost }));
}
