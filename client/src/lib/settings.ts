// What the settings page works out from the API's values: rates as shown (per a million tokens, say) and as sent (per
// one unit, as the API keeps them).

import type { Billing } from "@/lib/api";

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
