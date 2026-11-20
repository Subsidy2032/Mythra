"use client";

import { useEffect, useMemo, useState, useTransition } from "react";

import type { SuggestedVoice, Voice } from "@/lib/api";
import { voiceSampleError, type ModelRef, type SuggestionRequest } from "@/lib/project-form";

import { speechVoices, voiceSample } from "./actions";
import styles from "./project-form.module.css";
import { useRules } from "./rules";
import { SeedInput, SeedToggle, SeedUsed, SuggestionCost, useSuggestion } from "./suggestions";

/**
 * The speech model chosen: a field lists its voices when asked to, never before, since listing them can call its
 * provider. defaultVoice: its platform's voice for speakers without one (null: each needs one).
 */
export type SpeechModel = ModelRef & { defaultVoice: string | null; canClone: boolean };

/**
 * What every voice field shares: the speech model, and its voices once a field asked for them (onListed shares a
 * list with the other fields). seedable: the text model, which suggests voices, takes a seed; fallbackSeed: the
 * text model's seed, which suggestions get without one of their own.
 */
export type Voicing = {
  speech: SpeechModel;
  listed: Voice[] | null;
  onListed: (voices: Voice[]) => void;
  seedable: boolean;
  fallbackSeed: number | null;
};

/**
 * A speaker's voice in the form: a voice of the speech model ("" for the platform's default voice), or a recording of
 * the speaker to clone one from, which takes the user's confirmation that they have the speaker's permission.
 */
export type VoiceValue = { voice: string; sample: File | null; consent: boolean };

/**
 * A character's or the narrator's voice: one of the speech model's voices, listed or suggested on request, or a
 * recording to clone it from when the model can. listed: the model's voices, once any field asked for them, which
 * onListed shares with the other fields. recording: the URL of the recording a saved speaker's voice was cloned from.
 */
export function VoicePicker({
  speech,
  value,
  onChange,
  request,
  listed,
  onListed,
  seedable,
  fallbackSeed,
  recording = null,
}: {
  speech: SpeechModel;
  value: VoiceValue;
  onChange: (value: VoiceValue) => void;
  request: () => SuggestionRequest;
  listed: Voice[] | null;
  onListed: (voices: Voice[]) => void;
  seedable: boolean;
  fallbackSeed: number | null;
  recording?: string | null;
}) {
  const rules = useRules();
  const [error, setError] = useState<string | null>(null);

  function choose(sample: File) {
    const problem = voiceSampleError(sample, rules);
    setError(problem);
    if (!problem) onChange({ ...value, sample, consent: false });
  }

  return (
    <div className={styles.field}>
      {value.sample ? (
        <Recording
          sample={value.sample}
          consent={value.consent}
          onConsent={(consent) => onChange({ ...value, consent })}
          onRemove={() => onChange({ ...value, sample: null, consent: false })}
        />
      ) : (
        <VoiceChoice
          speech={speech}
          voice={value.voice}
          onChange={(voice) => onChange({ ...value, voice })}
          request={request}
          voices={listed}
          onListed={onListed}
          seedable={seedable}
          fallbackSeed={fallbackSeed}
        />
      )}
      {recording && !value.sample && (
        <div className={styles.fileRow} role="group" aria-label="Saved recording">
          <p className={styles.fieldLabel}>Cloned from a recording</p>
          {/* Only fetched when played. */}
          <audio controls preload="none" src={recording} aria-label="The recording the voice was cloned from" />
        </div>
      )}
      {speech.canClone && !value.sample && (
        <>
          <label className={styles.imageButton}>
            Clone from a recording
            <input
              type="file"
              accept={rules.audio_extensions.join(",")}
              onChange={(event) => {
                const file = event.target.files?.[0] ?? null;
                // Cleared so choosing the same file again still fires onChange.
                event.target.value = "";
                if (file) choose(file);
              }}
            />
          </label>
          <p className={styles.hint}>A minute or two of the speaker talking clearly, with no music or other voices.</p>
        </>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** The voice chosen, the speech model's voices once asked for (here or in another field), and a suggested one. */
function VoiceChoice({
  speech,
  voice,
  onChange,
  request,
  voices,
  onListed,
  seedable,
  fallbackSeed,
}: {
  speech: SpeechModel;
  voice: string;
  onChange: (voice: string) => void;
  request: () => SuggestionRequest;
  voices: Voice[] | null;
  onListed: (voices: Voice[]) => void;
  seedable: boolean;
  fallbackSeed: number | null;
}) {
  const [listError, setListError] = useState<string | null>(null);
  const [listing, startListing] = useTransition();
  // Voices suggestions chose, to show them without listing every voice.
  const [suggested, setSuggested] = useState<SuggestedVoice[]>([]);
  const [spoken, setSpoken] = useState<SpokenLines>({});
  const find = (id: string | null) => [...(voices ?? []), ...suggested].find((known) => known.id === id);
  const describe = (id: string) => {
    const known = find(id);
    if (!known) return id;
    return known.description ? `${known.name}: ${known.description}` : known.name;
  };
  const fallback = find(speech.defaultVoice);
  const chosen = voice ? find(voice) : fallback;
  // The voice the speaker would have, chosen or the default, to hear before creating the project.
  const playing = voice || speech.defaultVoice;
  const defaultLabel = speech.defaultVoice ? `Default voice${fallback ? ` (${fallback.name})` : ""}` : "Choose a voice";

  function list() {
    startListing(async () => {
      const result = await speechVoices({ platform: speech.platform, modelId: speech.modelId });
      startListing(() => {
        setListError("error" in result ? result.error : null);
        if ("voices" in result) onListed(result.voices);
      });
    });
  }

  return (
    <>
      {voices ? (
        <label>
          Voice
          <select value={voice} onChange={(event) => onChange(event.target.value)}>
            <option value="" disabled={!speech.defaultVoice}>
              {defaultLabel}
            </option>
            {voices.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <div className={styles.fileRow} role="group" aria-label="Voice">
          <p className={styles.fieldLabel}>Voice</p>
          <p className={styles.hint}>{voice ? describe(voice) : speech.defaultVoice ? defaultLabel : "None chosen yet"}</p>
          <button type="button" className={styles.imageButton} onClick={list} disabled={listing}>
            {listing ? "Listing voices…" : "Show voices"}
          </button>
        </div>
      )}
      <SuggestVoice
        request={request}
        seedable={seedable}
        fallbackSeed={fallbackSeed}
        describe={describe}
        onUse={(suggestion) => {
          setSuggested([...suggested, suggestion]);
          onChange(suggestion.id);
        }}
      />
      {voices && chosen?.description && <p className={styles.hint}>{chosen.description}</p>}
      {chosen?.sample_url ? (
        // Only fetched when played.
        <audio
          className={styles.sample}
          controls
          preload="none"
          src={chosen.sample_url}
          aria-label={`A sample of ${chosen.name}`}
        />
      ) : (
        playing && (
          <PlayVoice
            speech={speech}
            voice={playing}
            name={chosen?.name ?? playing}
            spoken={spoken}
            setSpoken={setSpoken}
          />
        )
      )}
      {listError && (
        <p className={styles.error} role="alert">
          {listError}
        </p>
      )}
    </>
  );
}

/** Lines spoken in voices by PlayVoice, as base64 MP3, by "<platform>/<model>/<voice>". */
type SpokenLines = Record<string, string>;

/**
 * A "Play" button for a voice without a recording from its provider: the speech model speaks a short line in it, then
 * the line plays. The field keeps lines already spoken (spoken), so going back to a voice doesn't run the model again.
 */
function PlayVoice({
  speech,
  voice,
  name,
  spoken,
  setSpoken,
}: {
  speech: SpeechModel;
  voice: string;
  name: string;
  spoken: SpokenLines;
  setSpoken: (update: (lines: SpokenLines) => SpokenLines) => void;
}) {
  // Why the voice it names couldn't be played; shown only while that voice is chosen.
  const [error, setError] = useState<{ key: string; message: string } | null>(null);
  const [pending, startTransition] = useTransition();
  const key = `${speech.platform}/${speech.modelId}/${voice}`;

  function play() {
    startTransition(async () => {
      const result = await voiceSample({ platform: speech.platform, modelId: speech.modelId }, voice);
      startTransition(() => {
        setError("error" in result ? { key, message: result.error } : null);
        if ("audio" in result) setSpoken((lines) => ({ ...lines, [key]: result.audio }));
      });
    });
  }

  return (
    <>
      {spoken[key] ? (
        <audio
          className={styles.sample}
          controls
          autoPlay
          src={`data:audio/mpeg;base64,${spoken[key]}`}
          aria-label={`A sample of ${name}`}
        />
      ) : (
        <button type="button" className={styles.imageButton} onClick={play} disabled={pending}>
          {pending ? "Speaking…" : `Play ${name}`}
        </button>
      )}
      {error?.key === key && (
        <p className={styles.error} role="alert">
          {error.message}
        </p>
      )}
    </>
  );
}

/** A "Suggest" button for a voice; the suggestion comes with the voice, so it's shown by name. */
function SuggestVoice({
  request,
  seedable,
  fallbackSeed,
  describe,
  onUse,
}: {
  request: () => SuggestionRequest;
  seedable: boolean;
  fallbackSeed: number | null;
  describe: (id: string) => string;
  onUse: (voice: SuggestedVoice) => void;
}) {
  const { result, pending, ask, clear, seed } = useSuggestion(request, seedable, undefined, fallbackSeed);
  const voice = result && "voice" in result ? result.voice : undefined;
  return (
    <>
      <div className={styles.suggestBar}>
        <SeedToggle label="voice" seed={seed} />
        <button
          type="button"
          className={styles.suggest}
          onClick={ask}
          disabled={pending}
          aria-label={pending ? "Suggesting voice" : "Suggest voice"}
        >
          {pending ? "Suggesting…" : voice ? "Suggest another" : "Suggest"}
        </button>
      </div>
      <SeedInput label="voice" seed={seed} />
      {voice && (
        <div className={styles.suggestion} role="group" aria-label="Suggested voice">
          <p>{voice.description ? `${voice.name}: ${voice.description}` : describe(voice.id)}</p>
          <SeedUsed used={result && "text" in result ? result.seed : undefined} seed={seed} />
          <SuggestionCost result={result} />
          {voice.sample_url && (
            <audio controls preload="none" src={voice.sample_url} aria-label={`A sample of ${voice.name}`} />
          )}
          <div className={styles.suggestionActions}>
            <button
              type="button"
              onClick={() => {
                onUse(voice);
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

/** The recording a voice will be cloned from, to play, confirm permission for, or remove. */
function Recording({
  sample,
  consent,
  onConsent,
  onRemove,
}: {
  sample: File;
  consent: boolean;
  onConsent: (consent: boolean) => void;
  onRemove: () => void;
}) {
  const preview = useMemo(() => URL.createObjectURL(sample), [sample]);
  // Released when the recording changes or goes away.
  useEffect(() => () => URL.revokeObjectURL(preview), [preview]);
  return (
    <div className={styles.fileRow} role="group" aria-label="Voice recording">
      <p className={styles.fieldLabel}>Voice cloned from {sample.name}</p>
      <audio controls src={preview} aria-label={`Preview of ${sample.name}`} />
      <label className={styles.checkbox}>
        <input type="checkbox" checked={consent} onChange={(event) => onConsent(event.target.checked)} />
        I have the speaker&apos;s permission to clone their voice
      </label>
      <button type="button" className={styles.remove} onClick={onRemove}>
        Remove recording
      </button>
    </div>
  );
}
