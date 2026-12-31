import "server-only";

import { ApiError, getSceneTimeline, type Project, type ProjectRules, type Script, type SlotStatus } from "@/lib/api";
import { graphicUrl, takeUrl } from "@/lib/files";
import { clipSoundKey, effectKey, lineKey } from "@/lib/timeline";
import { keyframeStep } from "@/lib/workflow";

import { addGraphic } from "../../../actions";
import { saveSceneEdit } from "../actions";
import { Editor, type EditorMedia } from "./editor";

/**
 * The editor the page's ?edit= names: "scene" for the whole scene's, or a shot's ID for that shot's. Nothing while the
 * scene has no script to lay out, or for a shot it doesn't have. statuses: the scene's outputs, which say whether the
 * scene can be put together straight after an edit. closeHref: the page without the editor.
 */
export async function EditorLoader({
  token,
  project,
  rules,
  statuses,
  script,
  scene,
  edit,
  busy,
  closeHref,
}: {
  token: string;
  project: Project;
  rules: ProjectRules;
  statuses: SlotStatus[];
  script: Script | null;
  scene: number;
  edit: string | undefined;
  busy: boolean;
  closeHref: string;
}) {
  if (!edit) return null;
  const timeline = await getSceneTimeline(token, project.id, scene).catch((error) => {
    // 409 while there's no script, or no clip length can be worked out for a shot.
    if (error instanceof ApiError && error.status === 409) return null;
    throw error;
  });
  const only = edit === "scene" ? null : edit;
  if (!timeline || (only && !timeline.shots.some((shot) => shot.id === only))) return null;

  const url = (step: string, take: number | null, shot: string | null = null, effect: string | null = null) =>
    take === null ? null : takeUrl(project.id, { scene, step, shot, effect }, take);
  const step = (scope: string, media: string) => rules.steps.find((each) => each.scope === scope && each.media === media);
  // A shot is shown by its own image, the keyframe, where its clip isn't made or hasn't loaded.
  const posterStep = keyframeStep(rules.steps);
  // The steps that make a line's and an effect's sound: the audio a shot has, and the one an effect is.
  const [voiceStep, effectStep] = [step("shot", "audio"), step("effect", "audio")];
  // The step that makes a shot's clip (the first that makes video, before its lip sync), whose take has the sound the
  // clip was made with.
  const videoStep = step("shot", "video");
  const graphics = project.graphics.map((graphic) => ({ ...graphic, url: graphicUrl(project.id, graphic) }));
  const media: EditorMedia = {
    ...{ pictures: {}, posters: {}, sounds: {}, lines: {}, visuals: {}, graphics },
    // The script says whether the scene has them, and a shot's sound whether its clip is made with them.
    clipBeds: (["ambience", "music"] as const).filter(
      (kind) => script?.[kind]?.needed && timeline.shots.some((shot) => shot.sound?.kinds.includes(kind)),
    ),
    outOfDate: [],
  };
  // Something made stays in use, and is played, after what it's made from changed: a voice, after its line did.
  const stale = (name: string | undefined, shot: string | null = null, effect: string | null = null) =>
    statuses.some(
      ({ step, target, state }) =>
        state === "stale" && step === name && target.scene !== null && target.shot === shot && target.effect === effect,
    );
  const outOfDate = (key: string, is: boolean) => is && media.outOfDate.push(key);
  for (const shot of timeline.shots) {
    // A shot whose lip sync isn't made yet is shown by the video it's made from.
    const clip = videoStep ? url(videoStep.name, shot.video_take, shot.id) : null;
    media.pictures[shot.id] = url(shot.picture_step, shot.picture_take, shot.id) ?? clip;
    const poster = statuses.find((each) => each.step === posterStep?.name && each.target.shot === shot.id);
    media.posters[shot.id] = posterStep && poster ? url(posterStep.name, poster.selected, shot.id) : null;
    const filmed = stale(videoStep?.name, shot.id) || stale(shot.picture_step, shot.id);
    outOfDate(shot.id, media.pictures[shot.id] ? filmed : stale(posterStep?.name, shot.id));
    if (shot.line && voiceStep) {
      media.sounds[lineKey(shot.id)] = url(voiceStep.name, shot.line.take, shot.id);
      outOfDate(lineKey(shot.id), !shot.line.in_picture && stale(voiceStep.name, shot.id));
    }
    if (shot.sound && videoStep) media.sounds[clipSoundKey(shot.id)] = url(videoStep.name, shot.video_take, shot.id);
    for (const effect of shot.effects) {
      if (!effectStep) continue;
      media.sounds[effectKey(effect.id)] = url(effectStep.name, effect.take, shot.id, effect.id);
      outOfDate(effectKey(effect.id), !effect.in_picture && stale(effectStep.name, shot.id, effect.id));
    }
    const scripted = script?.shots.find((each) => each.id === shot.id);
    media.lines[shot.id] = scripted?.line ?? "";
    media.visuals[shot.id] = scripted?.visual ?? "";
  }
  for (const bed of [timeline.music, timeline.ambience]) {
    if (!bed) continue;
    media.sounds[bed.step] = url(bed.step, bed.take);
    outOfDate(bed.step, stale(bed.step));
  }

  // Editing puts out of date what the scene makes without a model, its captions and the scene itself: those can be
  // made again straight away when everything else of the scene is done.
  const madeAgain = rules.steps.filter((each) => each.scope === "scene" && each.model_type === null).map((each) => each.name);
  const rest = statuses.filter((each) => each.target.scene !== null && !madeAgain.includes(each.step));
  const assemble = rest.every((each) => each.state === "done" || each.state === "skipped") ? madeAgain : null;
  return (
    <Editor
      // Another editor starts afresh.
      key={edit}
      scene={scene}
      timeline={timeline}
      rules={rules}
      media={media}
      only={only}
      closeHref={closeHref}
      busy={busy}
      assemble={assemble}
      save={saveSceneEdit.bind(null, project.id, scene)}
      addGraphic={addGraphic.bind(null, project.id)}
    />
  );
}
