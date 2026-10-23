import "server-only";

import { getAssetSlot, getSlot, listModels, type Job, type Project, type ProjectRules, type SlotStatus } from "@/lib/api";
import { referenceUrl, takeUrl } from "@/lib/files";
import { cellState, idLabel, needsWork, outputKey, parseOutputKey, slotOf } from "@/lib/scene-board";

import { TakeDrawer } from "./take-drawer";

/** What the drawer calls an output: a reference image by its entry (and image), a shot's by the shot, or the scene. */
function titleOf(project: Project, status: SlotStatus): string {
  const { scene, shot, effect, asset_kind, asset_id, image } = status.target;
  if (asset_kind) {
    const entry = { character: project.characters, location: project.locations, prop: project.props }[asset_kind].find(
      (each) => each.id === asset_id,
    );
    const extra = image && entry?.extra_images.find((each) => each.id === image);
    return [entry?.name ?? asset_id, extra ? extra.label : image ? image : "Main image"].join(" · ");
  }
  if (shot) return [idLabel(shot), effect && idLabel(effect)].filter(Boolean).join(" · ");
  return `Scene ${scene}`;
}

/**
 * The take drawer of the output the page's ?output= names (see outputKey), among the outputs the page shows
 * (statuses); nothing if it names none of them, or one that isn't needed. scene: the page's scene, null on the project's page. closeHref: the
 * page without the drawer.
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
}: {
  token: string;
  project: Project;
  rules: ProjectRules;
  statuses: SlotStatus[];
  jobs: Job[];
  output: string | undefined;
  scene: number | null;
  closeHref: string;
}) {
  const parsed = output ? parseOutputKey(output, rules.steps, scene) : null;
  const status = parsed && statuses.find((each) => outputKey(each) === output);
  // What isn't needed has nothing to show or do.
  if (!parsed || !status || status.state === "skipped") return null;
  const { step, target } = parsed;
  const [slot, models] = await Promise.all([
    target.asset_kind
      ? getAssetSlot(token, project.id, target.asset_kind, target.asset_id!, target.image ?? undefined)
      : getSlot(token, project.id, slotOf(step.name, target)),
    listModels(token),
  ]);
  const urlOf = (take: number) =>
    target.asset_kind
      ? referenceUrl(project.id, target.asset_kind, target.asset_id!, take, target.image)
      : takeUrl(project.id, slotOf(step.name, target), take);
  const urls = step.media === "script" ? {} : Object.fromEntries(slot.takes.map(({ number }) => [number, urlOf(number)]));
  // A video is shown by its shot's image (the keyframe) until it plays.
  const posterStep = rules.steps.find((each) => each.scope === "shot" && each.media === "image");
  const poster = statuses.find(
    (each) => each.step === posterStep?.name && target.shot && each.target.shot === target.shot && each.selected,
  );
  // The step's model, or its type's default when the project chose none.
  const choice = project.model_choices[step.name];
  const model = models.find((each) =>
    choice ? each.platform === choice.platform && each.id === choice.model_id : each.type === step.model_type && each.is_default,
  );
  const mustMatch = target.asset_kind === "prop" && project.props.some((prop) => prop.id === target.asset_id && prop.must_match);
  return (
    <TakeDrawer
      // Another output's takes start afresh.
      key={output}
      projectId={project.id}
      output={{ step: step.name, target }}
      step={step}
      title={titleOf(project, status)}
      state={cellState(status, jobs)}
      message={status.message}
      needed={needsWork(status.state)}
      ready={status.ready}
      slot={slot}
      urls={urls}
      poster={poster ? takeUrl(project.id, slotOf(poster.step, poster.target), poster.selected) : null}
      closeHref={closeHref}
      busy={jobs.some((job) => job.status === "running")}
      generates={!mustMatch}
      seedable={!!step.model_type && !!model?.supports_seed}
      maxSeed={rules.max_seed}
    />
  );
}
