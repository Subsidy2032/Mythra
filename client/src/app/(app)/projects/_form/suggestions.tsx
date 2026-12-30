"use client";

import { createContext, useContext, useEffect, useState, useTransition } from "react";

import { isSeed, randomSeed, type SuggestionRequest } from "@/lib/project-form";

import { suggestField, type SuggestState } from "./actions";
import styles from "./project-form.module.css";
import { useRules } from "./rules";
import { ZoomableImage } from "./zoomable-image";

/** A field's seed kept by the form rather than the field, such as an image's, which images added after it get. */
export type HeldSeed = { seed: number | null; onSeed: (seed: number | null) => void };

// Each suggestion tells the form while it's being made or shown (neither used nor dismissed): it's paid for once it's
// asked for and kept nowhere else, so leaving the page loses what it cost. Calling the function says it's there; the
// function it returns says it's gone.
const ShownSuggestions = createContext<(() => () => void) | null>(null);

export const ShownSuggestionsProvider = ShownSuggestions.Provider;

/**
 * Asks for a suggestion of the form as it is when asked (request is called then), and keeps the answer. seedable:
 * the model that makes it takes a seed, so the field can give it one; held: the seed, when the form keeps it;
 * fallback: the seed it gets without one of its own (see useSeed).
 */
export function useSuggestion(
  request: () => SuggestionRequest,
  seedable = false,
  held?: HeldSeed,
  fallback: number | null = null,
) {
  const [result, setResult] = useState<SuggestState | null>(null);
  const [pending, startTransition] = useTransition();
  const seed = useSeed(seedable, held, fallback);
  const show = useContext(ShownSuggestions);
  const shown = result !== null && !("error" in result);
  const kept = pending || shown;
  useEffect(() => (kept && show ? show() : undefined), [kept, show]);
  const ask = () =>
    startTransition(async () => {
      const sent = seed.sent(shown);
      const next = await suggestField({ ...request(), ...(sent !== null && { seed: sent }) });
      startTransition(() => setResult(next));
    });
  return { result, pending, ask, clear: () => setResult(null), seed };
}

export type SeedState = ReturnType<typeof useSeed>;

/**
 * A field's seed: one to give the model each time, or null for its fallback (the project's seed for the model, or an
 * entry's for its images). Without either, every suggestion gets a new one.
 */
function useSeed(seedable: boolean, held: HeldSeed | undefined, fallback: number | null) {
  const [own, setOwn] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const seed = held ? held.seed : own;
  const setSeed = held ? held.onSeed : setOwn;
  // A seed is only sent while the field's model takes one; it's kept for when such a model is chosen again. Another
  // suggestion (again) of a field without its own seed gets a new one, since the fallback would suggest the same.
  const sent = (again: boolean) => (!seedable ? null : (seed ?? (again ? null : fallback)));
  return { seedable, seed, setSeed, fallback, open, setOpen, sent };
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

/**
 * The seed to suggest a field with, once shown: typed, made at random here, or empty for its fallback (or a new one
 * each time). hint: what else the seed is for, such as an entry's, which its saved images use too.
 */
export function SeedInput({ label, seed, hint }: { label: string; seed: SeedState; hint?: string }) {
  if (!seed.seedable || !seed.open) return null;
  return (
    <>
      <SeedField
        label={label}
        seed={seed.seed}
        onSeed={seed.setSeed}
        placeholder={seed.fallback === null ? "Random" : `Default ${seed.fallback}`}
      />
      {hint && <p className={styles.hint}>{hint}</p>}
    </>
  );
}

/**
 * A seed typed, made at random, or empty (null) for what placeholder says happens without one. The form's one seed
 * input: its fields' suggestions and the models' seeds use it.
 */
export function SeedField({
  label,
  seed,
  onSeed,
  placeholder,
}: {
  label: string;
  seed: number | null;
  onSeed: (seed: number | null) => void;
  placeholder: string;
}) {
  const maxSeed = useRules().max_seed;
  return (
    <div className={styles.seedField}>
      <label>
        Seed
        <input
          type="number"
          min={0}
          max={maxSeed}
          step={1}
          value={seed ?? ""}
          placeholder={placeholder}
          aria-label={`Seed for ${label}`}
          onChange={(event) => {
            const value = event.target.value;
            if (value === "") return onSeed(null);
            const number = Number(value);
            if (isSeed(number, maxSeed)) onSeed(number);
          }}
        />
      </label>
      <button type="button" onClick={() => onSeed(randomSeed(maxSeed))} aria-label={`Random seed for ${label}`}>
        Random
      </button>
    </div>
  );
}

/** What a suggestion cost, when it's known. */
export function SuggestionCost({ result }: { result: SuggestState | null }) {
  const cost = result && !("error" in result) ? result.cost : undefined;
  return cost === undefined ? null : <p className={styles.suggestionCost}>Cost {cost}</p>;
}

/** The seed a suggestion was made with, to keep for the field's next suggestions. */
export function SeedUsed({ used, seed }: { used: number | undefined; seed: SeedState }) {
  if (used === undefined) return null;
  return (
    <p className={styles.seedUsed}>
      Seed {used}
      {(seed.seed ?? seed.fallback) !== used && (
        <button type="button" onClick={() => seed.setSeed(used)}>
          Keep this seed
        </button>
      )}
    </p>
  );
}

/**
 * A "Suggest" button for a text field, and the suggestion to use or dismiss. `label` names the field. fallbackSeed:
 * the seed it gets without one of its own (the text model's).
 */
export function SuggestText({
  label,
  request,
  onUse,
  seedable = false,
  fallbackSeed = null,
}: {
  label: string;
  request: () => SuggestionRequest;
  onUse: (text: string) => void;
  seedable?: boolean;
  fallbackSeed?: number | null;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable, undefined, fallbackSeed);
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
          <p dir="auto">{text}</p>
          <SeedUsed used={result && "text" in result ? result.seed : undefined} seed={seed} />
          <SuggestionCost result={result} />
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

/**
 * A "Suggest image" button for a reference image, drawn from the entry's name and description and the style.
 * fallbackSeed: the seed it gets without one of its own (the entry's, or the image model's); seedHint: what else its
 * seed is for.
 */
export function SuggestImage({
  request,
  onUse,
  seedable = false,
  seed: held,
  fallbackSeed = null,
  seedHint,
}: {
  request: () => SuggestionRequest;
  onUse: (image: File) => void;
  seedable?: boolean;
  seed?: HeldSeed;
  fallbackSeed?: number | null;
  seedHint?: string;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable, held, fallbackSeed);
  const image = result && "image" in result ? result : null;
  return (
    <>
      <button type="button" className={`${styles.imageButton} ${styles.generate}`} onClick={ask} disabled={pending}>
        {pending ? "Suggesting…" : image === null ? "Suggest image" : "Suggest another"}
      </button>
      <SeedToggle label="image" seed={seed} />
      <SeedInput label="image" seed={seed} hint={seedHint} />
      {image !== null && (
        <div className={styles.suggestion} role="group" aria-label="Suggested image">
          <ZoomableImage src={`data:image/png;base64,${image.image}`} alt="Suggested image" />
          <SeedUsed used={image.seed} seed={seed} />
          <SuggestionCost result={image} />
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

/**
 * A "Generate audio" button for a track, made by the music or sound model from its name, description and length.
 * fallbackSeed: the seed it gets without one of its own (its model's).
 */
export function SuggestAudio({
  request,
  onUse,
  seedable = false,
  fallbackSeed = null,
}: {
  request: () => SuggestionRequest;
  onUse: (audio: File) => void;
  seedable?: boolean;
  fallbackSeed?: number | null;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable, undefined, fallbackSeed);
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
          <SuggestionCost result={audio} />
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
