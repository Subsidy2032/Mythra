"use client";

import { useState, useTransition } from "react";

import type { SuggestionRequest } from "@/lib/project-form";

import { suggestField, type SuggestState } from "./actions";
import styles from "./new-project.module.css";

/** Asks for a suggestion of the form as it is when asked (request is called then), and keeps the answer. */
function useSuggestion(request: () => SuggestionRequest) {
  const [result, setResult] = useState<SuggestState | null>(null);
  const [pending, startTransition] = useTransition();
  const ask = () =>
    startTransition(async () => {
      const next = await suggestField(request());
      startTransition(() => setResult(next));
    });
  return { result, pending, ask, clear: () => setResult(null) };
}

/**
 * A "Suggest" button for a text field, and the suggestion to use or dismiss. `label` names the field, and `format`
 * shows the suggestion when it isn't the text itself, such as a voice's ID.
 */
export function SuggestText({
  label,
  request,
  onUse,
  format = (text) => text,
}: {
  label: string;
  request: () => SuggestionRequest;
  onUse: (text: string) => void;
  format?: (text: string) => string;
}) {
  const { result, pending, ask, clear } = useSuggestion(request);
  const text = result && "text" in result ? result.text : null;
  return (
    <>
      <button
        type="button"
        className={styles.suggest}
        onClick={ask}
        disabled={pending}
        aria-label={pending ? `Suggesting ${label}` : `Suggest ${label}`}
      >
        {pending ? "Suggesting…" : text === null ? "Suggest" : "Suggest another"}
      </button>
      {text !== null && (
        <div className={styles.suggestion} role="group" aria-label={`Suggested ${label}`}>
          <p>{format(text)}</p>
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
}: {
  request: () => SuggestionRequest;
  onUse: (image: File) => void;
}) {
  const { result, pending, ask, clear } = useSuggestion(request);
  const image = result && "image" in result ? result.image : null;
  return (
    <>
      <button type="button" className={styles.imageButton} onClick={ask} disabled={pending}>
        {pending ? "Suggesting…" : image === null ? "Suggest image" : "Suggest another"}
      </button>
      {image !== null && (
        <div className={styles.suggestion} role="group" aria-label="Suggested image">
          {/* eslint-disable-next-line @next/next/no-img-element -- inline data; next/image can't optimize it */}
          <img src={`data:image/png;base64,${image}`} alt="Suggested image" />
          <div className={styles.suggestionActions}>
            <button
              type="button"
              onClick={() => {
                const bytes = Uint8Array.from(atob(image), (char) => char.charCodeAt(0));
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
