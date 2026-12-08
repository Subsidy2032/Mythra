import type { ResolvedWorkflow } from "@/lib/api";

/** The film workflow with its default choices, as GET /workflows/film/resolved returns it. */
export const FILM: ResolvedWorkflow = {
  id: "film",
  name: "Film",
  description: "A film told in scenes, each cut together from shots.",
  names: { project: "film", projects: "films", scene: "scene", scenes: "scenes" },
  choices: { lines: "voice", effects: "separate", ambience: "separate", narration: "yes", keyframes: "always" },
  steps: [
    "script", "reference_image", "voice", "keyframe", "end_frame", "video", "lipsync", "sound_effect", "ambience",
    "music", "subtitles", "assembly",
  ],
  sounds: { line: "voice", effect: "sound_effect", ambience: "ambience", music: "music" },
  picture: "video",
  speaking_step: "voice",
  model_types: ["text", "image", "video", "speech", "music", "lipsync", "sound"],
  optional_keyframes: false,
};

/** The film workflow with its lines spoken by the video model. */
export const SPOKEN_FILM: ResolvedWorkflow = {
  ...FILM,
  choices: { ...FILM.choices, lines: "video" },
  steps: FILM.steps.filter((step) => step !== "voice" && step !== "lipsync"),
  sounds: { ...FILM.sounds, line: "video" },
  speaking_step: "video",
  model_types: ["text", "image", "video", "music", "sound"],
};
