"use client";

import { Suspense, use, useState, type FormEvent, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import { Section } from "@/components/section";
import type { Billing, ModelPrices, PlanInfo, PlatformPrices, PriceTable } from "@/lib/api";
import { BILLING_LABELS, perUnit, rateUnit, sentRate, shownRate } from "@/lib/settings";

import { resetPlan, resetRates, savePlan, saveRates } from "./actions";
import styles from "./settings.module.css";
import { Unused } from "./unused";
import { useSave } from "./use-save";

const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium" });
const MONEY = (currency: string) => new Intl.NumberFormat("en", { style: "currency", currency });

/** Who set a value and when, or that it's the list's. */
export function sourceOf(own: unknown, updatedBy: string | null, updatedAt: string | null): string {
  if (!own) return "The list price";
  const by = updatedBy ? ` by ${updatedBy}` : "";
  const on = updatedAt ? ` on ${DATE.format(new Date(updatedAt))}` : "";
  return `This deployment's, set${by}${on}`;
}

/** The text of a number field: empty for none. */
const text = (value: number | null | undefined) => (value === null || value === undefined ? "" : String(value));
/** A number field's value: null when it's empty, NaN when it isn't a number. */
const number = (value: string) => (value.trim() === "" ? null : Number(value));

/**
 * What each platform's models cost: how it's billed (and for an allowance, the plan's price and what it allows), and
 * each model's rates. The list prices come with Mythra; what's set here is this deployment's, used from the next call
 * on. Calls already made keep what they cost. plans: the plans the providers report, which come later (reading them can
 * call the providers), to mark the one each account is on.
 */
export function Prices({ table, plans }: { table: PriceTable; plans: Promise<PlanInfo[]> }) {
  const free = table.platforms.filter((platform) => !platform.editable);
  return (
    <Section
      id="prices"
      icon="price"
      title="Prices"
      hint="What each provider charges this deployment: a negotiated rate, a price change, a resource pack. Calls are priced by it from then on; calls already made keep what they cost."
    >
      <Unused settings={table.unused.filter((each) => each.kind !== "limit")} />
      <div className={styles.cards}>
        {table.platforms
          .filter((platform) => platform.editable)
          .map((platform) => (
            <PlatformCard key={platform.platform} info={platform} currency={table.currency} plans={plans} />
          ))}
      </div>
      {free.length > 0 && (
        <p className={styles.hint}>
          {free.map((platform) => platform.provider).join(" and ")}: free, so there&apos;s nothing to set.
        </p>
      )}
    </Section>
  );
}

type PlanRow = { name: string; price: string };

/** What the provider reports of the platform's plan, once the plans have come; null until then or without one. */
function Reported({
  plans,
  platform,
  children,
}: {
  plans: Promise<PlanInfo[]>;
  platform: string;
  children: (plan: PlanInfo | null) => ReactNode;
}) {
  return children(use(plans).find((each) => each.platform === platform) ?? null);
}

function PlatformCard({ info, currency, plans }: { info: PlatformPrices; currency: string; plans: Promise<PlanInfo[]> }) {
  const { pending, error, save } = useSave();
  const plan = info.plan;
  const [billing, setBilling] = useState<Billing>(plan?.billing ?? "per_use");
  const [planPrice, setPlanPrice] = useState(text(plan?.plan_price));
  const [allowance, setAllowance] = useState(text(plan?.allowance));
  const [endsOn, setEndsOn] = useState(plan?.ends_on ?? "");
  // Cheapest first, as providers list their plans.
  const [rows, setRows] = useState<PlanRow[]>(
    Object.entries(plan?.plan_prices ?? {})
      .sort(([, a], [, b]) => a - b)
      .map(([name, price]) => ({ name, price: String(price) })),
  );
  const setRow = (index: number, change: Partial<PlanRow>) =>
    setRows(rows.map((each, at) => (at === index ? { ...each, ...change } : each)));
  const money = MONEY(currency);
  /** The plans by name, the one the provider reports the account is on marked, with what it says. */
  const planTable = (reported: PlanInfo | null) => {
    const current = reported?.reported?.name ?? null;
    return (
      <div className={styles.plans}>
        {current !== null && (
          <p className={styles.keyState} data-testid="account-plan">
            {info.provider} reports the account is on the <strong>{current}</strong> plan
            {reported?.price != null
              ? `, priced at ${money.format(reported.price)}.`
              : ", which has no price here: add it below."}
          </p>
        )}
        {rows.length > 0 && (
          <table className={styles.planTable}>
            <thead>
              <tr>
                <th scope="col">Plan</th>
                <th scope="col">Price ({currency})</th>
                <th scope="col">
                  <span className={styles.hidden}>The account&apos;s</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const mine = current !== null && row.name.trim() === current;
                return (
                  <tr key={index} className={mine ? styles.currentPlan : undefined}>
                    <td>
                      <input
                        aria-label={`Plan ${index + 1}'s name`}
                        value={row.name}
                        disabled={pending}
                        onChange={(event) => setRow(index, { name: event.target.value })}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={`${row.name || `Plan ${index + 1}`}'s price`}
                        inputMode="decimal"
                        value={row.price}
                        disabled={pending}
                        onChange={(event) => setRow(index, { price: event.target.value })}
                      />
                    </td>
                    <td>{mine && <span className={styles.badge}>The account&apos;s plan</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <button
          type="button"
          className={`${controls.secondary} ${styles.small}`}
          onClick={() => setRows([...rows, { name: "", price: "" }])}
        >
          Add a plan by name
        </button>
      </div>
    );
  };
  const [problem, setProblem] = useState<string | null>(null);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (billing !== "allowance") return save(() => savePlan(info.platform, { billing }));
    const price = number(planPrice);
    const allows = number(allowance);
    const prices = Object.fromEntries(
      rows.filter((row) => row.name.trim()).map((row) => [row.name.trim(), number(row.price)]),
    );
    if ([price, allows, ...Object.values(prices)].some((value) => Number.isNaN(value))) {
      return setProblem("Prices and the allowance are numbers.");
    }
    if (price === null && !Object.keys(prices).length) return setProblem("A plan needs its price.");
    setProblem(null);
    save(() =>
      savePlan(info.platform, {
        billing,
        ...(price !== null && { plan_price: price }),
        ...(allows !== null && { allowance: allows }),
        ...(Object.keys(prices).length && { plan_prices: prices as Record<string, number> }),
        ...(endsOn && { ends_on: endsOn }),
      }),
    );
  }
  return (
    <div className={`${styles.card} ${controls.fields}`} role="group" aria-label={info.provider}>
      <div className={styles.keyHeader}>
        <strong>{info.provider}</strong>
        <span className={styles.modelMakes} data-testid="plan-source">
          {sourceOf(info.own, info.updated_by, info.updated_at)}
        </span>
      </div>
      {info.problem && <p className={styles.warning}>What was set can&apos;t be used: {info.problem}</p>}
      <form className={styles.planForm} onSubmit={submit}>
        <label>
          Billing
          <select value={billing} disabled={pending} onChange={(event) => setBilling(event.target.value as Billing)}>
            {(["per_use", "allowance"] as const).map((each) => (
              <option key={each} value={each}>
                {BILLING_LABELS[each]}
              </option>
            ))}
          </select>
        </label>
        {billing === "allowance" && (
          <>
            <label>
              {rows.length ? `Other plans' price (${currency})` : `Plan price (${currency})`}
              <input inputMode="decimal" value={planPrice} onChange={(event) => setPlanPrice(event.target.value)} />
            </label>
            <label>
              Allowance (units)
              <input
                inputMode="decimal"
                value={allowance}
                placeholder="Read from the provider"
                onChange={(event) => setAllowance(event.target.value)}
              />
            </label>
            <label>
              Last day it can be used
              <input type="date" value={endsOn} onChange={(event) => setEndsOn(event.target.value)} />
            </label>
            <Suspense fallback={planTable(null)}>
              <Reported plans={plans} platform={info.platform}>
                {planTable}
              </Reported>
            </Suspense>
          </>
        )}
        <div className={styles.actions}>
          <button type="submit" className={controls.primary} disabled={pending}>
            Save billing
          </button>
          {info.own && (
            <button
              type="button"
              className={controls.secondary}
              disabled={pending}
              onClick={() => save(() => resetPlan(info.platform))}
            >
              Use the list&apos;s billing
            </button>
          )}
        </div>
      </form>
      {billing !== plan?.billing && (
        <p className={styles.hint}>
          Rates are kept for each billing: in dollars per use, in the plan&apos;s units by allowance. Set the models&apos;
          rates for the new billing after saving it.
        </p>
      )}
      {(problem || error) && (
        <p className={styles.error} role="alert">
          {problem || error}
        </p>
      )}
      {plan &&
        info.models.map((model) => (
          <ModelRates key={model.model_id} platform={info.platform} model={model} billing={plan.billing} currency={currency} />
        ))}
    </div>
  );
}

function ModelRates({
  platform,
  model,
  billing,
  currency,
}: {
  platform: string;
  model: ModelPrices;
  billing: Billing;
  currency: string;
}) {
  const { pending, error, save } = useSave();
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(model.meters.map((meter) => [meter.meter, meter.own === null ? "" : String(shownRate(meter.own, meter.per))])),
  );
  const [problem, setProblem] = useState<string | null>(null);
  const unit = rateUnit(billing, currency);
  function submit(event: FormEvent) {
    event.preventDefault();
    const rates: Record<string, number> = {};
    for (const meter of model.meters) {
      const value = number(values[meter.meter] ?? "");
      if (value === null) continue;
      if (Number.isNaN(value) || value < 0) return setProblem("A rate is a number, 0 or more.");
      rates[meter.meter] = sentRate(value, meter.per);
    }
    setProblem(null);
    save(() => saveRates(platform, model.model_id, billing, rates));
  }
  return (
    <form className={styles.rates} onSubmit={submit} role="group" aria-label={model.model_id}>
      <span className={styles.modelName}>{model.model_id}</span>
      {model.problem && <p className={styles.warning}>Its rates can&apos;t be used: {model.problem}</p>}
      {model.meters.map((meter) => (
        <label key={meter.meter} className={styles.rate}>
          <span>
            {unit} {perUnit(meter.label, meter.per)}
          </span>
          <input
            inputMode="decimal"
            value={values[meter.meter] ?? ""}
            placeholder={meter.file === null ? "Not set" : String(shownRate(meter.file, meter.per))}
            disabled={pending}
            onChange={(event) => setValues({ ...values, [meter.meter]: event.target.value })}
          />
          <span className={styles.modelMakes}>
            {meter.rate === null ? "Not priced" : `In use: ${shownRate(meter.rate, meter.per)}`}
          </span>
        </label>
      ))}
      <div className={styles.actions}>
        <button type="submit" className={controls.secondary} disabled={pending}>
          Save rates
        </button>
        {model.own_billings.length > 0 && (
          <button
            type="button"
            className={controls.secondary}
            disabled={pending}
            onClick={() => save(() => resetRates(platform, model.model_id))}
          >
            Use the list&apos;s rates
          </button>
        )}
      </div>
      {(problem || error) && (
        <p className={styles.error} role="alert">
          {problem || error}
        </p>
      )}
    </form>
  );
}
