import type { Metadata } from "next";

import { getDefaultModels, listApiKeys, listModels } from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

import { ApiKeys } from "./api-keys";
import { DefaultModels } from "./default-models";
import { SettingsLayout } from "./settings-layout";

export const metadata: Metadata = {
  title: "Settings · Mythra",
};

/** What applies to every project and to this deployment's accounts with providers. */
export default async function SettingsPage() {
  await requireUser();
  const token = (await getSessionToken())!;
  const [keys, defaults, models] = await Promise.all([listApiKeys(token), getDefaultModels(token), listModels(token)]);
  return (
    <SettingsLayout>
      <ApiKeys keys={keys} />
      <DefaultModels defaults={defaults} models={models} />
    </SettingsLayout>
  );
}
