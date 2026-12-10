// What the settings page works out from the API's values: rates as shown (per a million tokens, say) and as sent (per
// one unit, as the API keeps them).

import type { Billing, ReportedPlan } from "@/lib/api";

/** A number without the float noise that scaling adds (0.000004 * 1e6 is 3.9999999999999996). */
function clean(value: number): number {
  return Number(value.toPrecision(12));
}

/** A rate per one unit, as shown per `per` units. */
export function shownRate(rate: number, per: number): number {
  return clean(rate * per);
}

/** A rate shown per `per` units, as the API takes it: per one unit. */
export function sentRate(shown: number, per: number): number {
  return clean(shown / per);
}

/** What a meter's rate is per: "per million input tokens", "per thousand characters", "per second". */
export function perUnit(label: string, per: number): string {
  if (per === 1_000_000) return `per million ${label}`;
  if (per === 1000) return `per thousand ${label}`;
  if (per === 1) return `per ${label.endsWith("s") ? label.slice(0, -1) : label}`;
  return `per ${per.toLocaleString("en")} ${label}`;
}

/** What a rate is counted in: dollars per use, the plan's units by allowance. */
export function rateUnit(billing: Billing, currency: string): string {
  return billing === "allowance" ? "Plan units" : currency === "USD" ? "$" : currency;
}

/** How a billing reads on the page. */
export const BILLING_LABELS: Record<Billing, string> = {
  per_use: "Per use",
  allowance: "By a plan's allowance",
  free: "Free (runs on this machine)",
  fake: "Free (placeholder media)",
};

const DAY = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
const COUNT = new Intl.NumberFormat("en");

/**
 * What the provider reports of a plan's terms (its units, and when it renews or ends), and which of them are used: an
 * empty Allowance or Last day takes the report's.
 */
export function reportedTerms(provider: string, plan: ReportedPlan, allowance: string, endsOn: string): string {
  const when = plan.ends_at
    ? `, until ${DAY.format(new Date(plan.ends_at))}`
    : plan.renews_at
      ? `, renewing on ${DAY.format(new Date(plan.renews_at))}`
      : "";
  const said = `${provider} reports ${COUNT.format(plan.allowance)} units${when}.`;
  const fromReport = [!allowance.trim() && "its units", plan.ends_at && !endsOn && "its last day"].filter(Boolean);
  const entered = [allowance.trim() && "the allowance", plan.ends_at && endsOn && "the last day"].filter(Boolean);
  return [
    said,
    fromReport.length
      ? `With nothing entered for ${fromReport.length > 1 ? "them" : "it"}, ${fromReport.join(" and ")} ${fromReport.length > 1 || fromReport[0] === "its units" ? "come" : "comes"} from the report.`
      : "",
    entered.length ? `${capitalize(entered.join(" and "))} entered here ${entered.length > 1 ? "are" : "is"} used instead.` : "",
  ]
    .filter(Boolean)
    .join(" ");
}

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
