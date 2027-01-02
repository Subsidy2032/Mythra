"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent, type ReactNode } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { LocalDate } from "@/components/local-date";
import { Section } from "@/components/section";
import type { ApiKeyInfo, KeyTest } from "@/lib/api";

import { checkApiKey, removeApiKey, saveApiKey, type KeyState } from "./actions";
import styles from "./settings.module.css";

/**
 * Each provider's API key: whether one is set (its last characters, never the key), a field to set another, and
 * buttons to ask the provider whether it takes it and to remove it. A key is saved, then tested.
 */
export function ApiKeys({ keys }: { keys: ApiKeyInfo[] }) {
  return (
    <Section
      id="api-keys"
      icon="key"
      title="API keys"
      hint="The keys of the providers whose models Mythra runs. A provider's models can run once its key is set; models that run on this machine need none. Keys are kept encrypted and never shown again."
    >
      <div className={`${styles.keys} ${controls.fields}`}>
        {keys.map((each) => (
          <ApiKeyRow key={each.platform} info={each} />
        ))}
      </div>
    </Section>
  );
}

/** What the page says of a key that's set or not. */
function stateOf(info: ApiKeyInfo): ReactNode {
  if (!info.is_set) return "Not set, so its models can't run.";
  if (!info.readable) return "Saved, but it can't be read: Mythra's secret key file changed since. Enter it again.";
  const ending = info.hint ? `, ending in …${info.hint}` : "";
  const by = info.updated_by ? ` by ${info.updated_by}` : "";
  return (
    <>
      {`Set${ending}. Saved${by}`}
      {info.updated_at && <> on <LocalDate at={info.updated_at} /></>}.
    </>
  );
}

function ApiKeyRow({ info }: { info: ApiKeyInfo }) {
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<KeyTest | null>(null);
  function run(action: () => Promise<KeyState>, then?: () => void) {
    startPending(async () => {
      const result = await action();
      setError(result && "error" in result ? result.error : null);
      setTest(result && "test" in result ? result.test : null);
      if (!(result && "error" in result)) {
        then?.();
        router.refresh();
      }
    });
  }
  function save(event: FormEvent) {
    event.preventDefault();
    if (!key.trim()) return setError("Paste the key first.");
    run(() => saveApiKey(info.platform, key, info.can_test), () => setKey(""));
  }
  return (
    <div className={styles.key} role="group" aria-label={info.provider}>
      <div className={styles.keyHeader}>
        <strong>{info.provider}</strong>
        {info.note && <span className={styles.modelMakes}>{info.note}</span>}
      </div>
      <p className={info.is_set && info.readable ? styles.keyState : styles.warning} data-testid="key-state">
        {stateOf(info)}
      </p>
      <form className={styles.keyForm} onSubmit={save}>
        <label>
          {info.is_set ? "Another key" : "Key"}
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={key}
            disabled={pending}
            onChange={(event) => setKey(event.target.value)}
          />
        </label>
        <button type="submit" className={controls.primary} disabled={pending}>
          Save
        </button>
        {info.is_set && info.readable && info.can_test && (
          <button
            type="button"
            className={controls.secondary}
            disabled={pending}
            onClick={() => run(() => checkApiKey(info.platform))}
          >
            Test
          </button>
        )}
        {info.is_set && (
          <ConfirmDialog
            title={`Remove ${info.provider}'s key?`}
            confirm="Remove"
            onConfirm={() => run(() => removeApiKey(info.platform))}
            trigger={(open) => (
              <button type="button" className={controls.secondary} disabled={pending} onClick={open}>
                Remove
              </button>
            )}
          >
            <p>Its models can&apos;t run until another key is set, and steps that use them fail.</p>
          </ConfirmDialog>
        )}
      </form>
      {test && (
        <p className={test.works === false ? styles.error : test.works ? styles.works : styles.warning} role="status">
          {test.message}
        </p>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
