import type { ProjectRules } from "@/lib/api";

/** Rules as GET /project-rules returns them (tested against the API in server/tests/test_api.py). */
export const RULES: ProjectRules = {
  max_seed: 2 ** 31 - 1,
  max_document_chars: 20_000,
  max_total_document_chars: 60_000,
  max_track_bytes: 30 * 1024 * 1024,
  max_voice_sample_bytes: 10 * 1024 * 1024,
  audio_extensions: [".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac"],
  model_types: ["text", "image", "video", "speech", "music", "lipsync", "sound"],
  model_steps: {
    script: "text",
    reference_image: "image",
    keyframe: "image",
    video: "video",
    voice: "speech",
    lipsync: "lipsync",
    music: "music",
    sound_effect: "sound",
    ambience: "sound",
  },
  track_kinds: [
    {
      kind: "music",
      label: "Music",
      phrase: "music",
      model_type: "music",
      default_seconds: 30,
      example_name: "Fizz jingle",
      example_description: "Upbeat whistled melody with ukulele, for the ending",
    },
    {
      kind: "effect",
      label: "Sound effect",
      phrase: "a sound effect",
      model_type: "sound",
      default_seconds: 3,
      example_name: "The whisper",
      example_description: "A dry, rasping whisper that seems to come from right behind you",
    },
    {
      kind: "ambience",
      label: "Ambience",
      phrase: "ambience",
      model_type: "sound",
      default_seconds: 20,
      example_name: "Lighthouse surf",
      example_description: "Waves breaking on rocks, gulls, a distant foghorn",
    },
  ],
};
