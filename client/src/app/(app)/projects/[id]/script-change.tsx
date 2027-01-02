"use client";

import { useState, type Ref } from "react";

import controls from "@/components/controls.module.css";
import type { Script } from "@/lib/api";
import { andList } from "@/lib/project-form";
import { rulesNotKept, rulesWord, withoutWords } from "@/lib/script-change";

import styles from "./take-drawer.module.css";

/**
 * What changing a script take needs: the project's rules, which every shot the text model rewrites keeps to, the
 * longest change and rule, the shot, by ID, that the change is asked for from its row (shot, null for every shot), and
 * the places whose sets the take in use was written before.
 */
export type ScriptChangeInfo = {
  rules: string[];
  maxChars: number;
  maxRuleChars: number;
  shot: string | null;
  sets: { location: string; name: string }[];
};

/**
 * Changing the script take looked at: the text model rewrites the shots chosen (every shot, or some) as described, or
 * without words, to keep them to the project's rules and fit them to the sets of their places, and the other shots stay
 * exactly as they are. The words can be kept as one of the project's rules, so every script written after keeps to them
 * too. The take says first which of the project's rules it was written before, and for the one in use, which sets, and
 * the form applies them as it starts (no words, every shot). Once a change
 * sent is made, the form starts afresh; what's typed or ticked meanwhile is for the next one and stays, which is only
 * kept as a rule if that's ticked again. making: whether the script is being written or changed, or is to be. inUse:
 * the number of the take in use, whose other shots a change of another take replaces. Asked for one shot, it starts
 * with that one alone chosen, or with none for a take without it (an earlier script's), never with every shot. field:
 * the words' field.
 */
export function ScriptChangeForm({
  take,
  inUse,
  script,
  info,
  price,
  making,
  disabled,
  title,
  field,
  onChange,
}: {
  take: number;
  inUse: number | null;
  script: Script;
  info: ScriptChangeInfo;
  price: string;
  making: boolean;
  disabled: boolean;
  title?: string;
  field?: Ref<HTMLTextAreaElement>;
  onChange: (words: string, shots: string[] | null, keepAsRule: boolean) => void;
}) {
  const [words, setWords] = useState("");
  const [every, setEvery] = useState(info.shot === null);
  const [chosen, setChosen] = useState<string[]>(info.shot === null ? [] : [info.shot]);
  const [keep, setKeep] = useState(false);
  // Whether what's in the form was sent, and nothing was changed in it since.
  const [sent, setSent] = useState(false);
  const askedFor = () => {
    setEvery(info.shot === null);
    setChosen(info.shot === null ? [] : [info.shot]);
  };
  const [lastInUse, setLastInUse] = useState(inUse);
  if (inUse !== lastInUse) {
    setLastInUse(inUse);
    if (sent) {
      setSent(false);
      setWords("");
      setKeep(false);
      askedFor();
    }
  }
  // A change that ended with the same take in use failed: what was sent is there to be amended and sent again.
  const [wasMaking, setWasMaking] = useState(making);
  if (making !== wasMaking) {
    setWasMaking(making);
    if (!making) setSent(false);
  }
  /** Before anything is changed in the form: after a change was sent, it's the next one's from here on. */
  function edit(typed = false) {
    if (!sent) return;
    setSent(false);
    setKeep(false);
    // Other words are another change: of the shot asked for, if there's one.
    if (typed && info.shot !== null) askedFor();
  }
  const notKept = rulesNotKept(script, info.rules);
  // Which sets is only known of the take in use.
  const sets = take === inUse ? info.sets : [];
  const trimmed = words.trim();
  const shots = every ? null : script.shots.flatMap((shot) => (shot.id && chosen.includes(shot.id) ? [shot.id] : []));
  const places = script.shots.flatMap((shot, index) => (shot.id && shots?.includes(shot.id) ? [String(index + 1)] : []));
  // There's nothing to fit in a shot that's somewhere else.
  const inSet = script.shots.some(
    (shot) => sets.some(({ location }) => location === shot.location) && (!shots || shots.includes(shot.id ?? "")),
  );
  const wordless = withoutWords(info.rules, inSet);
  const why = !trimmed && !wordless
    ? "Describe the change to make"
    : keep && !trimmed
      ? "Describe the rule to keep"
      : keep && trimmed.length > info.maxRuleChars
        ? `A rule can have at most ${info.maxRuleChars} characters`
        : shots && !shots.length
          ? "Choose the shots to change"
          : undefined;
  const choose = (all: boolean) => {
    edit();
    setEvery(all);
  };
  const toggle = (id: string) => {
    edit();
    setChosen((current) => (current.includes(id) ? current.filter((each) => each !== id) : [...current, id]));
  };
  return (
    <form
      className={`${styles.change} ${controls.fields}`}
      data-testid="script-change"
      onSubmit={(event) => {
        event.preventDefault();
        if (why) return;
        setSent(true);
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
      {sets.map(({ location, name }) => (
        <div key={location} className={styles.rulesNotKept} data-testid="before-set">
          <p>
            Take {take} was written before <bdi>{name}</bdi>&apos;s set as it is now, so what it puts on the left there can
            be on the right.
          </p>
          <p className={controls.hint}>
            {every ? "Leave" : "Choose every shot and leave"} the change empty to have the text model fit every shot there
            to the set.
          </p>
        </div>
      ))}
      <label>
        Change take {take}{places.length > 0 && `: ${places.length === 1 ? "Shot" : "Shots"} ${andList(places)}`}{" "}
        <span className={controls.optional}>
          {wordless?.hint ?? "describe what to change"}
        </span>
        <textarea
          ref={field}
          name="change"
          dir="auto"
          rows={3}
          maxLength={info.maxChars}
          value={words}
          onChange={(event) => {
            edit(true);
            setWords(event.target.value);
          }}
          placeholder="Victor sits at the head of the table; Thomas, Margaret and Daniel down his left, in that order"
        />
      </label>
      {take !== inUse && (
        <p className={`${styles.costNote} ${styles.outOfDate}`}>
          Take {take} isn&apos;t the one in use. The new script has its other shots too, as if you had used take {take}.
        </p>
      )}
      <fieldset className={styles.scriptShots}>
        <legend>Shots to rewrite</legend>
        <label className={styles.inline}>
          <input type="radio" name="scope" checked={every} onChange={() => choose(true)} />
          Every shot
        </label>
        <label className={styles.inline}>
          <input type="radio" name="scope" checked={!every} onChange={() => choose(false)} />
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
        <input
          type="checkbox"
          checked={keep}
          onChange={(event) => {
            edit();
            setKeep(event.target.checked);
          }}
        />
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
      {price && <p className={controls.hint}>{price}</p>}
      <button type="submit" className={controls.secondary} disabled={disabled || !!why} title={title ?? why}>
        {trimmed ? "Change the script" : wordless?.button ?? "Apply the rules"}
      </button>
    </form>
  );
}
