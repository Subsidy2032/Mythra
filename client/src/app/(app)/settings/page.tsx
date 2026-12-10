import type { Metadata } from "next";
import { Suspense } from "react";

import { Section } from "@/components/section";

import { getDefaultModels, getLimits, getPrices, listApiKeys, listModels } from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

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

/** What applies to every project and to this deployment's accounts with providers. */
export default async function SettingsPage() {
  await requireUser();
  const token = (await getSessionToken())!;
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
      <Prices table={prices} />
      <Suspense
        fallback={
          <Section id="plans" icon="calendar" title="Plans">
            <p className={styles.hint}>Asking the providers for their plans…</p>
          </Section>
        }
      >
        <Plans />
      </Suspense>
      <Limits table={limits} />
    </SettingsLayout>
  );
}
