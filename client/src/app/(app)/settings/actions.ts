"use server";

import { redirect } from "next/navigation";

import { act, errorState, type SaveState } from "@/lib/action-errors";
import { deleteApiKey, setApiKey, setDefaultModel, testApiKey, type ApiModelChoice, type KeyTest } from "@/lib/api";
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
