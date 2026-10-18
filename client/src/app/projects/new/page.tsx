import type { Metadata } from "next";

import { listModels, listVoices } from "@/lib/api";
import { commonAspectRatios } from "@/lib/project-form";
import { getSessionToken, requireUser } from "@/lib/session";

import NewProjectForm from "./new-project-form";
import type { SpeechVoices } from "./voices";

export const metadata: Metadata = {
  title: "New project · Mythra",
};

export default async function NewProjectPage() {
  await requireUser();
  const token = (await getSessionToken())!;
  const [aspectRatios, speech] = await Promise.all([defaultModelAspectRatios(token), defaultSpeechVoices(token)]);
  return <NewProjectForm aspectRatios={aspectRatios} speech={speech} />;
}

/** New projects use the default models; the keyframe and video steps refuse a ratio their model can't make. */
async function defaultModelAspectRatios(token: string): Promise<string[]> {
  const [images, videos] = await Promise.all([listModels(token, "image"), listModels(token, "video")]);
  const ratiosOf = (models: typeof images) => models.find((model) => model.is_default)?.aspect_ratios ?? [];
  return commonAspectRatios(ratiosOf(images), ratiosOf(videos));
}

/** The voices of the default speech model, which new projects speak with; none when no default can run. */
async function defaultSpeechVoices(token: string): Promise<SpeechVoices> {
  const speech = (await listModels(token, "speech")).find((model) => model.is_default);
  if (!speech) return { platform: "", voices: [], canClone: false };
  const voices = await listVoices(token, speech.platform, speech.id);
  return { platform: speech.platform, voices, canClone: speech.supports_voice_cloning };
}
