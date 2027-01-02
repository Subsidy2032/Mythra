import type { OutputCosts, StepInfo, Take, TakeInput } from "@/lib/api";
import { formatCost } from "@/lib/costs";

const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const SOURCES: Record<Take["source"], string> = {
  generated: "Made by the model",
  edited: "Edited",
  uploaded: "Uploaded",
  track: "The project's track",
  changed: "Changed",
  cropped: "Cropped",
};

/**
 * What a take was made from, each take once, in order: a model can be given one in several ways, as a plate is given a
 * place's image for its look and for the signs cut out of it.
 */
export function inputsOnce(inputs: TakeInput[]): TakeInput[] {
  return inputs.filter(
    (each, index) => inputs.findIndex((other) => other.output === each.output && other.take === each.take) === index,
  );
}

/**
 * What a take cost: its recorded calls' cost, or why it isn't known; nothing for a take no model made (uploaded,
 * edited, a project's track).
 */
function costOf(take: Take, costs: OutputCosts): string | null {
  if (!take.model || (take.source !== "generated" && take.source !== "changed")) return null;
  const recorded = costs.takes.find((each) => each.take === take.number);
  if (!recorded) return "cost not recorded";
  return recorded.cost === null ? "price unknown" : formatCost(recorded.cost, costs.currency);
}

/**
 * Where a take came from: a changed take says which take it was changed from, and a cropped one which take it was cut
 * out of, its first input: one of the output's own (own, its output key), or of the keyframe of the shot it matches
 * (cropFrom: that shot, such as "Shot 20").
 */
function sourceOf(take: Take, own: string, cropFrom?: string): string {
  const input = take.inputs?.[0];
  if (take.source === "changed" && input) return `Changed from take ${input.take}`;
  if (take.source === "cropped" && input) {
    const of = input.output !== own && cropFrom ? ` of ${cropFrom}'s keyframe` : "";
    return `Cropped from take ${input.take}${of}`;
  }
  return SOURCES[take.source];
}

/**
 * How a take was made, in a line: where it came from (own and cropFrom as sourceOf has them), its model, its seed, when
 * it was made and what it cost, each where there is one.
 */
export function describeTake(take: Take, own: string, costs: OutputCosts, cropFrom?: string): string {
  const seed = take.seed !== null && `seed ${take.seed}`;
  const made = take.created_at && DATE.format(new Date(take.created_at));
  return [sourceOf(take, own, cropFrom), take.model, seed, made, costOf(take, costs)].filter(Boolean).join(" · ");
}

// How many takes are compared at once: as many as fit in a laptop's row and can still be told apart, which also keeps
// down how many clips load together.
export const MOST_COMPARED = 4;

/** Whether an output's takes can be compared: there's more than one, and they're pictures, clips or sounds. */
export function comparable(takes: Take[], media: StepInfo["media"]): boolean {
  return takes.length > 1 && ["image", "video", "audio"].includes(media);
}

/**
 * The takes compared at first, by number and in their order: all of them when they fit, or else the one in use, the one
 * looked at and the newest of the others.
 */
export function takesToCompare(takes: Take[], selected: number | null, looked: number | null): number[] {
  const numbers = takes.map((take) => take.number);
  const first = numbers.filter((number) => number === selected || number === looked);
  const newest = numbers.filter((number) => !first.includes(number)).reverse();
  const kept = [...first, ...newest].slice(0, MOST_COMPARED);
  return numbers.filter((number) => kept.includes(number));
}
