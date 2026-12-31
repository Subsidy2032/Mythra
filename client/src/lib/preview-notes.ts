import type { Timeline, TimelineEffect, TimelineLine, TimelineShot } from "@/lib/api";
import type { SceneLabels } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import { effectEdit, type Draft } from "@/lib/timeline";

/** What the preview shows each shot by, by shot ID: its clip and its keyframe, null for what isn't made yet. */
type Shown = { pictures: Record<string, string | null>; posters: Record<string, string | null> };

/**
 * What the editor says of a scene it plays before everything in it is made, a sentence each: what stands in for the
 * clips, what isn't heard yet, and which shots can still get longer. None once everything is made. labels: what the
 * scene's shots are called. only: the shot a shot's own editor shows, which says nothing of the others, or of the
 * music and ambience.
 */
export function previewNotes(
  timeline: Timeline,
  draft: Draft,
  { pictures, posters }: Shown,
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
  const silent = spoken.filter((shot) => unheard(shot, shot.line!));
  const lines =
    silent.length > 1 && silent.length === spoken.length
      ? "every line"
      : `the ${silent.length > 1 ? "lines" : "line"} of ${named(silent)}`;
  const effects = shots.flatMap((shot) =>
    shot.effects.filter((effect) => unheard(shot, effect) && !effectEdit(draft.editing, effect.id).removed),
  ).length;
  const beds = only ? [] : [timeline.ambience, timeline.music];
  const sounds = [
    ...(silent.length ? [lines] : []),
    ...(effects ? [`${effects} sound ${effects > 1 ? "effects" : "effect"}`] : []),
    ...beds.flatMap((bed) => (bed?.take === null ? [`the ${bed.step}`] : [])),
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
    ...(sounds.length ? [`Not made yet, so not heard: ${andList(sounds)}.`] : []),
    // How long a line lasts is known once its voice is made; one the clip says is planned by its words.
    ...say(
      unfilmed.filter((shot) => shot.line && !shot.line.in_picture && shot.line.take === null),
      "can still get longer: its video is made long enough for its line.",
      "can still get longer: their videos are made long enough for their lines.",
    ),
  ];
}
