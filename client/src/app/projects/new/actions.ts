"use server";

import { redirect } from "next/navigation";

import { addBibleEntry, ApiError, createProject, deleteProject, suggest, uploadReferenceImage } from "@/lib/api";
import { InvalidImageError, toPng } from "@/lib/images";
import {
  ENTRY_LABELS,
  fromFormData,
  validateProject,
  type EntryInput,
  type EntryKind,
  type SuggestionRequest,
} from "@/lib/project-form";
import { getSessionToken } from "@/lib/session";

export type CreateProjectState = { error: string } | undefined;

/** A suggested text, or a suggested image as base64 PNG, or why there's none. */
export type SuggestState = { text: string } | { image: string } | { error: string };

/** Creates the project, then its characters and locations with their reference images, then goes home. */
export async function createNewProject(_state: CreateProjectState, formData: FormData): Promise<CreateProjectState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const input = fromFormData(formData);
  const invalid = validateProject(input);
  if (invalid) return { error: invalid };

  // Converted before anything is created, so a bad file doesn't leave a project behind.
  const entries: { kind: EntryKind; entry: EntryInput; png: Uint8Array | null }[] = [];
  for (const [kind, list] of [["character", input.characters], ["location", input.locations]] as const) {
    for (const entry of list) {
      try {
        entries.push({ kind, entry, png: entry.image ? await toPng(entry.image) : null });
      } catch (error) {
        if (!(error instanceof InvalidImageError)) throw error;
        return { error: `The image of ${ENTRY_LABELS[kind].one.toLowerCase()} "${entry.name}" can't be read` };
      }
    }
  }

  let projectId: string;
  try {
    const project = await createProject(token, {
      title: input.title.trim(),
      premise: input.premise.trim(),
      style: input.style.trim(),
      aspect_ratio: input.aspectRatio,
    });
    projectId = project.id;
  } catch (error) {
    return errorState(error);
  }

  try {
    for (const { kind, entry, png } of entries) {
      const added = await addBibleEntry(token, projectId, kind, {
        name: entry.name.trim(),
        description: entry.description.trim(),
      });
      if (png) await uploadReferenceImage(token, projectId, kind, added.id, png);
    }
  } catch (error) {
    // Nothing half-made is left behind: the form still has everything, to fix and send again.
    const removed = await deleteProject(token, projectId).then(
      () => true,
      () => false,
    );
    const state = errorState(error);
    if (removed) return state;
    return { error: `${state.error}. The project "${projectId}" was created but couldn't be removed.` };
  }
  redirect("/");
}

/** Asks the API to suggest one field of the form as it is. Images come back as PNG, like reference images. */
export async function suggestField(suggestion: SuggestionRequest): Promise<SuggestState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  let result;
  try {
    result = await suggest(token, suggestion);
  } catch (error) {
    if (!(error instanceof ApiError) || [400, 401, 403, 409, 422].includes(error.status)) return errorState(error);
    // A suggestion only fills in one field, so other failures are shown beside it rather than as an error page.
    // A 5xx is usually the model's provider failing, and asking again may work.
    if (error.status >= 500) return { error: "The model couldn't make a suggestion. Try again in a moment." };
    return { error: `Couldn't get a suggestion: ${error.message}` };
  }
  if (result.text !== null) return { text: result.text };
  try {
    const png = await toPng(new Blob([Buffer.from(result.image_base64 ?? "", "base64")]));
    return { image: Buffer.from(png).toString("base64") };
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return { error: "The suggested image can't be read" };
  }
}

/** The message to show for an API error; sends the user to log in again when their session ended. */
function errorState(error: unknown): { error: string } {
  if (error instanceof ApiError) {
    if (error.status === 401) redirect("/login");
    if (error.status === 403) redirect("/change-password");
    if (error.status === 400 || error.status === 409) return { error: error.message };
    if (error.status === 422) return { error: "The API refused the form's values. Check them and try again." };
  }
  throw error;
}
