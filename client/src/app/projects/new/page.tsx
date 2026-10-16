import type { Metadata } from "next";

import { listModels } from "@/lib/api";
import { commonAspectRatios } from "@/lib/project-form";
import { getSessionToken, requireUser } from "@/lib/session";

import NewProjectForm from "./new-project-form";

export const metadata: Metadata = {
  title: "New project · Mythra",
};

export default async function NewProjectPage() {
  await requireUser();
  const aspectRatios = await defaultModelAspectRatios((await getSessionToken())!);
  return <NewProjectForm aspectRatios={aspectRatios} />;
}

/** New projects use the default models; the keyframe and video steps refuse a ratio their model can't make. */
async function defaultModelAspectRatios(token: string): Promise<string[]> {
  const [images, videos] = await Promise.all([listModels(token, "image"), listModels(token, "video")]);
  const ratiosOf = (models: typeof images) => models.find((model) => model.is_default)?.aspect_ratios ?? [];
  return commonAspectRatios(ratiosOf(images), ratiosOf(videos));
}
