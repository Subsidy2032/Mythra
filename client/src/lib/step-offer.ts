import type { OutputCost, Project, SlotStatus, StepInfo, Target } from "@/lib/api";
import { aboutCost, runCost, totalNote } from "@/lib/costs";
import { outputPlace, type SceneLabels } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import {
  byReason,
  locationOf,
  ofBible,
  placeName,
  referenceName,
  runMayMake,
  runSummary,
  setComesTo,
  stagedThere,
  stepRunTitle,
  type Board,
  type Cell,
  type StepProgress,
} from "@/lib/scene-board";
import { asSentence } from "@/lib/sentences";
import { plateStep } from "@/lib/workflow";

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
    ofBible(target)
      ? referenceName(project, target)
      : outputPlace(labels, target) || placeName(project, locationOf(target)) || step.label;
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
 * in use can as well be kept. After those, why the ones out of date are, and what making them again changes, for those
 * the API says it of.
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
  const noted = over.flatMap((cell) => {
    const note = changesNote(cell.status);
    return note ? [makes.length === 1 ? note : `${nameOf(cell)}: ${note}`] : [];
  });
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
    ...noted,
  ];
}

/**
 * What's said of a scene's stagings before the scene is run, a sentence or two for each place there's something to say
 * of, in the script's order, which is named where the scene has several: what the run changes of the staging, in the
 * API's words; that it may be staged again, where it doesn't fit a set that's being made; that it stays though its set
 * has changed, when the run draws plates in the new one; or, of a place the scene isn't staged at, that its shots are
 * drawn from the script, or that it's staged once the set that's being made for it is, when the run draws some. When
 * the run writes the script again first, only that all of it is staged anew. sceneName: what the project's workflow
 * calls a scene.
 */
export function stagingNotes(board: Board, project: Project, sceneName: string): string[] {
  const { stagings, script } = board;
  const made = runSummary(board).flatMap(({ keys }) => keys);
  const mayBe = runMayMake(board).flatMap(({ keys }) => keys);
  if (script && made.includes(script.key)) {
    const there = stagings.filter(({ key, status }) => status.selected && [...made, ...mayBe].includes(key));
    const stay = there.length === 1 ? "the staging there is now stays among its takes" : "the stagings there are now stay among their takes";
    return there.length ? [`Once the script is written, all of the ${sceneName} is staged anew from it; ${stay}.`] : [];
  }
  const pictures = board.shotSteps.find((step) => step.frame === "first")?.name ?? "";
  const plates = plateStep(board.shotSteps)?.name ?? "";
  return stagings.flatMap(({ key, status }) => {
    const location = locationOf(status.target);
    const rows = board.shots.filter(({ shot }) => shot?.location === location);
    const draws = (step: string) => rows.some(({ cells }) => cells[step]?.some((each) => [...made, ...mayBe].includes(each.key)));
    const at = stagings.length > 1 ? placeName(project, location) : null;
    if (!stagedThere(status)) {
      if (!status.message || !draws(pictures)) return [];
      if (!setComesTo(board, key)) return [asSentence(status.message)];
      return [`${placeName(project, location)} is staged once its set is made, and its shots are drawn in it.`];
    }
    if (!status.selected) return [];
    if (made.includes(key)) {
      const changes = changesNote(status) ?? "another take is made of it, and the one there is now is kept.";
      return [`Staging${at ? ` at ${at}` : ""}: ${changes}`];
    }
    if (mayBe.includes(key)) return [`What of the staging${at ? ` at ${at}` : ""} doesn't fit its set once that's made is staged again.`];
    return status.made_before.length > 0 && rows.some(({ cells }) => cells[plates]?.some((each) => made.includes(each.key)))
      ? [
          `${at ? `${at}'s` : "The"} set has changed since ${at ? `the ${sceneName} was staged there` : "this was staged"}. Everyone ` +
            "still fits, so the staging stays; look at its shots before their plates are drawn.",
        ]
      : [];
  });
}

/**
 * Why a take in use is out of date and what a run changes of it, in the API's words: "Shot 2 says something else now. A
 * run stages Shot 2 again and leaves the rest as it is." Null where it says neither, as for most outputs. Why one
 * failed isn't part of it.
 */
export function changesNote({ state, selected, message, run_changes }: SlotStatus): string | null {
  if (selected === null) return null;
  const why = state === "stale" && message ? asSentence(message) : null;
  return [why, run_changes].filter(Boolean).join(" ") || null;
}
