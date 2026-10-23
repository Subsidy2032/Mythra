"use client";

import { useState, useTransition } from "react";

import { randomSeed, type SuggestionRequest } from "@/lib/project-form";

import { suggestField, type SuggestState } from "./actions";
import styles from "./project-form.module.css";
import { useRules } from "./rules";
import { ZoomableImage } from "./zoomable-image";

/** A field's seed kept by the form rather than the field, such as an image's, which images added after it get. */
export type HeldSeed = { seed: number | null; onSeed: (seed: number | null) => void };

/**
 * Asks for a suggestion of the form as it is when asked (request is called then), and keeps the answer. seedable:
 * the model that makes it takes a seed, so the field can give it one; held: the seed, when the form keeps it.
 */
export function useSuggestion(request: () => SuggestionRequest, seedable = false, held?: HeldSeed) {
  const [result, setResult] = useState<SuggestState | null>(null);
  const [pending, startTransition] = useTransition();
  const seed = useSeed(seedable, held);
  const ask = () =>
    startTransition(async () => {
      const next = await suggestField({ ...request(), ...(seed.sent !== null && { seed: seed.sent }) });
      startTransition(() => setResult(next));
    });
  return { result, pending, ask, clear: () => setResult(null), seed };
}

export type SeedState = ReturnType<typeof useSeed>;

/** A field's seed: null for a new one with every suggestion, or one to give the model each time. */
function useSeed(seedable: boolean, held?: HeldSeed) {
  const [own, setOwn] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const seed = held ? held.seed : own;
  const setSeed = held ? held.onSeed : setOwn;
  // A seed is only sent while the field's model takes one; it's kept for when such a model is chosen again.
  return { seedable, seed, setSeed, open, setOpen, sent: seedable ? seed : null };
}

/** The button that shows or hides a field's seed, for the bar beside its "Suggest" button. */
export function SeedToggle({ label, seed }: { label: string; seed: SeedState }) {
  if (!seed.seedable) return null;
  return (
    <button
      type="button"
      className={styles.suggest}
      onClick={() => seed.setOpen(!seed.open)}
      aria-expanded={seed.open}
      aria-label={`Seed for ${label}`}
    >
      {seed.seed === null ? "Seed" : `Seed ${seed.seed}`}
    </button>
  );
}

/** The seed to suggest a field with, once shown: typed, made at random here, or empty for a new one each time. */
export function SeedInput({ label, seed }: { label: string; seed: SeedState }) {
  const maxSeed = useRules().max_seed;
  if (!seed.seedable || !seed.open) return null;
  return (
    <div className={styles.seedField}>
      <label>
        Seed
        <input
        type="number"
        min={0}
        max={maxSeed}
        step={1}
        value={seed.seed ?? ""}
        placeholder="Random"
        aria-label={`Seed for ${label}`}
        onChange={(event) => {
          const value = event.target.value;
          if (value === "") return seed.setSeed(null);
          const number = Number(value);
          if (Number.isInteger(number) && number >= 0 && number <= maxSeed) seed.setSeed(number);
          }}
        />
      </label>
      <button type="button" onClick={() => seed.setSeed(randomSeed(maxSeed))} aria-label={`Random seed for ${label}`}>
        Random
      </button>
    </div>
  );
}

/** The seed a suggestion was made with, to keep for the field's next suggestions. */
export function SeedUsed({ used, seed }: { used: number | undefined; seed: SeedState }) {
  if (used === undefined) return null;
  return (
    <p className={styles.seedUsed}>
      Seed {used}
      {seed.seed !== used && (
        <button type="button" onClick={() => seed.setSeed(used)}>
          Keep this seed
        </button>
      )}
    </p>
  );
}

/** A "Suggest" button for a text field, and the suggestion to use or dismiss. `label` names the field. */
export function SuggestText({
  label,
  request,
  onUse,
  seedable = false,
}: {
  label: string;
  request: () => SuggestionRequest;
  onUse: (text: string) => void;
  seedable?: boolean;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable);
  const text = result && "text" in result ? result.text : null;
  return (
    <>
      <div className={styles.suggestBar}>
        <SeedToggle label={label} seed={seed} />
        <button
          type="button"
          className={styles.suggest}
          onClick={ask}
          disabled={pending}
          aria-label={pending ? `Suggesting ${label}` : `Suggest ${label}`}
        >
          {pending ? "Suggesting…" : text === null ? "Suggest" : "Suggest another"}
        </button>
      </div>
      <SeedInput label={label} seed={seed} />
      {text !== null && (
        <div className={styles.suggestion} role="group" aria-label={`Suggested ${label}`}>
          <p>{text}</p>
          <SeedUsed used={result && "text" in result ? result.seed : undefined} seed={seed} />
          <div className={styles.suggestionActions}>
            <button
              type="button"
              onClick={() => {
                onUse(text);
                clear();
              }}
            >
              Use
            </button>
            <button type="button" onClick={clear}>
              Dismiss
            </button>
          </div>
        </div>
      )}
      {result && "error" in result && (
        <p className={styles.error} role="alert">
          {result.error}
        </p>
      )}
    </>
  );
}

/** A "Suggest image" button for a reference image, drawn from the entry's name and description and the style. */
export function SuggestImage({
  request,
  onUse,
  seedable = false,
  seed: held,
}: {
  request: () => SuggestionRequest;
  onUse: (image: File) => void;
  seedable?: boolean;
  seed?: HeldSeed;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable, held);
  const image = result && "image" in result ? result : null;
  return (
    <>
      <button type="button" className={`${styles.imageButton} ${styles.generate}`} onClick={ask} disabled={pending}>
        {pending ? "Suggesting…" : image === null ? "Suggest image" : "Suggest another"}
      </button>
      <SeedToggle label="image" seed={seed} />
      <SeedInput label="image" seed={seed} />
      {image !== null && (
        <div className={styles.suggestion} role="group" aria-label="Suggested image">
          <ZoomableImage src={`data:image/png;base64,${image.image}`} alt="Suggested image" />
          <SeedUsed used={image.seed} seed={seed} />
          <div className={styles.suggestionActions}>
            <button
              type="button"
              onClick={() => {
                const bytes = Uint8Array.from(atob(image.image), (char) => char.charCodeAt(0));
                onUse(new File([bytes], "suggested.png", { type: "image/png" }));
                clear();
              }}
            >
              Use image
            </button>
            <button type="button" onClick={clear}>
              Dismiss
            </button>
          </div>
        </div>
      )}
      {result && "error" in result && (
        <p className={styles.error} role="alert">
          {result.error}
        </p>
      )}
    </>
  );
}

// How a browser is told the format of generated audio, by the extension the API gives it.
const AUDIO_TYPES: Record<string, string> = {
  ".mp3": "audio/mpeg",
  ".wav": "audio/wav",
  ".m4a": "audio/mp4",
  ".ogg": "audio/ogg",
  ".opus": "audio/ogg",
  ".flac": "audio/flac",
};

/** A "Generate audio" button for a track, made by the music or sound model from its name, description and length. */
export function SuggestAudio({
  request,
  onUse,
  seedable = false,
}: {
  request: () => SuggestionRequest;
  onUse: (audio: File) => void;
  seedable?: boolean;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable);
  const audio = result && "audio" in result ? result : null;
  const type = audio ? (AUDIO_TYPES[audio.extension] ?? "audio/mpeg") : "";
  return (
    <>
      <button type="button" className={`${styles.imageButton} ${styles.generate}`} onClick={ask} disabled={pending}>
        {pending ? "Generating…" : audio === null ? "Generate audio" : "Generate another"}
      </button>
      <SeedToggle label="audio" seed={seed} />
      <SeedInput label="audio" seed={seed} />
      {audio !== null && (
        <div className={styles.suggestion} role="group" aria-label="Generated audio">
          <audio
            className={styles.sample}
            controls
            src={`data:${type};base64,${audio.audio}`}
            aria-label="Preview of the generated audio"
          />
          <SeedUsed used={audio.seed} seed={seed} />
          <div className={styles.suggestionActions}>
            <button
              type="button"
              onClick={() => {
                const bytes = Uint8Array.from(atob(audio.audio), (char) => char.charCodeAt(0));
                onUse(new File([bytes], `generated${audio.extension}`, { type }));
                clear();
              }}
            >
              Use audio
            </button>
            <button type="button" onClick={clear}>
              Dismiss
            </button>
          </div>
        </div>
      )}
      {result && "error" in result && (
        <p className={styles.error} role="alert">
          {result.error}
        </p>
      )}
    </>
  );
}
