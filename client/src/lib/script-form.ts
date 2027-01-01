import type { Model, ReferenceLimit, Script, Shot, ShotEntries, ShotReference } from "@/lib/api";
import { newKey } from "@/lib/keys";
import { sameValue } from "@/lib/same-value";

// A scene's script as the script editor holds it, and back. Fields are kept as typed (numbers as text) until the
// script is sent; IDs of saved shots and sound effects go back as they were, so their takes stay theirs. The API checks
// everything again (what each shot shows must be in the bible, and so on).

/** A shot's sound effect: what it is (or an effect track), when it starts in the shot and how long it lasts. */
export type SoundInput = { key: number; id: string | null; description: string; start: string; duration: string; track: string };

/**
 * A shot. location and speaker are "" for none (the narrator, for speaker). images: by entry, the images to show.
 * seconds: how long it's planned to run, "" to leave it to its line. lineStart: when its line starts, in seconds.
 * firstFrame: the picture it opens on, which its keyframe shows instead of visual, "" for none. keyframe: whether its
 * video starts from one (off only where the workflow makes them optional). endFrame: whether it ends on an end frame,
 * which pictures lastFrame (kept while it's off, for when it's turned back on). matchShot: the ID of an earlier saved
 * shot whose keyframe its keyframe is drawn with, "" for none. crop: whether its keyframe is cropped out of that
 * shot's instead (kept while it matches none, for when it does again).
 */
export type ShotInput = {
  key: number;
  id: string | null;
  visual: string;
  firstFrame: string;
  keyframe: boolean;
  endFrame: boolean;
  lastFrame: string;
  matchShot: string;
  crop: boolean;
  camera: string;
  seconds: string;
  location: string;
  characters: string[];
  props: string[];
  images: Record<string, string[]>;
  lineKind: Shot["line_kind"];
  speaker: string;
  line: string;
  delivery: string;
  lineStart: string;
  sounds: SoundInput[];
};

/** None, new music (or ambience), a project's track as it is, or (music only) new music based on a track. */
export type CueMode = "none" | "new" | "track" | "variation";
export type CueInput = { mode: CueMode; description: string; track: string; caption: string };

export type ScriptInput = {
  summary: string;
  music: CueInput;
  ambience: CueInput;
  shots: ShotInput[];
  // What the script added to the bible, passed on as it was.
  added: Pick<Script, "new_characters" | "new_locations" | "new_props" | "new_images">;
};

export function blankSound(): SoundInput {
  return { key: newKey(), id: null, description: "", start: "0", duration: "2", track: "" };
}

export function blankShot(): ShotInput {
  return {
    ...{ key: newKey(), id: null, visual: "", firstFrame: "", camera: "", seconds: "", location: "", characters: [], props: [], images: {} },
    ...{ keyframe: true, endFrame: false, lastFrame: "", matchShot: "", crop: false },
    ...{ lineKind: "narration", speaker: "", line: "", delivery: "", lineStart: "0", sounds: [] },
  };
}

function cueInput({ needed, description, track, variation_of, caption = "" }: Script["music"]): CueInput {
  if (!needed) return { mode: "none", description, track: "", caption };
  if (track) return { mode: "track", description, track, caption };
  if (variation_of) return { mode: "variation", description, track: variation_of, caption };
  return { mode: "new", description, track: "", caption };
}

/**
 * The editor's fields for a script, or for a new one (null). Keys count down from -1 in order, the same on the server
 * and in the browser; new items get keys from newKey().
 */
export function toScriptInput(script: Script | null): ScriptInput {
  if (!script) {
    return {
      summary: "",
      music: { mode: "none", description: "", track: "", caption: "" },
      ambience: { mode: "none", description: "", track: "", caption: "" },
      shots: [{ ...blankShot(), key: -1 }],
      added: { new_characters: [], new_locations: [], new_props: [], new_images: [] },
    };
  }
  let key = 0;
  return {
    summary: script.summary,
    music: cueInput(script.music),
    ambience: cueInput(script.ambience),
    shots: script.shots.map((shot) => ({
      key: --key,
      id: shot.id ?? null,
      visual: shot.visual,
      firstFrame: shot.first_frame ?? "",
      keyframe: shot.keyframe ?? true,
      endFrame: Boolean(shot.last_frame?.trim()),
      lastFrame: shot.last_frame ?? "",
      matchShot: shot.match_shot ?? "",
      crop: shot.crop ?? false,
      camera: shot.camera,
      seconds: shot.seconds == null ? "" : String(shot.seconds),
      location: shot.location ?? "",
      characters: shot.characters,
      props: shot.props,
      images: shot.images,
      lineKind: shot.line_kind,
      speaker: shot.speaker ?? "",
      line: shot.line,
      delivery: shot.delivery ?? "",
      lineStart: String(shot.line_start_seconds ?? 0),
      sounds: shot.sounds.map((sound) => ({
        key: --key,
        id: sound.id ?? null,
        description: sound.description,
        start: String(sound.start_seconds),
        duration: String(sound.duration_seconds),
        track: sound.track ?? "",
      })),
    })),
    added: {
      new_characters: script.new_characters,
      new_locations: script.new_locations,
      new_props: script.new_props,
      new_images: script.new_images,
    },
  };
}

function cue({ mode, description, track, caption }: CueInput): Script["music"] {
  return {
    needed: mode !== "none",
    description: mode === "none" ? "" : description.trim(),
    track: mode === "track" ? track : null,
    variation_of: mode === "variation" ? track : null,
    caption: mode === "none" ? "" : caption.trim(),
  };
}

/** The script to send, from valid fields (see validateScript). */
export function fromScriptInput(input: ScriptInput): Script {
  const { needed, description, track, caption } = cue(input.ambience);
  return {
    summary: input.summary.trim(),
    music: cue(input.music),
    // Ambience can't be a variation.
    ambience: { needed, description, track, caption },
    shots: input.shots.map((shot) => ({
      id: shot.id,
      visual: shot.visual.trim(),
      first_frame: shot.firstFrame.trim(),
      // A shot without a keyframe has no end frame and matches nothing.
      keyframe: shot.keyframe,
      last_frame: shot.keyframe && shot.endFrame ? shot.lastFrame.trim() : "",
      match_shot: shot.keyframe && shot.matchShot ? shot.matchShot : null,
      // Only a shot that matches one is cropped out of it.
      crop: shot.keyframe && !!shot.matchShot && shot.crop,
      camera: shot.camera.trim(),
      seconds: shot.seconds.trim() ? Number(shot.seconds) : null,
      ...shotEntries(shot),
      line: shot.line.trim(),
      // Nothing to say or start without a line, whatever was typed before it was removed.
      delivery: shot.line.trim() ? shot.delivery.trim() : "",
      line_start_seconds: shot.line.trim() ? Number(shot.lineStart) : 0,
      // The narrator speaks narration, whoever was chosen before.
      speaker: shot.lineKind === "dialogue" ? shot.speaker || null : null,
      line_kind: shot.lineKind,
      sounds: shot.sounds.map((sound) => ({
        id: sound.id,
        description: sound.description.trim(),
        start_seconds: Number(sound.start),
        // A track lasts as long as it does; the API sets it.
        duration_seconds: sound.track ? 1 : Number(sound.duration),
        track: sound.track || null,
      })),
    })),
    ...input.added,
  };
}

/**
 * Whether saving would make another script than the one the editor started with. Compared as sent, so what isn't sent
 * (an item's key, the words of a last frame that's off) is no change, nor is something typed and taken back.
 */
export function scriptChanged(start: ScriptInput, now: ScriptInput): boolean {
  return !sameValue(fromScriptInput(start), fromScriptInput(now));
}

/**
 * chosen with id in it or not. One the shot started with goes back to its place: the order is part of what the shot's
 * outputs are made from, and says which reference images a model that takes fewer leaves out.
 */
export function toggled(started: string[], chosen: string[], id: string, on: boolean): string[] {
  const now = on ? [...chosen, id] : chosen.filter((each) => each !== id);
  return [...started.filter((each) => now.includes(each)), ...now.filter((each) => !started.includes(each))];
}

/**
 * What decides the shot's reference images, to ask the API about (getShotReferences): what it shows, and which stills
 * it has and the shot it matches. Its last frame goes as whether it has one, so typing it asks for nothing.
 */
export function referenceEntries(shot: ShotInput): ShotEntries {
  return {
    ...shotEntries(shot),
    keyframe: shot.keyframe,
    last_frame: shot.keyframe && shot.endFrame ? "yes" : "",
    match_shot: shot.keyframe && shot.matchShot ? shot.matchShot : null,
    crop: shot.keyframe && !!shot.matchShot && shot.crop,
  };
}

/** What the shot shows, as it's sent. */
export function shotEntries(shot: ShotInput): Pick<ShotEntries, "location" | "characters" | "props" | "images"> {
  // Only the images of entries the shot still shows.
  const shown = new Set([...shot.characters, shot.location, ...shot.props]);
  return {
    location: shot.location || null,
    characters: shot.characters,
    props: shot.props,
    images: Object.fromEntries(Object.entries(shot.images).filter(([entry, ids]) => shown.has(entry) && ids.length)),
  };
}

/** A list in words: "a", "a and b", "a, b and c". */
const inWords = (items: string[]) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`);

/**
 * What the editor says about a shot's reference images (see getShotReferences): how many there are and how many each
 * step's model takes, and for each step that takes some but not all, what it leaves out. nameOf: an entry's name, with
 * an extra image's label, or a shot's keyframe. picturedBy: the steps that picture the shot (an end frame only where it
 * has one); every step of limits without it. Null when the shot shows nothing.
 */
export function referenceNote(
  references: ShotReference[],
  allLimits: ReferenceLimit[],
  nameOf: (reference: ShotReference) => string,
  picturedBy?: string[],
): { summary: string; leftOut: string[] } | null {
  if (!references.length) return null;
  const limits = picturedBy ? allLimits.filter(({ step }) => picturedBy.includes(step)) : allLimits;
  // An entry's main image is told from its others in the same shot.
  const several = ({ kind, id }: ShotReference) => references.filter((other) => other.kind === kind && other.id === id).length > 1;
  const name = (reference: ShotReference) => nameOf(reference) + (reference.image === null && several(reference) ? " (main)" : "");
  const takes = limits.map(({ label, max_reference_images: most }) =>
    most ? `the ${label.toLowerCase()} takes up to ${most}` : `the ${label.toLowerCase()} takes none`,
  );
  const count = `${references.length} reference image${references.length === 1 ? "" : "s"}`;
  return {
    summary: `${count} for this shot: ${inWords(takes)}.`,
    leftOut: limits.flatMap(({ step, label, max_reference_images: most }) => {
      const left = references.filter((reference) => !reference.steps.includes(step)).map(name);
      return most && left.length ? [`The ${label.toLowerCase()} takes only ${most}, so it leaves out ${inWords(left)}.`] : [];
    }),
  };
}

/** Why the script can't be saved, or null. */
export function validateScript(input: ScriptInput): string | null {
  if (!input.summary.trim()) return "Give the script a summary: later scenes are written from it";
  for (const [name, { mode, description, track }] of [
    ["music", input.music],
    ["ambience", input.ambience],
  ] as const) {
    if ((mode === "track" || mode === "variation") && !track) return `Choose the track the ${name} uses`;
    if (mode === "new" && !description.trim()) return `Describe the ${name}, or choose none`;
  }
  if (!input.shots.length) return "A script needs at least one shot";
  for (const [index, shot] of input.shots.entries()) {
    const name = `Shot ${index + 1}`;
    if (!shot.visual.trim()) return `${name}: describe what happens in it`;
    const seconds = Number(shot.seconds);
    if (shot.seconds.trim() && !(Number.isFinite(seconds) && seconds > 0)) {
      return `${name}: give its length in seconds, or leave it empty`;
    }
    if (shot.lineKind === "dialogue" && !shot.speaker) return `${name}: choose who speaks the line`;
    if (shot.lineKind === "dialogue" && !shot.line.trim()) return `${name}: write the line, or make it narration`;
    const lineStart = Number(shot.lineStart);
    if (shot.line.trim() && (shot.lineStart.trim() === "" || !Number.isFinite(lineStart) || lineStart < 0)) {
      return `${name}: start its line at 0 seconds or later`;
    }
    if (shot.keyframe && shot.endFrame && !shot.lastFrame.trim()) {
      return `${name}: describe the last frame it ends on, or take its end frame off`;
    }
    if (shot.keyframe && shot.matchShot) {
      const matched = input.shots.findIndex((each) => each.id === shot.matchShot);
      if (matched < 0) return `${name}: the shot it matches was removed; choose another, or none`;
      if (matched >= index) return `${name} matches Shot ${matched + 1}, which comes after it; it can only match an earlier shot`;
      if (!input.shots[matched].keyframe) return `${name} matches Shot ${matched + 1}, which has no keyframe; choose another`;
    }
    for (const [number, sound] of shot.sounds.entries()) {
      const effect = `${name}, sound effect ${number + 1}`;
      if (!sound.track && !sound.description.trim()) return `${effect}: describe it, or choose a track`;
      const start = Number(sound.start);
      if (sound.start.trim() === "" || !Number.isFinite(start) || start < 0) return `${effect}: start at 0 seconds or later`;
      const duration = Number(sound.duration);
      if (!sound.track && !(Number.isFinite(duration) && duration > 0)) return `${effect}: give it a length in seconds`;
    }
  }
  return null;
}

/**
 * What the editor says about a shot's stills that won't all reach its video model (video: the project's video model,
 * null when it isn't known), or null.
 */
export function framesNote(shot: ShotInput, video: Pick<Model, "supports_first_frame" | "supports_last_frame"> | null): string | null {
  if (!video || !shot.keyframe) return null;
  if (!video.supports_first_frame) return "The video model can't start from a keyframe, so the video is made without it.";
  if (shot.endFrame && !video.supports_last_frame) return "The video model can't end on a last frame, so the video is made without the end frame.";
  return null;
}
