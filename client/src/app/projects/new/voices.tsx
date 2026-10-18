"use client";

import { useEffect, useMemo, useState } from "react";

import type { Voice } from "@/lib/api";
import { AUDIO_EXTENSIONS, voiceSampleError, type SuggestionRequest } from "@/lib/project-form";

import styles from "./new-project.module.css";
import { SuggestText } from "./suggestions";

/**
 * The voices of the speech model new projects use, its platform, and whether it can clone a voice from a recording.
 * No voices and no cloning when there's no such model.
 */
export type SpeechVoices = { platform: string; voices: Voice[]; canClone: boolean };

/**
 * A speaker's voice in the form: one of the voices offered ("" for the platform's default voice), or a recording of
 * the speaker to clone one from, which takes the user's confirmation that they have the speaker's permission.
 */
export type VoiceValue = { voice: string; sample: File | null; consent: boolean };

/** Whether the form offers anything to choose a voice with. */
export const offersVoices = (speech: SpeechVoices) => speech.voices.length > 0 || speech.canClone;

/**
 * A character's or the narrator's voice: one of the voices offered, with its description and sample and a
 * suggestion, or a recording to clone it from when the speech model can.
 */
export function VoicePicker({
  speech,
  value,
  onChange,
  request,
}: {
  speech: SpeechVoices;
  value: VoiceValue;
  onChange: (value: VoiceValue) => void;
  request: () => SuggestionRequest;
}) {
  const [error, setError] = useState<string | null>(null);
  const { voices, canClone } = speech;

  function choose(sample: File) {
    const problem = voiceSampleError(sample);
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
        voices.length > 0 && <VoiceSelect voices={voices} value={value} onChange={onChange} request={request} />
      )}
      {canClone && !value.sample && (
        <>
          <label className={styles.imageButton}>
            Clone from a recording
            <input
              type="file"
              accept={AUDIO_EXTENSIONS.join(",")}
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

function VoiceSelect({
  voices,
  value,
  onChange,
  request,
}: {
  voices: Voice[];
  value: VoiceValue;
  onChange: (value: VoiceValue) => void;
  request: () => SuggestionRequest;
}) {
  const fallback = voices.find((option) => option.is_default);
  const chosen = value.voice ? voices.find((option) => option.id === value.voice) : fallback;
  const describe = (id: string) => {
    const suggested = voices.find((option) => option.id === id);
    if (!suggested) return id;
    return suggested.description ? `${suggested.name}: ${suggested.description}` : suggested.name;
  };
  const setVoice = (voice: string) => onChange({ ...value, voice });
  return (
    <>
      <label>
        Voice
        <select value={value.voice} onChange={(event) => setVoice(event.target.value)}>
          <option value="" disabled={!fallback}>
            {fallback ? `Default voice (${fallback.name})` : "Choose a voice"}
          </option>
          {voices.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </select>
      </label>
      <SuggestText label="voice" request={request} onUse={setVoice} format={describe} />
      {chosen?.description && <p className={styles.hint}>{chosen.description}</p>}
      {chosen?.sample_url && (
        // Only fetched when played.
        <audio
          className={styles.sample}
          controls
          preload="none"
          src={chosen.sample_url}
          aria-label={`A sample of ${chosen.name}`}
        />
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
      <p className={styles.recording}>Voice cloned from {sample.name}</p>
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
