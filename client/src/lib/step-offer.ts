import type { OutputCost, Project, StepInfo, Target } from "@/lib/api";
import { priceOf, runCost, totalNote } from "@/lib/costs";
import { outputPlace, type SceneLabels } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import { byReason, referenceName, stepRun, stepRunTitle, type Cell, type StepProgress } from "@/lib/scene-board";
import { asSentence } from "@/lib/sentences";

// What a step's ▶ makes, and "Make the reference images" and "Make the sets" in the scene's header, with what's said of
// it before anything that costs is made. Which outputs those are is worked out in scene-board.ts (stepRun, imagesToMake).

/**
 * What one press makes. outputs: each by its name, with what a take of it costs ("costs nothing" beside others that
 * do). whole: whether as one run of their step, or a job each (stepRun). price: what they come to, or "" for what
 * costs nothing, which is made without asking; total: the same as a sentence. mixed: some of them cost nothing and
 * some do. gaps: what the price leaves out, or why it isn't known, in the API's words. model: the one their step calls
 * now ("platform/id"), or null. again: what's said of those that are out of date, or "". leaves: the others that
 * aren't done, with why it leaves them out.
 */
export type Offer = {
  outputs: { key: string; name: string; step: string; target: Target; price: string }[];
  whole: boolean;
  price: string;
  total: string;
  mixed: boolean;
  gaps: string[];
  model: string | null;
  again: string;
  leaves: { outputs: string; reason: string }[];
};

/** What a step's ▶ offers, with the button's title (stepRunTitle). */
export type StepOffer = Offer & { title: string };

/** What an offer is told with: costs: the scene's outputs' costs by key. model: the one the step calls now. */
export type OfferContext = {
  labels: SceneLabels;
  project: Project;
  costs: Map<string, OutputCost>;
  currency: string;
  model: string | null;
};

/**
 * What a step's ▶ offers, or null when there's nothing for it to make and nothing its step refuses to make. With only
 * the latter it has no outputs, and its title says why. sceneName: what the project's workflow calls a scene.
 */
export function stepOffer(progress: StepProgress, context: OfferContext, sceneName: string): StepOffer | null {
  const { step, cells, refused } = progress;
  const { makes, whole } = stepRun(progress);
  if (!makes.length && !refused.length) return null;
  const offer = offerOf(step, cells, makes, whole, context);
  return { ...offer, title: stepRunTitle(progress, sceneName, offer.price) };
}

/** The offer to make some of a step's outputs (makes), of those it's asked about (cells). whole: see Offer. */
export function offerOf(
  step: StepInfo,
  cells: Cell[],
  makes: Cell[],
  whole: boolean,
  { labels, project, costs, currency, model }: OfferContext,
): Offer {
  const nameOf = ({ status: { target } }: Cell) =>
    target.asset_kind ? referenceName(project, target) : outputPlace(labels, target) || step.label;
  const priced = (keys: string[]) => runCost(costs, keys);
  const outputs = makes.map((cell) => ({
    key: cell.key,
    name: nameOf(cell),
    step: cell.status.step,
    target: cell.status.target,
    price: priceOf(priced([cell.key]), currency) || "costs nothing",
  }));
  const run = priced(makes.map(({ key }) => key));
  const price = priceOf(run, currency);
  const left = cells.filter((cell) => !makes.includes(cell) && cell.state !== "done" && cell.state !== "skipped");
  return {
    outputs,
    whole,
    price,
    total: totalNote(run, currency),
    mixed: price !== "" && makes.some(({ key }) => !priceOf(priced([key]), currency)),
    gaps: [...new Set(makes.flatMap(({ key }) => costs.get(key)?.gap ?? []))].map(asSentence),
    model,
    again: againNote(makes.filter(({ status }) => status.state === "stale").map(nameOf), makes.length),
    leaves: byReason(left.map((cell) => ({ output: nameOf(cell), reason: whyLeft(cell) }))),
  };
}

/**
 * Whether what was asked about can still be made as one run of its step, given what the button offers by now (null for
 * nothing): that run takes in every output of the step that needs work, and one that a job has if its try fails
 * (stepRun in scene-board.ts), so not once there may be any that the question didn't list.
 */
export function stillWhole(asked: Offer, now: Offer | null): boolean {
  const listed = new Set(asked.outputs.map(({ key }) => key));
  return asked.whole && now !== null && now.whole && now.outputs.every(({ key }) => listed.has(key));
}

/** Why an output that isn't done is left out: a job has it, its step refuses it, or it waits. */
function whyLeft({ state, status }: Cell): string {
  if (state === "queued" || state === "making") return "Being made already, or queued to be";
  return status.refusal ?? status.needs ?? "What it's made from isn't done yet";
}

/** That what's out of date (stale: by name, of so many outputs) is made again, and what becomes of its takes. */
function againNote(stale: string[], outputs: number): string {
  if (!stale.length) return "";
  if (stale.length === 1) {
    const what = outputs === 1 ? "It's" : `${stale[0]} is`;
    return `${what} out of date, so it's made again. The new take is used once it's made, and the one there is now is kept.`;
  }
  const what = stale.length === outputs ? "They're all" : `${andList(stale)} are`;
  return `${what} out of date, so they're made again. Each new take is used once it's made, and the one there is now is kept.`;
}
