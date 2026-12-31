"use client";

import { useState, type Ref } from "react";

import controls from "@/components/controls.module.css";
import type { Script } from "@/lib/api";
import { rulesNotKept, rulesWord } from "@/lib/script-change";

import styles from "./take-drawer.module.css";

/**
 * What changing a script take needs: the project's rules, which every shot the text model rewrites keeps to, the
 * longest change and rule, and the shot, by ID, that the change is asked for from its row (shot, null for every shot).
 */
export type ScriptChangeInfo = { rules: string[]; maxChars: number; maxRuleChars: number; shot: string | null };

/**
 * Changing the script take looked at: the text model rewrites the shots chosen (every shot, or some) as described, or
 * without words, to keep them to the project's rules, and the other shots stay exactly as they are. The words can be
 * kept as one of the project's rules, so every script written after keeps to them too. The take says first which of
 * the project's rules it was written before, which the form applies as it starts (no words, every shot). Another take
 * looked at, such as a new one in use, starts the form afresh once its words have been sent; those typed since, for the
 * next change, stay. inUse: the number of the take in use, whose other shots a change of another take replaces. Asked
 * for one shot, it starts with that one alone chosen, or with none for a take without it (an earlier script's), never
 * with every shot. field: the words' field.
 */
export function ScriptChangeForm({
  take,
  inUse,
  script,
  info,
  disabled,
  title,
  field,
  onChange,
}: {
  take: number;
  inUse: number | null;
  script: Script;
  info: ScriptChangeInfo;
  disabled: boolean;
  title?: string;
  field?: Ref<HTMLTextAreaElement>;
  onChange: (words: string, shots: string[] | null, keepAsRule: boolean) => void;
}) {
  const [words, setWords] = useState("");
  const [every, setEvery] = useState(info.shot === null);
  const [chosen, setChosen] = useState<string[]>(info.shot === null ? [] : [info.shot]);
  const [keep, setKeep] = useState(false);
  // The words last sent, and the take they were for.
  const [sent, setSent] = useState<string | null>(null);
  const [lookedAt, setLookedAt] = useState(take);
  if (take !== lookedAt) {
    setLookedAt(take);
    setSent(null);
    if (words === sent) {
      setWords("");
      setEvery(info.shot === null);
      setChosen(info.shot === null ? [] : [info.shot]);
      setKeep(false);
    }
  }
  const notKept = rulesNotKept(script, info.rules);
  const trimmed = words.trim();
  const shots = every ? null : script.shots.flatMap((shot) => (shot.id && chosen.includes(shot.id) ? [shot.id] : []));
  const only = shots?.length === 1 ? script.shots.findIndex((shot) => shot.id === shots[0]) + 1 : null;
  const why = !trimmed && !info.rules.length
    ? "Describe the change to make"
    : keep && !trimmed
      ? "Describe the rule to keep"
      : keep && trimmed.length > info.maxRuleChars
        ? `A rule can have at most ${info.maxRuleChars} characters`
        : shots && !shots.length
          ? "Choose the shots to change"
          : undefined;
  const toggle = (id: string) =>
    setChosen((current) => (current.includes(id) ? current.filter((each) => each !== id) : [...current, id]));
  return (
    <form
      className={`${styles.change} ${controls.fields}`}
      data-testid="script-change"
      onSubmit={(event) => {
        event.preventDefault();
        if (why) return;
        setSent(words);
        onChange(trimmed, shots, keep);
      }}
      // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
      autoComplete="off"
    >
      {notKept.length > 0 && (
        <div className={styles.rulesNotKept} data-testid="rules-not-kept">
          <p>
            Take {take} was written before {notKept.length === 1 ? "this rule" : `these ${notKept.length} rules`}:
          </p>
          <ul>
            {notKept.map((rule) => (
              <li key={rule}><bdi>{rule}</bdi></li>
            ))}
          </ul>
          <p className={controls.hint}>
            {every ? "Leave" : "Choose every shot and leave"} the change empty to have the text model apply them to every
            shot.
          </p>
        </div>
      )}
      <label>
        Change take {take}{only && `: Shot ${only}`}{" "}
        <span className={controls.optional}>
          {info.rules.length ? "or leave it empty to apply the rules" : "describe what to change"}
        </span>
        <textarea
          ref={field}
          name="change"
          dir="auto"
          rows={3}
          maxLength={info.maxChars}
          value={words}
          onChange={(event) => setWords(event.target.value)}
          placeholder="Victor sits at the head of the table; Thomas, Margaret and Daniel down his left, in that order"
        />
      </label>
      {take !== inUse && (
        <p className={`${styles.costNote} ${styles.outOfDate}`}>
          Take {take} isn&apos;t the one in use. The new script has its other shots too, so what&apos;s made from any that
          differ{inUse !== null && ` from take ${inUse}'s`} goes out of date.
        </p>
      )}
      <fieldset className={styles.scriptShots}>
        <legend>Shots to rewrite</legend>
        <label className={styles.inline}>
          <input type="radio" name="scope" checked={every} onChange={() => setEvery(true)} />
          Every shot
        </label>
        <label className={styles.inline}>
          <input type="radio" name="scope" checked={!every} onChange={() => setEvery(false)} />
          Only the shots chosen
        </label>
        {!every && (
          <ul>
            {script.shots.map((shot, index) =>
              shot.id ? (
                <li key={shot.id}>
                  <label className={styles.inline}>
                    <input type="checkbox" checked={chosen.includes(shot.id)} onChange={() => toggle(shot.id!)} />
                    <span>
                      <strong>Shot {index + 1}</strong> <bdi>{shot.visual}</bdi>
                    </span>
                  </label>
                </li>
              ) : null,
            )}
          </ul>
        )}
      </fieldset>
      <label className={styles.inline}>
        <input type="checkbox" checked={keep} onChange={(event) => setKeep(event.target.checked)} />
        Keep it as a rule: every script written from now on keeps to it
      </label>
      {info.rules.length > 0 && (
        <details className={styles.projectRules}>
          <summary>
            The project&apos;s {rulesWord(info.rules.length)} ({info.rules.length}), which every shot rewritten keeps to
          </summary>
          <ol>
            {info.rules.map((rule) => (
              <li key={rule}><bdi>{rule}</bdi></li>
            ))}
          </ol>
        </details>
      )}
      <p className={controls.hint}>
        The text model gets the whole script and rewrites only the shots chosen; the others stay exactly as they are
        {take === inUse
          ? ", and this take stays too. Only what's made from a shot whose words change goes out of date."
          : " in this take, which stays too."}
      </p>
      <button type="submit" className={controls.secondary} disabled={disabled || !!why} title={title ?? why}>
        {trimmed ? "Change the script" : "Apply the rules"}
      </button>
    </form>
  );
}
