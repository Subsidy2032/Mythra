import type { BibleEntry, Project } from "@/lib/api";

/** A project as GET /projects/{id} returns it: empty unless given, with the default models of RULES' steps. */
export function apiProject(fields: Partial<Project> = {}): Project {
  return {
    id: "night-signal",
    title: "Night Signal",
    premise: "A keeper hears from a sunken ship.",
    style: "",
    aspect_ratio: "16:9",
    loudness: "web",
    workflow: "film",
    workflow_choices: {},
    characters: [],
    locations: [],
    props: [],
    tracks: [],
    graphics: [],
    documents: [],
    rules: [],
    narrator_voices: {},
    narrator_voice_sample: null,
    model_choices: {},
    seeds: {},
    version: 1,
    ...fields,
  };
}

/** A character, location or prop as the API returns it. */
export function apiEntry(fields: Partial<BibleEntry> & Pick<BibleEntry, "id" | "name">): BibleEntry {
  return { description: "", extra_images: [], seed: null, ...fields };
}
