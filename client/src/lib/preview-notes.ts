import type { Timeline, TimelineEffect, TimelineLine, TimelineShot } from "@/lib/api";
import type { SceneLabels } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import { effectEdit, effectKey, lineKey, type Draft } from "@/lib/timeline";

/**
 * What the preview shows each shot by, by shot ID: its clip and its keyframe, null for what isn't made yet; and, as
 * EditorMedia has them, what of it is out of date, and the music and ambience that come with the clips.
 */
type Shown = {
  pictures: Record<string, string | null>;
  posters: Record<string, string | null>;
  outOfDate: string[];
  clipBeds: string[];
};

/**
 * What the editor says of a scene it plays before everything in it is made, a sentence each: what stands in for the
 * clips, what isn't heard yet, what's out of date, as a voice is once its line was rewritten, and which shots can still
 * get longer. None once everything is made and up to date. labels: what the
 * scene's shots are called. only: the shot a shot's own editor shows, which says nothing of the others, or of the
 * music and ambience.
 */
export function previewNotes(
  timeline: Timeline,
  draft: Draft,
  { pictures, posters, outOfDate, clipBeds }: Shown,
  labels: SceneLabels,
  only: string | null = null,
): string[] {
  const shots = timeline.shots.filter((shot) => !only || shot.id === only);
  const named = (some: TimelineShot[]) => andList(some.map((shot) => labels.shot(shot.id)));
  /** What's said of some of the shots: of one, of several, or of every one there is; nothing of none. */
  const say = (some: TimelineShot[], one: string, several: string, every = `Every shot ${one}`): string[] => {
    if (!some.length) return [];
    if (some.length > 1 && some.length === shots.length) return [every];
    return [`${named(some)} ${some.length > 1 ? several : one}`];
  };
  // A sound the clip makes is heard once there's a clip.
  const unheard = (shot: TimelineShot, sound: TimelineLine | TimelineEffect) =>
    (sound.in_picture ? shot.video_take : sound.take) === null;

  const unfilmed = shots.filter((shot) => !pictures[shot.id]);
  const spoken = shots.filter((shot) => shot.line);
  const isOld = (key: string) => outOfDate.includes(key);
  /** What some lines, some of the effects and some of the music and ambience are called. */
  const sounds = (lines: TimelineShot[], effects: TimelineEffect[], beds: string[]) => [
    ...(lines.length > 1 && lines.length === spoken.length ? ["every line"] : []),
    ...(lines.length === 1 || (lines.length && lines.length < spoken.length)
      ? [`the ${lines.length > 1 ? "lines" : "line"} of ${named(lines)}`]
      : []),
    ...(effects.length ? [`${effects.length} sound ${effects.length > 1 ? "effects" : "effect"}`] : []),
    ...beds.map((bed) => `the ${bed}`),
  ];
  const effects = (is: (shot: TimelineShot, effect: TimelineEffect) => boolean) =>
    shots.flatMap((shot) =>
      shot.effects.filter((effect) => is(shot, effect) && !effectEdit(draft.editing, effect.id).removed),
    );
  const beds = only ? [] : [timeline.ambience, timeline.music].filter((bed) => bed !== null);
  const missing = sounds(
    spoken.filter((shot) => unheard(shot, shot.line!)),
    effects(unheard),
    // Those the clips are made with are heard once there's a clip.
    [
      ...beds.filter((bed) => bed.take === null).map((bed) => bed.step),
      ...(unfilmed.length === shots.length ? clipBeds : []),
    ],
  );
  const shownOld = shots.filter((shot) => isOld(shot.id));
  const old = [
    ...(shownOld.length ? [`the ${shownOld.length > 1 ? "pictures" : "picture"} of ${named(shownOld)}`] : []),
    ...sounds(
      spoken.filter((shot) => isOld(lineKey(shot.id))),
      effects((_, effect) => isOld(effectKey(effect.id))),
      beds.map((bed) => bed.step).filter(isOld),
    ),
  ];
  return [
    ...say(
      unfilmed.filter((shot) => posters[shot.id]),
      "is shown by its keyframe until its video is made.",
      "are shown by their keyframes until their videos are made.",
    ),
    ...say(
      unfilmed.filter((shot) => !posters[shot.id]),
      "has no picture yet, so the preview says what happens in it.",
      "have no picture yet, so the preview says what happens in them.",
      "No shot has a picture yet, so the preview says what happens in each.",
    ),
    ...say(
      shots.filter((shot) => shot.video_take !== null && shot.picture_take === null),
      "still waits for its lip sync.",
      "still wait for their lip sync.",
    ),
    ...(missing.length ? [`Not made yet, so not heard: ${andList(missing)}.`] : []),
    ...(old.length ? [`Out of date, so still as it was before the change: ${andList(old)}.`] : []),
    // How long a line lasts is known once its voice is made, or made again; one the clip says is planned by its words.
    ...say(
      unfilmed.filter(
        (shot) => shot.line && !shot.line.in_picture && (shot.line.take === null || isOld(lineKey(shot.id))),
      ),
      "can still get longer: its video is made long enough for its line.",
      "can still get longer: their videos are made long enough for their lines.",
    ),
  ];
}
