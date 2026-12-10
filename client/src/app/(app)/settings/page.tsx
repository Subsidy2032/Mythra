import type { Metadata } from "next";

import { getDefaultModels, listModels } from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

import { DefaultModels } from "./default-models";
import { SettingsLayout } from "./settings-layout";

export const metadata: Metadata = {
  title: "Settings · Mythra",
};

/** What applies to every project and to this deployment's accounts with providers. */
export default async function SettingsPage() {
  await requireUser();
  const token = (await getSessionToken())!;
  const [defaults, models] = await Promise.all([getDefaultModels(token), listModels(token)]);
  return (
    <SettingsLayout>
      <DefaultModels defaults={defaults} models={models} />
    </SettingsLayout>
  );
}
