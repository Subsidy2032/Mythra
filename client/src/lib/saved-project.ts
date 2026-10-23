import "server-only";

import { getAssetSlot, getProject, type BibleEntry, type Project, type ProjectRules } from "@/lib/api";
import { modelsByType, type EntryKind, type ModelChoices, type TrackKind } from "@/lib/project-form";

// A saved project as the edit form starts from it: its fields, and the URLs the browser loads its files from, through
// the client's /files route (src/app/files/[...path]/route.ts), since only the Next server can call the API.

/** A saved character, location or prop. image: its image's URL, null without one. */
export type SavedEntry = {
  id: string;
  name: string;
  description: string;
  mustMatch: boolean;
  image: string | null;
  extraImages: { id: string; label: string; image: string | null }[];
  // Characters: their voice by speech platform, and the recording one was cloned from, if any.
  voices: Record<string, string>;
  recording: string | null;
};

export type SavedTrack = {
  id: string;
  name: string;
  description: string;
  kind: TrackKind;
  owner: { kind: EntryKind; id: string } | null;
  seconds: number;
  audio: string;
};

export type SavedProject = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspectRatio: string;
  // By type, as the form chooses them.
  models: ModelChoices;
  narratorVoices: Record<string, string>;
  narratorRecording: string | null;
  characters: SavedEntry[];
  locations: SavedEntry[];
  props: SavedEntry[];
  tracks: SavedTrack[];
  documents: { id: string; name: string; text: string }[];
};

/** The URL the browser loads a project file from: its path under the API's /projects/{id}/. */
function fileUrl(projectId: string, ...path: string[]): string {
  return `/files/${[projectId, ...path].map(encodeURIComponent).join("/")}`;
}

/** The URL of a reference image's take in use, or null without one. The take's number keeps the URL to that file. */
async function imageUrl(token: string, projectId: string, kind: EntryKind, entryId: string, image?: string) {
  const { selected } = await getAssetSlot(token, projectId, kind, entryId, image);
  if (selected === null) return null;
  const query = new URLSearchParams({ take: String(selected), ...(image && { image }) });
  return `${fileUrl(projectId, "assets", kind, entryId, "file")}?${query}`;
}

async function savedEntries(token: string, project: Project, kind: EntryKind, entries: BibleEntry[]) {
  return Promise.all(
    entries.map(
      async (entry): Promise<SavedEntry> => ({
        id: entry.id,
        name: entry.name,
        description: entry.description,
        mustMatch: !!entry.must_match,
        image: await imageUrl(token, project.id, kind, entry.id),
        extraImages: await Promise.all(
          entry.extra_images.map(async ({ id, label }) => ({
            id,
            label,
            image: await imageUrl(token, project.id, kind, entry.id, id),
          })),
        ),
        voices: entry.voices ?? {},
        recording: entry.voice_sample ? fileUrl(project.id, "characters", entry.id, "voice-sample", "file") : null,
      }),
    ),
  );
}

/** The project as the edit form starts from it. */
export async function loadSavedProject(token: string, projectId: string, rules: ProjectRules): Promise<SavedProject> {
  const project = await getProject(token, projectId);
  const [characters, locations, props] = await Promise.all([
    savedEntries(token, project, "character", project.characters),
    savedEntries(token, project, "location", project.locations),
    savedEntries(token, project, "prop", project.props),
  ]);
  return {
    id: project.id,
    title: project.title,
    premise: project.premise,
    style: project.style,
    aspectRatio: project.aspect_ratio,
    models: modelsByType(project.model_choices, rules.model_steps),
    narratorVoices: project.narrator_voices,
    narratorRecording: project.narrator_voice_sample ? fileUrl(project.id, "narrator", "voice-sample", "file") : null,
    characters,
    locations,
    props,
    tracks: project.tracks.map(({ id, name, description, kind, owner, duration_seconds }) => ({
      ...{ id, name, description, kind, owner },
      seconds: Math.round(duration_seconds),
      audio: fileUrl(project.id, "tracks", id, "file"),
    })),
    documents: project.documents.map(({ id, name, text }) => ({ id, name, text })),
  };
}
