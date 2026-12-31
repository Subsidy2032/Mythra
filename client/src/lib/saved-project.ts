import "server-only";

import {
  getAssetSlot,
  getProject,
  getScriptUses,
  type ApiModelChoice,
  type BibleEntry,
  type Project,
  type ScriptUse,
} from "@/lib/api";
import { fileUrl, referenceUrl } from "@/lib/files";
import type { EntryKind, Seeds, TrackKind } from "@/lib/project-form";

// A saved project as the edit form starts from it: its fields, and the URLs the browser loads its files from (see
// src/lib/files.ts). What scenes' scripts use has the scenes, since removing it puts their scripts out of date.

/**
 * The scenes whose scripts use something, in order: the project's, and those in its trash, which can be restored. None
 * of either for what no script uses.
 */
export type UsedBy = { scenes: number[]; trashed: number[] };

/** A saved character, location or prop. image: its image's URL, null without one. */
export type SavedEntry = {
  id: string;
  name: string;
  description: string;
  mustMatch: boolean;
  // Its reference images' seed, or null for the image model's.
  seed: number | null;
  image: string | null;
  extraImages: { id: string; label: string; description: string; image: string | null; usedBy: UsedBy }[];
  usedBy: UsedBy;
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
  usedBy: UsedBy;
};

export type SavedProject = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspectRatio: string;
  loudness: string;
  // By step, for those with one saved; the form chooses them by type.
  modelChoices: Record<string, ApiModelChoice>;
  seeds: Seeds;
  // The workflow it runs, and the option it picked for each choice.
  workflow: string;
  workflowChoices: Record<string, string>;
  narratorVoices: Record<string, string>;
  narratorRecording: string | null;
  characters: SavedEntry[];
  locations: SavedEntry[];
  props: SavedEntry[];
  tracks: SavedTrack[];
  documents: { id: string; name: string; text: string }[];
  rules: string[];
};

/** The URL of a reference image's take in use, or null without one. */
async function imageUrl(token: string, projectId: string, kind: EntryKind, entryId: string, image?: string) {
  const { selected } = await getAssetSlot(token, projectId, kind, entryId, image);
  return selected === null ? null : referenceUrl(projectId, kind, entryId, selected, image);
}

/** The scenes whose scripts use one thing: an entry (anything of it, its extra images too), an image, or a track. */
function usedBy(uses: ScriptUse[], kind: ScriptUse["kind"], id: string, image?: string): UsedBy {
  const found = uses.filter((use) => use.kind === kind && use.id === id && (image === undefined || use.image === image));
  const inOrder = (scenes: number[]) => [...new Set(scenes)].sort((a, b) => a - b);
  return {
    scenes: inOrder(found.flatMap((use) => use.scenes)),
    trashed: inOrder(found.flatMap((use) => use.trashed)),
  };
}

async function savedEntries(token: string, project: Project, uses: ScriptUse[], kind: EntryKind, entries: BibleEntry[]) {
  return Promise.all(
    entries.map(
      async (entry): Promise<SavedEntry> => ({
        id: entry.id,
        name: entry.name,
        description: entry.description,
        mustMatch: !!entry.must_match,
        seed: entry.seed,
        image: await imageUrl(token, project.id, kind, entry.id),
        extraImages: await Promise.all(
          entry.extra_images.map(async ({ id, label, description }) => ({
            id,
            label,
            description,
            image: await imageUrl(token, project.id, kind, entry.id, id),
            usedBy: usedBy(uses, kind, entry.id, id),
          })),
        ),
        usedBy: usedBy(uses, kind, entry.id),
        voices: entry.voices ?? {},
        recording: entry.voice_sample ? fileUrl(project.id, "characters", entry.id, "voice-sample", "file") : null,
      }),
    ),
  );
}

/** The project as the edit form starts from it. */
export async function loadSavedProject(token: string, projectId: string): Promise<SavedProject> {
  const [project, uses] = await Promise.all([getProject(token, projectId), getScriptUses(token, projectId)]);
  const [characters, locations, props] = await Promise.all([
    savedEntries(token, project, uses, "character", project.characters),
    savedEntries(token, project, uses, "location", project.locations),
    savedEntries(token, project, uses, "prop", project.props),
  ]);
  return {
    id: project.id,
    title: project.title,
    premise: project.premise,
    style: project.style,
    aspectRatio: project.aspect_ratio,
    loudness: project.loudness,
    modelChoices: project.model_choices,
    seeds: project.seeds,
    workflow: project.workflow,
    workflowChoices: project.workflow_choices,
    narratorVoices: project.narrator_voices,
    narratorRecording: project.narrator_voice_sample ? fileUrl(project.id, "narrator", "voice-sample", "file") : null,
    characters,
    locations,
    props,
    tracks: project.tracks.map(({ id, name, description, kind, owner, duration_seconds }) => ({
      ...{ id, name, description, kind, owner },
      seconds: Math.round(duration_seconds),
      audio: fileUrl(project.id, "tracks", id, "file"),
      usedBy: usedBy(uses, "track", id),
    })),
    documents: project.documents.map(({ id, name, text }) => ({ id, name, text })),
    rules: project.rules,
  };
}
