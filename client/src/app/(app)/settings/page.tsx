import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Section } from "@/components/section";

import { getDefaultModels, getLimits, getPlans, getPrices, listApiKeys, listModels, type PlanInfo } from "@/lib/api";
import { getDemo, getSessionToken, requireUser } from "@/lib/session";

import { ApiKeys } from "./api-keys";
import { DefaultModels } from "./default-models";
import { Limits } from "./limits";
import { Plans } from "./plans";
import { Prices } from "./prices";
import { SettingsLayout } from "./settings-layout";
import styles from "./settings.module.css";

export const metadata: Metadata = {
  title: "Settings · Mythra",
};

/** What applies to every project and to this deployment's accounts with providers; a public demo has none. */
export default async function SettingsPage() {
  await requireUser();
  if (await getDemo()) notFound();
  const token = (await getSessionToken())!;
  // Asked for at once but not waited for: reading a plan can call its provider, so the rest of the page comes first.
  const plans = getPlans(token);
  const [keys, defaults, models, prices, limits] = await Promise.all([
    listApiKeys(token),
    getDefaultModels(token),
    listModels(token),
    getPrices(token),
    getLimits(token),
  ]);
  return (
    <SettingsLayout>
      <ApiKeys keys={keys} />
      <DefaultModels defaults={defaults} models={models} />
      <Prices table={prices} plans={plans.catch((): PlanInfo[] => [])} />
      <Suspense
        fallback={
          <Section id="plans" icon="calendar" title="Plans">
            <p className={styles.hint}>Asking the providers for their plans…</p>
          </Section>
        }
      >
        <Plans plans={plans} currency={prices.currency} />
      </Suspense>
      <Limits table={limits} />
    </SettingsLayout>
  );
}
