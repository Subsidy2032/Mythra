import type { IconName } from "@/components/icon";
import type { ModelType } from "@/lib/project-form";

// What each type's model makes (the steps that use it, in server/production/steps/). A type without a label here is
// shown by its name.
export const MODEL_LABELS: Record<ModelType, { name: string; makes: string; icon: IconName }> = {
  text: { name: "Text", makes: "Scripts and suggestions", icon: "document" },
  image: { name: "Image", makes: "Reference images and keyframes", icon: "image" },
  video: { name: "Video", makes: "Shots from keyframes", icon: "video" },
  speech: { name: "Speech", makes: "Voices", icon: "narrator" },
  music: { name: "Music", makes: "Music tracks", icon: "track" },
  sound: { name: "Sound", makes: "Effects and ambience", icon: "sound" },
  lipsync: { name: "Lip sync", makes: "Mouths matched to speech", icon: "lipsync" },
};

/** A type's label, or one made from its name for a type the client doesn't know yet. */
export function modelLabel(type: string): { name: string; makes: string; icon: IconName } {
  return MODEL_LABELS[type as ModelType] ?? { name: type, makes: "", icon: "models" };
}
