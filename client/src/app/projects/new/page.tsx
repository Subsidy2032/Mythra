import type { Metadata } from "next";

import { listModels } from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

import NewProjectForm from "./new-project-form";

export const metadata: Metadata = {
  title: "New project · Mythra",
};

export default async function NewProjectPage() {
  await requireUser();
  // Only models that can run: their platform has a client for their type. Voices are listed by the fields that ask.
  const models = await listModels((await getSessionToken())!);
  return <NewProjectForm models={models} />;
}
