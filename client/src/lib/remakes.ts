import type { Editing, Job, OutputCost, RunRequest, SlotStatus, StepInfo, Target } from "@/lib/api";
import type { SceneLabels } from "@/lib/numbering";
import { boardOutputs, outputKey, type Board } from "@/lib/scene-board";

// Making a step's outputs again that another model made (SlotStatus.other_model): what the ↻ beside a step offers, and
// what's said of the outputs ticked before anything is made.

/**
 * One of the outputs offered: what it's called in its scene ("Shot 2, Effect 1"), the take in use that a new one is to
 * replace and the model that made it, and what a take costs with the step's model now (null when that isn't known).
 * edited: whether the take is a shot's clip that was edited by hand. behind: the steps of what it's made from that
 * another model made too and that can be made again the same way, by label in the steps' order.
 */
export type RemakeOutput = {
  key: string;
  name: string;
  shot: string;
  effect: string | null;
  take: number;
  madeBy: string;
  perTake: number | null;
  edited: boolean;
  behind: string[];
};

/**
 * A step's outputs that another model made and that can be made again now, with its model now (model). later: how many
 * more can be once what holds them back is done. madeFrom: the scene's outputs that are up to date and made from some
 * of the outputs offered, each with those (by key).
 */
export type RemakeOffer = {
  step: string;
  model: string;
  outputs: RemakeOutput[];
  later: number;
  madeFrom: { step: string; target: Target; from: string[] }[];
};

const perShot = (step: StepInfo) => step.scope === "shot" || step.scope === "effect";

/**
 * What the ↻ beside a step offers to make again, in the script's order; null for nothing. Only a step with an output
 * for each shot or sound effect has one: what a scene has one of is made again from its takes. An output a job has isn't
 * offered, and one that isn't ready, or is made from something that needs work, is only counted (later): made now, it
 * would be made, and paid for, again after that. costs: the scene's outputs' costs by key. picture: the step whose takes
 * the editor's changes belong to.
 */
export function remakeOffer(
  board: Board,
  step: StepInfo,
  { labels, costs, editing, picture }: {
    labels: SceneLabels;
    costs: Map<string, OutputCost>;
    editing: Editing;
    picture: string;
  },
): RemakeOffer | null {
  if (!perShot(step)) return null;
  const others = board.shots
    .flatMap((row) => row.cells[step.name] ?? [])
    .filter(({ state, status }) => state === "done" && status.other_model);
  const now = others.filter(({ status }) => status.ready && !status.remade_after.length);
  if (!now.length) return null;
  const labelsOf = (status: SlotStatus) =>
    board.shotSteps
      .filter((each) => each.name !== step.name && status.made_from_other_model.some((source) => source.step === each.name))
      .map(({ label }) => label);
  const outputs = now.map(({ key, status }): RemakeOutput => {
    const { shot, effect } = status.target;
    const take = status.selected!;
    return {
      key,
      name: [labels.shot(shot!), effect && labels.effect(effect)].filter(Boolean).join(", "),
      shot: shot!,
      effect,
      take,
      madeBy: status.other_model!.made_by,
      perTake: costs.get(key)?.per_take ?? null,
      edited: step.name === picture && !!editing.shots[shot!]?.[take],
      behind: labelsOf(status),
    };
  });
  const offered = new Set(outputs.map(({ key }) => key));
  const madeFrom = boardOutputs(board)
    .filter(({ status }) => status.state === "done")
    .map(({ status }) => ({
      step: status.step,
      target: status.target,
      from: status.made_from_other_model.map(outputKey).filter((key) => offered.has(key)),
    }))
    .filter(({ from }) => from.length > 0);
  return { step: step.name, model: now[0].status.other_model!.now, outputs, later: others.length - now.length, madeFrom };
}

/** What new takes of the outputs chosen (by key) can put out of date: what's made from them, but for themselves. */
export function putOutOfDate(offer: RemakeOffer, chosen: string[]): { step: string; target: Target }[] {
  return offer.madeFrom
    .filter((each) => !chosen.includes(outputKey(each)) && each.from.some((key) => chosen.includes(key)))
    .map(({ step, target }) => ({ step, target }));
}

/**
 * The steps, by label, whose outputs behind the ones chosen another model made too: made again after these, they'd put
 * them out of date, so they come first.
 */
export function madeFirst(offer: RemakeOffer, chosen: string[]): string[] {
  return [...new Set(offer.outputs.filter(({ key }) => chosen.includes(key)).flatMap(({ behind }) => behind))];
}

/** The request that makes the outputs chosen again, as they were offered: each by its take, with the model shown. */
export function remakeRequest(offer: RemakeOffer, chosen: string[]): RunRequest {
  const outputs = offer.outputs
    .filter(({ key }) => chosen.includes(key))
    .map(({ shot, effect, take }) => ({ shot, effect, take }));
  return { action: "redo", step: offer.step, remake: { model: offer.model, outputs } };
}

/**
 * Whether a run of the whole scene goes on, or waits to: it makes what new takes put out of date, and pays for it,
 * without having said so. One asked to stop starts nothing more. jobs: the project's that haven't finished.
 */
export const sceneRunGoesOn = (jobs: Job[], scene: number): boolean =>
  jobs.some((job) => job.kind === "run_all" && job.scene === scene && !job.cancel_requested);
