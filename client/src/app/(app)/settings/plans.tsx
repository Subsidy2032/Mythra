import { Section } from "@/components/section";
import type { PlanInfo } from "@/lib/api";

import { CheckPlan } from "./check-plan";
import styles from "./settings.module.css";

const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
const NUMBER = new Intl.NumberFormat("en");

/**
 * The plans of platforms billed by a plan's allowance, or whose providers say which plan the account is on: what's
 * left and when it renews or ends, and what to know (it ended, little is left, its price isn't set). Its own section,
 * loaded after the rest of the page, since reading a provider's report can take a moment.
 */
export async function Plans({ plans: request, currency }: { plans: Promise<PlanInfo[]>; currency: string }) {
  const plans = await request;
  const money = new Intl.NumberFormat("en", { style: "currency", currency });
  return (
    <Section
      id="plans"
      icon="calendar"
      title="Plans"
      hint="What the providers billed by a plan's allowance report of it, read at most once an hour. A plan's price, its allowance and its last day are set under Prices."
    >
      {plans.length === 0 ? (
        <p className={styles.hint}>No platform is billed by a plan, and no provider reports one.</p>
      ) : (
        <div className={styles.cards}>
          {plans.map((plan) => (
            <div key={plan.platform} className={styles.card} role="group" aria-label={`${plan.provider}'s plan`}>
              <div className={styles.keyHeader}>
                <strong>{plan.provider}</strong>
                <span className={styles.modelMakes}>
                  {plan.billing === "allowance" ? "Billed by its plan's allowance" : "Billed per use"}
                  {plan.ends_on && `, until ${DATE.format(new Date(plan.ends_on))}`}
                </span>
              </div>
              {plan.reported && (
                <>
                  <p className={styles.keyState}>
                    {plan.provider} reports the {plan.reported.name} plan
                    {plan.price !== null && ` (${money.format(plan.price)})`}
                    {plan.reported.left !== null &&
                      `: ${NUMBER.format(Math.round(plan.reported.left))} of ${NUMBER.format(plan.reported.allowance)} left`}
                    {plan.reported.renews_at && `, renewing on ${DATE.format(new Date(plan.reported.renews_at))}`}
                    {plan.reported.ends_at && `, ending on ${DATE.format(new Date(plan.reported.ends_at))}`}.
                  </p>
                  {plan.reported.left !== null && plan.reported.allowance > 0 && (
                    <meter
                      className={styles.meter}
                      aria-label="Left of the allowance"
                      min={0}
                      max={plan.reported.allowance}
                      value={plan.reported.left}
                    />
                  )}
                </>
              )}
              {plan.report_error && <p className={styles.warning}>{plan.report_error}.</p>}
              {plan.warnings.map((warning) => (
                <p key={warning} className={styles.warning} role="alert">
                  {warning}
                </p>
              ))}
              {(plan.reported || plan.report_error) && <CheckPlan platform={plan.platform} />}
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}
