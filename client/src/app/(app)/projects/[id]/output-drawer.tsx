import "server-only";

import {
  getAssetSlot,
  getChangeReferences,
  getDependents,
  getFoundCrop,
  getFoundSpeaker,
  getOutputCosts,
  getReferenceChangeReferences,
  getReferenceCosts,
  getReferenceDependents,
  getSetParts,
  getSlot,
  listModels,
  listUnofferedModels,
  REFERENCE_STEP,
  type Dependent,
  type Job,
  type Numbering,
  type Project,
  type ProjectRules,
  type Script,
  type Slot,
  type SlotStatus,
  type Staging,
  type StepInfo,
  type Take,
  type TakeInput,
  type Target,
} from "@/lib/api";
import { aspectOf } from "@/lib/crop";
import { capitalized, keyframeStep, plateStep, setStep, stagingStep } from "@/lib/workflow";
import { referenceUrl, setViewUrl, shotViewUrl, takeUrl, viewVersion } from "@/lib/files";
import { sceneLabels, scenePlace } from "@/lib/numbering";
import { uploadLimit } from "@/lib/project-form";
import { setPictures } from "@/lib/set-pictures";
import {
  cellState,
  editsWait,
  isProject,
  leftOutOfRun,
  locationOf,
  needsWork,
  ofBible,
  outOfDateWith,
  outputKey,
  placesWait,
  parseOutputKey,
  referenceParts,
  slotOf,
  turnedOff,
} from "@/lib/scene-board";
import { inputsOnce } from "@/lib/takes";

import {
  TakeDrawer,
  type ChangeImage,
  type CropInfo,
  type LayoutView,
  type MadeFrom,
  type SeedInUse,
  type SpeakerPicture,
} from "./take-drawer";

/** The character, location or prop a reference image is of. */
function entryOf(project: Project, { asset_kind, asset_id }: Target) {
  if (!asset_kind) return undefined;
  const entries = { character: project.characters, location: project.locations, prop: project.props }[asset_kind];
  return entries.find((each) => each.id === asset_id);
}

/** Which of its entry's images a reference image is. */
function imageTitle(project: Project, target: Target): string {
  const extra = target.image && entryOf(project, target)?.extra_images.find((each) => each.id === target.image);
  return extra ? extra.label : (target.image ?? "Main image");
}

/** What a bible entry's output is called: its entry, and which of its images, or its step's for another (a set). */
function assetTitle(project: Project, step: StepInfo, target: Target): string {
  const which = step.name === REFERENCE_STEP ? imageTitle(project, target) : step.label;
  return `${entryOf(project, target)?.name ?? target.asset_id} · ${which}`;
}

/**
 * What the drawer calls an output: a reference image by its entry (and image), a set by its place, a shot's by the shot,
 * a staging by the scene and its place, the scene, or the whole film (with what the workflow calls a project).
 */
function titleOf(
  project: Project, step: StepInfo, target: Target, numbering: Numbering, scene = "scene", whole = "project",
): string {
  const { shot, effect } = target;
  if (ofBible(target)) return assetTitle(project, step, target);
  if (isProject(target)) return `The whole ${whole}`;
  const labels = sceneLabels(numbering, target.scene!);
  if (shot) return [labels.shot(shot), effect && labels.effect(effect)].filter(Boolean).join(" · ");
  const place = locationOf(target);
  const name = place !== null && (entryOf(project, target)?.name ?? place);
  return [`${capitalized(scene)} ${scenePlace(numbering, target.scene!)}`, name].filter(Boolean).join(" · ");
}

/**
 * How the drawer shows other outputs that the drawer's own output (own) was or can be made from, by their keys: each
 * one's name (a reference image's, a set's, the step's for another of the shot's outputs, or with its shot's, another
 * shot's still, and another scene's with its scene too), a link that opens its takes when the page shows them, and a
 * take's image if it's one. sceneName: what the project's workflow calls a scene.
 */
function inputNames(
  project: Project,
  rules: ProjectRules,
  statuses: SlotStatus[],
  scene: number | null,
  own: string,
  numbering: Numbering,
  sceneName: string,
) {
  const shown = new Set(statuses.map(outputKey));
  const ownShot = parseOutputKey(own, rules.steps, scene)?.target.shot;
  const named = (key: string) => {
    const parsed = parseOutputKey(key, rules.steps, scene);
    const { shot, scene: itsScene = null } = parsed?.target ?? {};
    const elsewhere = itsScene !== null && itsScene !== scene;
    const labels = itsScene === null ? null : sceneLabels(numbering, itsScene);
    const where = elsewhere ? `, ${capitalized(sceneName)} ${scenePlace(numbering, itsScene)}` : "";
    // Another scene's own output (one of the scenes a whole film is made from): the scene, or the step's of it.
    const ofScene = elsewhere && !shot && parsed?.step.scope === "scene";
    const sceneVideo = parsed?.step.media === "video";
    const name = !parsed
      ? key
      : ofBible(parsed.target)
        ? assetTitle(project, parsed.step, parsed.target)
        : ofScene
          ? `${sceneVideo ? "" : `${parsed.step.label} of `}${capitalized(sceneName)} ${scenePlace(numbering, itsScene)}`
          : shot && labels && (shot !== ownShot || elsewhere)
            ? `${parsed.step.label} of ${labels.shot(shot)}${where}`
            : parsed.step.label;
    return { key, name, href: shown.has(key) && key !== own ? `?output=${key}` : null, own: key === own };
  };
  const imageOf = (key: string, number: number) => {
    const parsed = parseOutputKey(key, rules.steps, scene);
    if (parsed?.step.media !== "image") return null;
    const { step, target } = parsed;
    return ofBible(target)
      ? referenceUrl(project.id, target.asset_kind, target.asset_id!, number, target.image)
      : takeUrl(project.id, slotOf(step.name, target), number);
  };
  return { named, imageOf };
}

/**
 * What the model made a take from (see Take.inputs), for the drawer, named as inputNames does. own: the drawer's
 * output, whose take a changed take came from, which the drawer looks at instead. Null for a take that didn't record
 * it.
 */
function madeFromOf(names: ReturnType<typeof inputNames>, take: Take): MadeFrom | null {
  if (take.inputs === null) return null;
  const { named, imageOf } = names;
  return {
    used: inputsOnce(take.inputs).map(({ output, take: number }) => ({ ...named(output), take: number, image: imageOf(output, number) })),
    leftOut: take.left_out.map(({ output, reason }) => ({ ...named(output), reason })),
  };
}

// What the menu of images a change can send groups them under, by the kind of entry they're of; a shot's stills are
// the scene's.
const ENTRY_GROUPS = { character: "Characters", location: "Locations", prop: "Props" };

/**
 * An image a change can send as a reference, for the change form: named and pictured as inputNames does, in the group
 * of its kind of entry, or of its scene (this one, or another by its place).
 */
function changeImageOf(
  names: ReturnType<typeof inputNames>,
  rules: ProjectRules,
  scene: number | null,
  sceneName: string,
  numbering: Numbering,
) {
  return ({ output, take }: TakeInput): ChangeImage => {
    const target = parseOutputKey(output, rules.steps, scene)?.target;
    const group = target && ofBible(target)
      ? ENTRY_GROUPS[target.asset_kind]
      : target?.scene != null && target.scene !== scene
        ? `${capitalized(sceneName)} ${scenePlace(numbering, target.scene)}`
        : `This ${sceneName}`;
    return { key: output, take, name: names.named(output).name, image: names.imageOf(output, take), group };
  };
}

/**
 * The picture a shot's speaker is marked on: its keyframe in use, or for a shot without one (where keyframes are
 * optional), its video's, on its first frame; with no take while it has none.
 */
function speakerPicture(
  project: Project,
  statuses: SlotStatus[],
  keyframe: string | undefined,
  picture: string | undefined,
  target: Target,
): SpeakerPicture {
  const ofShot = (step: string | undefined) => statuses.find((each) => each.step === step && each.target.shot === target.shot);
  const shotKeyframe = ofShot(keyframe);
  const status = shotKeyframe ?? ofShot(picture);
  const kind = shotKeyframe || !picture ? "keyframe" : "video";
  if (!status || status.selected === null) return { kind, url: null, take: null };
  return { kind, url: takeUrl(project.id, slotOf(status.step, status.target), status.selected), take: status.selected };
}

/**
 * Where a cropped shot's keyframe is cut out of (the keyframe step's, step) the keyframe of the shot it matches
 * (source): that shot's name and its keyframe in use, and where it's placed (found).
 */
function cropInfo(
  project: Project,
  rules: ProjectRules,
  statuses: SlotStatus[],
  step: string,
  target: Target,
  source: string,
  numbering: Numbering,
  found: CropInfo["found"],
): CropInfo {
  const status = statuses.find((each) => each.step === step && each.target.shot === source);
  const selected = status?.selected ?? null;
  return {
    source: sceneLabels(numbering, target.scene!).shot(source),
    picture: status && selected !== null ? { url: takeUrl(project.id, slotOf(step, status.target), selected), take: selected } : null,
    found,
    aspect: aspectOf(project.aspect_ratio),
    minWidth: rules.min_crop_width,
  };
}

/**
 * How many of a set's other takes are asked what they'd keep, the newest: every save by hand is a take, and each is asked
 * of all that's made in the set, in every scene.
 */
const SET_TAKES_ASKED = 10;

/** How long the longer side of a view in a list of them is, in pixels: twice what it's shown at. */
const PAIR_SIZE = 640;

/**
 * The pictures the drawer shows of a 3D layout: for a set, it from above, then each of its place's reference images
 * whose camera it knows (opening its takes), beside it from there; for a staging, its set from above with
 * everyone where the scene starts, then each staged shot's view through its camera (opening its plate's takes); for a
 * staged shot's plate or keyframe, its view (opening the staging's takes). Each is drawn of the takes in use, whose
 * numbers are in the URL, so another take is drawn afresh. None for other outputs.
 */
function layoutViews(
  project: Project,
  rules: ProjectRules,
  statuses: SlotStatus[],
  step: StepInfo,
  target: Target,
  slot: Slot,
  numbering: Numbering,
  script: Script | null,
): LayoutView[] {
  const selected = slot.selected;
  if (step.media === "layout" && selected !== null && ofBible(target)) {
    const location = target.asset_id!;
    const take = slot.takes.find((each) => each.number === selected);
    const taken = setPictures(take, target, statuses).map((each) => ({
      label: imageTitle(project, each.at),
      url: referenceUrl(project.id, "location", location, each.take, each.at.image),
      href: `?output=${each.key}`,
      beside: {
        label: "The set from there" + (each.madeFrom === null ? "" : `, made from the image's take ${each.madeFrom}`),
        url: setViewUrl(project.id, location, null, each.version, { image: each.image, size: PAIR_SIZE }),
        href: null,
      },
    }));
    return [{ label: "From above", url: setViewUrl(project.id, location, null, selected), href: null }, ...taken];
  }
  const scene = target.scene;
  if (scene === null) return [];
  const labels = sceneLabels(numbering, scene);
  const plates = plateStep(rules.steps)?.name;
  const plateOf = (shot: string) =>
    statuses.find((each) => each.step === plates && each.target.shot === shot);
  const setAt = (location: string) =>
    statuses.find((each) => each.step === setStep(rules.steps)?.name && each.target.asset_id === location);
  const versionOf = (location: string, staging: number) => viewVersion(location, setAt(location)?.selected, staging);
  if (step.media === "layout" && selected !== null) {
    const staging = slot.takes.find((each) => each.number === selected)?.content as Staging | null | undefined;
    if (!staging) return [];
    // Not one that has left the place, though the staging still has its camera.
    const shots = (script?.shots ?? []).flatMap(({ id, location }) => {
      const plate = id && location === staging.location && staging.shots[id] && plateOf(id);
      return plate ? [{ id, plate }] : [];
    });
    return [
      { label: "From above", url: setViewUrl(project.id, staging.location, scene, versionOf(staging.location, selected)), href: null },
      ...shots.map(({ id, plate }) => ({
        label: labels.shot(id),
        url: shotViewUrl(project.id, scene, id, versionOf(staging.location, selected), { size: PAIR_SIZE }),
        href: `?output=${outputKey(plate)}`,
      })),
    ];
  }
  // A staged shot's plate, or its keyframe drawn on it, with the staging of the shot's place.
  const staged = target.shot && plateOf(target.shot);
  const location = script?.shots.find((each) => each.id === target.shot)?.location;
  const staging = statuses.find(
    (each) => each.step === stagingStep(rules.steps)?.name && locationOf(each.target) === location,
  );
  if (!staged || !location || !staging || staging.selected === null || (step.name !== plates && step.frame !== "first")) return [];
  return [{
    label: `${labels.shot(target.shot!)} · open the staging`,
    url: shotViewUrl(project.id, scene, target.shot!, versionOf(location, staging.selected)),
    href: `?output=${outputKey(staging)}`,
  }];
}

/** The seed the output's next run uses, saying where it's inherited from: its entry or the project. */
function seedOf(project: Project, status: SlotStatus, modelType: string | null): SeedInUse {
  const inherited =
    status.seed_from === "entry"
      ? `${entryOf(project, status.target)?.name ?? status.target.asset_id}'s seed`
      : status.seed_from === "project"
        ? `the project's ${modelType} seed`
        : null;
  return { seed: status.seed, inherited };
}

/**
 * The take drawer of the output the page's ?output= names (see outputKey), among the outputs the page shows
 * (statuses); nothing if it names none of them, or one that isn't needed. scene: the page's scene, null on the project's page. closeHref: the
 * page without the drawer. numbering: how the project's scenes, shots and sound effects are numbered. picture: the
 * step that makes each shot's video, which a shot without a keyframe has its speaker marked on. script: the scene's,
 * by which a shot's keyframe is cropped out of another's; null or left out where there's none. projectName: what the
 * project's workflow calls a project, for the whole film's outputs. changeShot: the shot, by ID, that a change of the
 * script is asked for, which its form starts with; left out for every shot.
 */
export async function OutputDrawer({
  token,
  project,
  rules,
  statuses,
  jobs,
  output,
  scene,
  closeHref,
  numbering,
  sceneName = "scene",
  projectName = "project",
  picture,
  script = null,
  changeShot,
}: {
  token: string;
  project: Project;
  rules: ProjectRules;
  statuses: SlotStatus[];
  jobs: Job[];
  output: string | undefined;
  scene: number | null;
  closeHref: string;
  numbering: Numbering;
  // What the project's workflow calls a scene and a project.
  sceneName?: string;
  projectName?: string;
  picture?: string;
  script?: Script | null;
  changeShot?: string;
}) {
  const parsed = output ? parseOutputKey(output, rules.steps, scene) : null;
  const status = parsed && statuses.find((each) => outputKey(each) === output);
  // What isn't needed has nothing to show or do, unless the user turned it off, which can be undone.
  if (!parsed || !status || (status.state === "skipped" && !turnedOff(status))) return null;
  const { step, target } = parsed;
  const marksSpeaker = step.settings.includes("speaker") && !!target.shot;
  // A keyframe cropped out of the keyframe of the shot it matches.
  const cropped = step.settings.includes("crop") && target.shot
    ? script?.shots.find((each) => each.id === target.shot && each.crop && each.match_shot)
    : undefined;
  // A set in use, which can be looked round.
  const madeSet = step.media === "layout" && ofBible(target) && status.selected !== null;
  const [slot, models, unoffered, dependents, costs, references, foundSpeaker, foundCrop, setParts] = await Promise.all([
    ofBible(target)
      ? getAssetSlot(token, project.id, target.asset_kind, target.asset_id!, target.image ?? undefined, step.name)
      : getSlot(token, project.id, slotOf(step.name, target)),
    listModels(token),
    listUnofferedModels(token),
    // What another take in use puts out of date, said before one is chosen, made, changed or cropped; the panel works
    // without it. Nothing is made from the whole film's outputs.
    isProject(target)
      ? []
      : (ofBible(target)
          ? getReferenceDependents(
              token,
              project.id,
              target.asset_kind,
              target.asset_id!,
              target.image,
              step.name,
              step.media === "layout" ? SET_TAKES_ASKED : undefined,
            )
          : getDependents(token, project.id, slotOf(step.name, target))
        ).catch((): Dependent[] => []),
    ofBible(target)
      ? getReferenceCosts(token, project.id, target.asset_kind, target.asset_id!, target.image, step.name)
      : getOutputCosts(token, project.id, slotOf(step.name, target)),
    // The images a change can send with it: those each take was made from first.
    !step.changeable
      ? null
      : ofBible(target)
        ? getReferenceChangeReferences(token, project.id, target.asset_kind, target.asset_id!, target.image, step.name)
        : getChangeReferences(token, project.id, slotOf(step.name, target)),
    // Where lip sync finds the speaker on the keyframe, shown until they're marked; the panel works without it.
    marksSpeaker ? getFoundSpeaker(token, project.id, slotOf(step.name, target)).catch(() => null) : null,
    // Where a cropped keyframe is placed around its characters, shown until the user draws it; it works without.
    cropped ? getFoundCrop(token, project.id, slotOf(step.name, target)).catch(() => null) : null,
    // What there is to draw of a set; the panel works without it.
    madeSet ? getSetParts(token, project.id, target.asset_id!).catch(() => null) : null,
  ]);
  const names = inputNames(project, rules, statuses, scene, output!, numbering, sceneName);
  const changeImage = changeImageOf(names, rules, scene, sceneName, numbering);
  const urlOf = (take: number) =>
    ofBible(target)
      ? referenceUrl(project.id, target.asset_kind, target.asset_id!, take, target.image)
      : takeUrl(project.id, slotOf(step.name, target), take);
  const urls =
    step.media === "script" || step.media === "layout"
      ? {}
      : Object.fromEntries(slot.takes.map(({ number }) => [number, urlOf(number)]));
  // A video is shown by its shot's image (the keyframe) until it plays; the whole scene's by its first shot's.
  const posterStep = keyframeStep(rules.steps);
  const poster = statuses.find(
    (each) => each.step === posterStep?.name && (!target.shot || each.target.shot === target.shot) && each.selected,
  );
  // The step's model, or its type's default when the project chose none. A default its client dropped still runs here,
  // so its seed and its changes go by it, though it isn't one to choose.
  const choice = project.model_choices[step.name];
  const model = [...models, ...unoffered].find((each) =>
    choice ? each.platform === choice.platform && each.id === choice.model_id : each.type === step.model_type && each.is_default,
  );
  const mustMatch = target.asset_kind === "prop" && project.props.some((prop) => prop.id === target.asset_id && prop.must_match);
  const video = step.media === "video";
  const layout = step.media === "layout";
  // What a take there isn't yet puts out of date, and each take there is but the one in use, which keeps what was
  // made from it.
  const outOfDate = outOfDateWith(dependents, rules.steps, numbering);
  const outOfDateBy = Object.fromEntries(
    slot.takes
      .filter((each) => each.number !== slot.selected)
      .map((each) => [each.number, outOfDateWith(dependents, rules.steps, numbering, each.number)]),
  );
  // A staging kept for a place the scene isn't staged at isn't drawn.
  const views = status.state === "skipped" ? [] : layoutViews(project, rules, statuses, step, target, slot, numbering, script);
  // A staged shot's plate or keyframe, which has its view, is drawn through a camera that can be moved by hand, and a set
  // in use can be changed by hand itself.
  const ownPath = `/projects/${encodeURIComponent(project.id)}`;
  const byHand = target.shot && views.length
    ? { href: `${ownPath}/scenes/${scene}/staging?${new URLSearchParams({ shot: target.shot })}`, label: "Move its camera" }
    : madeSet
      ? { href: `${ownPath}/locations/${encodeURIComponent(target.asset_id!)}/set`, label: "Change it by hand" }
      : null;
  // How large a file uploaded as a take of it can be, and the words that say so.
  const upload = uploadLimit(rules, step.media);
  // The sets the script in use was written before, each by its place's name.
  const beforeSets = status.made_before.filter((each) => ofBible(each.target));
  return (
    <TakeDrawer
      // Another output's takes start afresh, and so does a change of another shot.
      key={changeShot === undefined ? output : `${output} ${changeShot}`}
      projectId={project.id}
      output={{ step: step.name, target }}
      step={step}
      title={titleOf(project, step, status.target, numbering, sceneName, projectName)}
      status={status}
      state={cellState(status, jobs)}
      leftOut={leftOutOfRun(status, jobs)}
      // The reference images it waits for, which running the scene doesn't make, each to open its takes.
      waitsFor={status.waits_for
        .filter((each) => ofBible(each.target))
        .map((each) => ({ key: outputKey(each), ...referenceParts(project, each.target) }))}
      slot={slot}
      costs={costs}
      outOfDate={outOfDate}
      outOfDateBy={outOfDateBy}
      madeFrom={Object.fromEntries(slot.takes.map((take) => [take.number, madeFromOf(names, take)]))}
      urls={urls}
      poster={poster ? takeUrl(project.id, slotOf(poster.step, poster.target), poster.selected) : null}
      tall={aspectOf(project.aspect_ratio) < 1}
      closeHref={closeHref}
      busy={editsWait(jobs)}
      neededWaits={locationOf(target) === null ? null : placesWait(jobs, scene, sceneName)}
      // The whole film is made from its scenes without a model, so another take of an up-to-date one would be the same.
      generates={!mustMatch && (!isProject(target) || needsWork(status.state))}
      mustMatch={mustMatch}
      change={
        step.changeable && references
          ? {
              media: layout ? "layout" : video ? "video" : "image",
              // A layout is changed by the text model with words alone, which any can.
              possible: layout || (video ? (model?.max_change_seconds ?? 0) > 0 : (model?.max_reference_images ?? 0) > 0),
              model: model ? `${model.platform}/${model.id}` : null,
              maxSeconds: model?.max_change_seconds ?? 0,
              maxChars: rules.max_change_chars,
              references: {
                max: references.max,
                suggested: Object.fromEntries(
                  Object.entries(references.suggested).map(([take, inputs]) => [Number(take), inputs.map(changeImage)]),
                ),
                available: references.available.map(changeImage),
              },
            }
          : null
      }
      scriptChange={
        step.media === "script" && !ofBible(target)
          ? {
              rules: project.rules,
              maxChars: rules.max_change_chars,
              maxRuleChars: rules.max_rule_chars,
              shot: changeShot ?? null,
              sets: beforeSets.map(({ target: { asset_id }, target }) => ({ location: asset_id!, name: referenceParts(project, target).name })),
            }
          : null
      }
      models={step.model_type ? models.filter((each) => each.type === step.model_type) : []}
      model={choice ?? (model ? { platform: model.platform, model_id: model.id } : null)}
      seedable={!!step.model_type && !!model?.supports_seed}
      seed={seedOf(project, status, step.model_type)}
      maxSeed={rules.max_seed}
      // The speaker is marked on the shot's keyframe in use, which poster is, or for a shot without one, its video.
      speakerPicture={marksSpeaker ? speakerPicture(project, statuses, posterStep?.name, picture, target) : undefined}
      foundSpeaker={foundSpeaker}
      crop={cropped?.match_shot ? cropInfo(project, rules, statuses, step.name, target, cropped.match_shot, numbering, foundCrop) : undefined}
      cropping={step.croppable ? { aspect: aspectOf(project.aspect_ratio), minWidth: rules.min_crop_width } : undefined}
      views={views}
      room={setParts && { location: target.asset_id!, parts: setParts }}
      byHand={byHand}
      accept={rules.upload_extensions[step.media] ?? []}
      maxUploadBytes={upload.maxBytes}
      uploadHint={upload.hint}
    />
  );
}
