"use server";

import { redirect } from "next/navigation";

import { act, errorState, type SaveState } from "@/lib/action-errors";
import {
  deleteApiKey,
  resetLimit,
  resetModelRates,
  resetPlatformPrices,
  checkPlan,
  setApiKey,
  setDefaultModel,
  setLimit,
  setModelRates,
  setPlatformPrices,
  testApiKey,
  type ApiModelChoice,
  type Billing,
  type KeyTest,
  type LimitFields,
  type PlanEntry,
} from "@/lib/api";
import type { ModelType } from "@/lib/project-form";
import { getSessionToken } from "@/lib/session";

/** What saving or testing a key returns: why it failed, or what the provider said of the key; nothing otherwise. */
export type KeyState = { error: string } | { test: KeyTest } | undefined;

// What the settings page saves. Each returns why it failed, if it did; the page refreshes after.

/** Makes model the one new projects take for its type. */
export async function chooseDefaultModel(type: ModelType, model: ApiModelChoice): Promise<SaveState> {
  return act((token) => setDefaultModel(token, type, model));
}

/**
 * Saves a platform's API key, then (test) asks its provider whether it takes it. A key the provider refuses stays
 * saved: the person sees why, and can enter it again.
 */
export async function saveApiKey(platform: string, key: string, test: boolean): Promise<KeyState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    await setApiKey(token, platform, key);
    return test ? { test: await testApiKey(token, platform) } : undefined;
  } catch (error) {
    return errorState(error);
  }
}

/** Asks a platform's provider whether it takes the saved key. */
export async function checkApiKey(platform: string): Promise<KeyState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return { test: await testApiKey(token, platform) };
  } catch (error) {
    return errorState(error);
  }
}

/** Removes a platform's API key; its models can't run until another is set. */
export async function removeApiKey(platform: string): Promise<SaveState> {
  return act((token) => deleteApiKey(token, platform));
}

/** Sets a platform's billing and plan, over the list's. */
export async function savePlan(platform: string, plan: Partial<PlanEntry>): Promise<SaveState> {
  return act((token) => setPlatformPrices(token, platform, plan));
}

/** Goes back to the list's billing and plan. */
export async function resetPlan(platform: string): Promise<SaveState> {
  return act((token) => resetPlatformPrices(token, platform));
}

/** Sets a model's rates for the billing in use, per one unit; none go back to the list's. */
export async function saveRates(
  platform: string,
  modelId: string,
  billing: Billing,
  rates: Record<string, number>,
): Promise<SaveState> {
  return act((token) => setModelRates(token, platform, modelId, billing, rates));
}

/** Sets the rates of each model given, for the billing in use, one after another; stops at the first refused. */
export async function saveAllRates(
  platform: string,
  billing: Billing,
  byModel: Record<string, Record<string, number>>,
): Promise<SaveState> {
  return act(async (token) => {
    for (const [modelId, rates] of Object.entries(byModel)) await setModelRates(token, platform, modelId, billing, rates);
  });
}

/** Goes back to the list's rates for a model. */
export async function resetRates(platform: string, modelId: string): Promise<SaveState> {
  return act((token) => resetModelRates(token, platform, modelId));
}

/** Sets a group's or a model's limit, over the list's; none set goes back to it. */
export async function saveLimit(name: string, fields: Partial<LimitFields>): Promise<SaveState> {
  return act((token) => (Object.keys(fields).length ? setLimit(token, name, fields) : resetLimit(token, name)));
}

/** Goes back to the list's limit. */
export async function clearLimit(name: string): Promise<SaveState> {
  return act((token) => resetLimit(token, name));
}

/** Forgets a setting that can't be used now, by its kind and name, so the list's is used without a warning. */
export async function forgetSetting(kind: string, name: string): Promise<SaveState> {
  return act((token) => {
    if (kind === "limit") return resetLimit(token, name);
    if (kind === "platform_price") return resetPlatformPrices(token, name);
    const [platform, ...id] = name.split("/");
    return resetModelRates(token, platform, id.join("/"));
  });
}

/** Asks a platform's provider for its plan again. */
export async function askForPlan(platform: string): Promise<SaveState> {
  return act((token) => checkPlan(token, platform));
}
