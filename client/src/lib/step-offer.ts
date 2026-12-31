import type { OutputCost, Project, StepInfo, Target } from "@/lib/api";
import { aboutCost, runCost, totalNote } from "@/lib/costs";
import { outputPlace, type SceneLabels } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import { byReason, referenceName, stepRunTitle, type Cell, type StepProgress } from "@/lib/scene-board";
import { asSentence } from "@/lib/sentences";

// What a step's ▶ makes, and "Make the reference images" and "Make the sets" in the scene's header, with what's said of
// it before anything that costs is made. Which outputs those are is worked out in scene-board.ts (StepProgress,
// imagesToMake).

/**
 * What one press makes. outputs: each by its name, with what a take of it costs ("costs nothing" beside others that
 * do). each: whether each is a job of its own, as a reference image is, or one job makes them all. price: what they
 * come to, or "" for what costs nothing, which is made without asking; total: the same as a sentence. gaps: what the
 * price leaves out, or why it isn't known, in the API's words. model: the one that makes them ("platform/id"), or null
 * when they call none; mixed: only some of them call it. again: what's said of those made again in place of a take
 * there is. leaves: the others that aren't done, with why it leaves them out.
 */
export type Offer = {
  outputs: { key: string; name: string; step: string; target: Target; price: string }[];
  each: boolean;
  price: string;
  total: string;
  mixed: boolean;
  gaps: string[];
  model: string | null;
  again: string[];
  leaves: { outputs: string; reason: string }[];
};

/** What a step's ▶ offers, with the button's title (stepRunTitle). */
export type StepOffer = Offer & { title: string };

/** What an offer is told with: costs: the scene's outputs' costs by key. */
export type OfferContext = {
  labels: SceneLabels;
  project: Project;
  costs: Map<string, OutputCost>;
  currency: string;
};

/**
 * What a step's ▶ offers, or null when there's nothing for it to make and nothing its step refuses to make. With only
 * the latter it has no outputs, and its title says why. sceneName: what the project's workflow calls a scene.
 */
export function stepOffer(progress: StepProgress, context: OfferContext, sceneName: string): StepOffer | null {
  const { step, cells, runnable, refused } = progress;
  if (!runnable.length && !refused.length) return null;
  const offer = offerOf(step, cells, runnable, context);
  return { ...offer, title: stepRunTitle(progress, sceneName, offer.price) };
}

/** The offer to make some of a step's outputs (makes), of those it's asked about (cells). */
export function offerOf(
  step: StepInfo,
  cells: Cell[],
  makes: Cell[],
  { labels, project, costs, currency }: OfferContext,
): Offer {
  const nameOf = ({ status: { target } }: Cell) =>
    target.asset_kind ? referenceName(project, target) : outputPlace(labels, target) || step.label;
  const priced = (keys: string[]) => runCost(costs, keys);
  const outputs = makes.map((cell) => ({
    key: cell.key,
    name: nameOf(cell),
    step: cell.status.step,
    target: cell.status.target,
    price: aboutCost(priced([cell.key]), currency) || "costs nothing",
  }));
  const run = priced(makes.map(({ key }) => key));
  const price = aboutCost(run, currency);
  const models = makes.map(({ key }) => costs.get(key)?.model ?? null);
  const model = models.find((each) => each !== null) ?? null;
  const left = cells.filter((cell) => !makes.includes(cell) && cell.state !== "done" && cell.state !== "skipped");
  return {
    outputs,
    each: step.scope === "asset",
    price,
    total: totalNote(run, currency),
    gaps: [...new Set(makes.flatMap(({ key }) => costs.get(key)?.gap ?? []))].map(asSentence),
    model,
    mixed: model !== null && models.includes(null),
    again: againNotes(makes, nameOf),
    leaves: byReason(left.map((cell) => ({ output: nameOf(cell), reason: whyLeft(cell) }))),
  };
}

/** Why an output that isn't done is left out: a job has it, its step refuses it, or it waits. */
function whyLeft({ state, status }: Cell): string {
  if (state === "queued" || state === "making") return "Being made already, or queued to be";
  return status.refusal ?? status.needs ?? "What it's made from isn't done yet";
}

/**
 * What's said of the outputs that are made again in place of a take there is: those out of date, those that failed over
 * a take that isn't up to date either, and those that only failed at another take (SlotStatus.failed_again), whose take
 * in use can as well be kept.
 */
function againNotes(makes: Cell[], nameOf: (cell: Cell) => string): string[] {
  const over = makes.filter(({ status }) => status.selected !== null);
  const stale = over.filter(({ status }) => status.state === "stale").map(nameOf);
  const failed = over.filter(({ status }) => status.state === "failed" && !status.failed_again).map(nameOf);
  const fine = over.filter(({ status }) => status.failed_again).map(nameOf);
  const replaced = (names: string[]) =>
    `${names.length === 1 ? "The" : "Each"} new take is used once it's made, and the one there is now is kept.`;
  const madeAgain = (names: string[], [one, all, some, only]: [string, string, string, string]) => {
    if (!names.length) return [];
    if (names.length === 1) {
      return [`${makes.length === 1 ? one : `${names[0]} ${only}`}, so it's made again. ${replaced(names)}`];
    }
    return [`${names.length === makes.length ? all : `${andList(names)} ${some}`}, so they're made again. ${replaced(names)}`];
  };
  const several = fine.length > 1;
  return [
    ...madeAgain(stale, ["It's out of date", "They're all out of date", "are out of date", "is out of date"]),
    ...madeAgain(failed, ["It failed", "They all failed", "failed", "failed"]),
    ...(fine.length
      ? [
          `Only another take of ${makes.length === 1 ? "it" : andList(fine)} failed: ` +
            `${several ? "those in use are" : "the one in use is"} up to date. ${replaced(fine)} ` +
            `To keep ${several ? "those there are" : "the one there is"}, which costs nothing, ` +
            `press "Keep as it is" in ${several ? "their" : "its"} takes.`,
        ]
      : []),
  ];
}
