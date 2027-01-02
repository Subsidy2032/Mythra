import type { Job, Model, StepModel } from "@/lib/api";

/** A model as GET /models returns it: one that supports nothing unless given, as the catalog's defaults are. */
export function apiModel(fields: Partial<Model> & Pick<Model, "id" | "type">): Model {
  return {
    platform: "fake",
    aspect_ratios: [],
    max_seconds: 0,
    supports_voice_cloning: false,
    supports_seed: false,
    max_reference_images: 0,
    max_change_seconds: 0,
    is_default: false,
    default_voice: null,
    supports_sound: false,
    supports_first_frame: false,
    supports_last_frame: false,
    has_voices: false,
    unavailable: null,
    unavailable_kind: null,
    ...fields,
  };
}

/** A step's model as GET /projects/{id}/models returns it: the fake platform's, which can run, unless given. */
export function apiStepModel(fields: Partial<StepModel> & Pick<StepModel, "step" | "model_id">): StepModel {
  return { platform: "fake", unavailable: null, unavailable_kind: null, ...fields };
}

/** A job as the API returns it: a queued run of all of scene 1 unless given. */
export function apiJob(fields: Partial<Job> = {}): Job {
  return {
    id: 1,
    project_id: "night-signal",
    scene: 1,
    kind: "run_all",
    step: null,
    shot: null,
    effect: null,
    asset_kind: null,
    asset_id: null,
    asset_image: null,
    take: null,
    change: null,
    references: [],
    without: [],
    status: "queued",
    cancel_requested: false,
    progress: [],
    current: [],
    exclusive: false,
    waiting: [],
    error: null,
    failure: null,
    ...fields,
  };
}
