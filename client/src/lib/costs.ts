import type { Costs, OutputCost, SceneCosts, Spent, StepInfo } from "@/lib/api";
import { outputKey } from "@/lib/scene-board";

/** An amount in the response's currency, to the cent; below a cent but more than nothing, "<$0.01". */
export function formatCost(amount: number, currency: string): string {
  const format = new Intl.NumberFormat("en-US", { style: "currency", currency, minimumFractionDigits: 2 });
  return amount > 0 && amount < 0.005 ? `<${format.format(0.01)}` : format.format(amount);
}

/** What's been spent, with what it leaves out: calls without a price, and takes made before costs were recorded. */
export function describeSpent(spent: Spent, currency: string): string {
  const unknown = [
    spent.unpriced && `${spent.unpriced} ${spent.unpriced === 1 ? "call" : "calls"} without a price`,
    spent.unrecorded && `${spent.unrecorded} earlier ${spent.unrecorded === 1 ? "take" : "takes"} not recorded`,
  ].filter(Boolean);
  return [formatCost(spent.cost, currency), ...unknown].join(" + ");
}

/** What something is expected to cost in all: "at least" when some of it isn't known. */
export function describeExpected(costs: Costs, currency: string): string {
  return `${costs.complete ? "about" : "at least"} ${formatCost(costs.expected, currency)}`;
}

/**
 * What something has cost and will have cost once it's made, as "$4.21 spent · about $11.50 when done". Finished, just
 * what it cost, with takes made before costs were recorded at what a take costs now.
 */
export function describeCosts(costs: Costs, currency: string): string {
  const { spent } = costs;
  if (!costs.finished) return `${describeSpent(spent, currency)} spent · ${describeExpected(costs, currency)} when done`;
  if (!spent.unrecorded) return `${describeSpent(spent, currency)} spent`;
  const earlier = `${spent.unrecorded} earlier ${spent.unrecorded === 1 ? "take" : "takes"} at today's prices`;
  return `${describeExpected(costs, currency)} spent, counting ${earlier}`;
}

/** A scene's outputs' costs by output key (see outputKey). */
export function costsByOutput(costs: SceneCosts): Map<string, OutputCost> {
  return new Map(costs.outputs.map((output) => [outputKey(output), output]));
}

/**
 * What a run that makes one take of each of these outputs (by key) costs, as far as that's known, and how many of them
 * have a cost that isn't, or only in part (OutputCost.gap).
 */
export function runCost(outputs: Map<string, OutputCost>, keys: string[]): { cost: number; unknown: number } {
  let cost = 0;
  let unknown = 0;
  for (const key of keys) {
    const output = outputs.get(key);
    // A price that leaves something out, such as how long a model's reply will be, is only part of what it costs.
    if (output?.per_take == null || output.gap !== null) unknown += 1;
    cost += output?.per_take ?? 0;
  }
  return { cost, unknown };
}

/**
 * What a run costs (see runCost), as "about $2.40": "at least" when some of it isn't known, "cost not known" when no
 * amount is, and "" for what's made without a model, which costs nothing. upTo: for one that need not make all of it, so
 * it's "up to about" that, and what isn't known is said beside it: it makes the sum neither the least nor the most.
 */
export function aboutCost({ cost, unknown }: { cost: number; unknown: number }, currency: string, upTo = false): string {
  if (!cost) return unknown ? "cost not known" : "";
  const amount = formatCost(cost, currency);
  if (upTo) return `up to about ${amount}${unknown ? ", plus what isn't known" : ""}`;
  return `${unknown ? "at least" : "about"} ${amount}`;
}

/**
 * What's said beside a button that starts one thing at once, such as "Writing it costs about $0.02." (what: "writing
 * it"); "" for what costs nothing. cost: null when it isn't known; gap: what it leaves out, if anything.
 */
export function startNote(what: string, { cost, gap }: { cost: number | null; gap: string | null }, currency: string): string {
  const run = { cost: cost ?? 0, unknown: cost === null || gap !== null ? 1 : 0 };
  if (run.unknown && !run.cost) return `What ${what} costs isn't known.`;
  const price = aboutCost(run, currency);
  return price && `${what[0].toUpperCase()}${what.slice(1)} costs ${price}.`;
}

/** What a question says that the outputs it lists come to (see runCost); "" for what costs nothing. */
export function totalNote(run: { cost: number; unknown: number }, currency: string): string {
  if (run.unknown && !run.cost) return "What that costs isn't known.";
  const price = aboutCost(run, currency);
  return price && `That's ${price}, at one take of each.`;
}

/** The same of what a run may go on to make, after what it makes for certain, if that costs something too (more). */
export function mayNote(run: { cost: number; unknown: number }, currency: string, more: boolean): string {
  if (run.unknown && !run.cost) return "What those cost isn't known.";
  const price = aboutCost(run, currency);
  return price && `That's ${price}${more ? " more" : ""}, if it makes all of them.`;
}

/** How the expected costs were worked out: from how many takes the user usually makes of each step's outputs. */
export function habitsNote(takesPerOutput: Record<string, number>, steps: StepInfo[]): string {
  const known = steps.filter((step) => step.name in takesPerOutput);
  if (!known.length) return "Expected as one take of each output, until you've made some.";
  const usual = known.map((step) => `${step.label.toLowerCase()} ${takesPerOutput[step.name].toFixed(1)}`).join(", ");
  return `Expected from how many takes you usually make of each: ${usual}; one for the rest.`;
}
