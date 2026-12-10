"use server";

import { act, type SaveState } from "@/lib/action-errors";
import { setDefaultModel, type ApiModelChoice } from "@/lib/api";
import type { ModelType } from "@/lib/project-form";

// What the settings page saves. Each returns why it failed, if it did; the page refreshes after.

/** Makes model the one new projects take for its type. */
export async function chooseDefaultModel(type: ModelType, model: ApiModelChoice): Promise<SaveState> {
  return act((token) => setDefaultModel(token, type, model));
}
