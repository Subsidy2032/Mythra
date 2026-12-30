import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { NamesProvider } from "@/components/names";
import { NumberingProvider } from "@/components/numbering";
import { afterJobs } from "@/lib/after-jobs";
import {
  ApiError,
  getNumbering,
  getProject,
  getProjectWorkflow,
  getScript,
  getSlot,
  listModels,
  listUnofferedModels,
  type BibleEntry,
  type Script,
} from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

import { saveSceneScript } from "./actions";
import { ScriptForm, type BibleChoice } from "./script-form";

export const metadata: Metadata = {
  title: "Script · Mythra",
};

const choices = (entries: BibleEntry[]): BibleChoice[] =>
  entries.map(({ id, name, extra_images }) => ({ id, name, images: extra_images }));

/** The scene's script in a form, its shots one by one; a scene without one starts from an empty shot. */
export default async function ScriptPage({ params }: PageProps<"/projects/[id]/scenes/[n]/script">) {
  await requireUser();
  const { id, n } = await params;
  const scene = Number(n);
  if (!Number.isInteger(scene) || scene < 1) notFound();
  const token = (await getSessionToken())!;
  const [jobs, [project, workflow, script, slot, numbering, videoModels, unoffered]] = await afterJobs(token, id, () =>
    Promise.all([
      getProject(token, id),
      getProjectWorkflow(token, id),
      // 409 while the scene has no script.
      getScript(token, id, scene).catch((error): Script | null => {
        if (error instanceof ApiError && error.status === 409) return null;
        throw error;
      }),
      // The script's takes, for why writing it last failed (the slot's error), which a job saves before it ends.
      getSlot(token, id, { scene, step: "script" }),
      getNumbering(token, id),
      listModels(token, "video"),
      listUnofferedModels(token),
    ]),
  ).catch((error) => {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  });
  // The project's video model, or the default one when it chose none: what it takes says which stills reach it.
  // A default its client dropped still runs here, so it counts too.
  const choice = project.model_choices[workflow.picture];
  const video =
    [...videoModels, ...unoffered.filter((each) => each.type === "video")].find((each) =>
      choice ? each.platform === choice.platform && each.id === choice.model_id : each.is_default,
    ) ?? null;
  return (
    <NamesProvider names={workflow.names}>
      <NumberingProvider numbering={numbering} scene={scene}>
        <ScriptForm
          projectId={project.id}
          projectTitle={project.title}
          scene={scene}
          script={script}
          failure={slot.error}
          bible={{
            characters: choices(project.characters),
            locations: choices(project.locations),
            props: choices(project.props),
            tracks: project.tracks.map(({ id: trackId, name, kind }) => ({ id: trackId, name, kind })),
          }}
          stills={{ optionalKeyframes: workflow.optional_keyframes, video }}
          jobs={jobs}
          action={saveSceneScript.bind(null, project.id, scene)}
        />
      </NumberingProvider>
    </NamesProvider>
  );
}
