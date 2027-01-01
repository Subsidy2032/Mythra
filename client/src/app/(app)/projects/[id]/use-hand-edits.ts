"use client";

import { useRouter } from "next/navigation";
import {
  startTransition,
  useEffect,
  useEffectEvent,
  useReducer,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as Pressed,
} from "react";

import { useLeaveWarning } from "@/components/leave-warning";
import type { FormSaveState, Gone } from "@/lib/action-errors";
import type { Job } from "@/lib/api";
import type { Refusal } from "@/lib/live-jobs";
import { sameValue } from "@/lib/same-value";
import { history, historyOf } from "@/lib/timeline";

import { useFormSave } from "../use-form-save";
import { sessionRefusal, useLiveJobs } from "./use-live-jobs";

/** How long after the last change what saving would do is asked, in milliseconds. */
const CHECK_AFTER = 400;
/** How long after nothing was heard of what's changed it's asked about again, in milliseconds. */
const ASK_AGAIN_AFTER = 5000;

/** What's sent to be saved: the record as it's changed, over the take the person knows to be in use. */
export type Sent<T> = { record: T; take: number };

/** What a page for changing something by hand knows of it (see useHandEdits). */
export type HandEdits<T, S, C> = {
  /** The record as it's changed here. */
  record: T;
  /** What it started from, to tell what's changed since: as the page opened with it, or a newer one opened since. */
  started: S;
  unsaved: boolean;
  /** Puts a changed record in its place; the changes of one gesture undo as one. */
  change: (draft: T, gesture?: string) => void;
  /** The gesture that the last change was part of, or null. */
  gesture: string | null;
  /** The record before a gesture began, which the gesture's changes go by. */
  before: (gesture: string) => T;
  /**
   * Takes the last change back, or makes it again, and returns the record as it is then; null when there's none, and
   * while it's saved.
   */
  step: (type: "undo" | "redo") => T | null;
  steps: { undo: boolean; redo: boolean };
  /** Where the person has to go before the API takes their session again. */
  refusal: Refusal | null;
  /** The take in use, when it isn't the one this started from and is still to be opened; null otherwise. */
  newer: number | null;
  /** Why it can't be saved as things are: what it's changed in is away or gone. */
  gone: Gone | null;
  /** The project's jobs that haven't finished, also while the page isn't loaded again as one of them has. */
  jobs: Job[];
  openNewer: () => void;
  /** The page is being loaded again for the newer one. */
  opening: boolean;
  /** What saving the record as it is now would do: null while that's asked, "unknown" when it couldn't be found out. */
  check: C | "unknown" | null;
  /** A save is under way, and why the last one of what's here now failed. */
  pending: boolean;
  refused: string | undefined;
  form: {
    onSubmit: (event: FormEvent) => void;
    onKeyDown: (event: Pressed) => void;
    noValidate: true;
    autoComplete: "off";
  };
};

/**
 * What's changed by hand on a page of its own and saved as a new take, such as a scene's staging or a place's set: its
 * changes, to take back and make again; what saving them would do, asked as they stop; and the save itself. Whatever goes
 * wrong is said on the page, which stays, with what's been changed.
 *
 * saved: what the page was loaded with, its record (recordOf) and what there is to draw of it, which says the take. A
 * job, or another tab, can put another in use while this is open: an untouched page goes on from that one, and one with
 * changes says so and offers it. Where no job tells of it, asking what saving does (check) finds it out, and a save
 * before that is refused, so nothing is saved over a take that wasn't told of; it's loaded only once the person opens it,
 * since the page may then lead elsewhere. jobs: the project's unfinished ones. there: asks whether what this started
 * from is still there, before the page is loaded again under changes, and whether the page would lead elsewhere all the
 * same (leads). action: saves it, and leads to another page.
 */
export function useHandEdits<T extends object, S extends { parts: { take: number } }, C extends { take: number | null }>({
  projectId,
  saved,
  recordOf,
  jobs,
  check,
  there,
  action,
}: {
  projectId: string;
  saved: S;
  recordOf: (saved: S) => T;
  jobs: Job[];
  check: (record: T) => Promise<C | { refusal: Refusal } | null>;
  there: (started: S) => Promise<{ gone: Gone | null; leads?: boolean } | { refusal: Refusal } | null>;
  action: (state: FormSaveState, sent: Sent<T>) => Promise<FormSaveState>;
}): HandEdits<T, S, C> {
  const [started, setStarted] = useState(saved);
  const [edits, edit] = useReducer(history<T>, recordOf(saved), historyOf<T>);
  const record = edits.present;
  const unsaved = !sameValue(recordOf(started), record);
  // What a page that led elsewhere would lose: what isn't saved, and what was taken back and can be made again.
  const atStake = unsaved || edits.future.length > 0;
  const nowAtStake = useRef(atStake);
  useEffect(() => {
    nowAtStake.current = atStake;
  }, [atStake]);
  const { refusal, turnAway, jobs: unfinished } = useLiveJobs(projectId, jobs, true, async () => !atStake || look());
  const [state, dispatch, pending] = useFormSave(projectId, action, { turnAway });
  const router = useRouter();
  // What's changed is gone from under the page: why it can't be saved. missed: a job moved on while nothing was heard of
  // it, so the page isn't loaded again yet.
  const [gone, setGone] = useState<Gone | null>(null);
  const [missed, setMissed] = useState(false);
  /**
   * Whether the page can be loaded again: looked for first, since a page whose subject isn't there leads elsewhere, and
   * what's changed would go with it. So would it when the subject is there, but the page would show another one (leads):
   * it stays as it is then, and can be saved.
   */
  async function look(): Promise<boolean> {
    const answer = await there(started).catch(() => null);
    const refused = answer ? "refusal" in answer && answer.refusal : await sessionRefusal(projectId);
    if (refused) turnAway(refused);
    const found = answer && "gone" in answer ? answer.gone : undefined;
    setMissed(found === undefined);
    if (found !== undefined) setGone(found);
    // By what there is to lose once it's answered: a change can have been made again meanwhile.
    const stays = found === null && !(answer && "leads" in answer && answer.leads);
    return stays || (found !== undefined && !nowAtStake.current);
  }
  // Loading the page anew for the newer take, which the person gave up what's here for.
  const [opening, setOpening] = useState(false);
  useLeaveWarning(unsaved && !opening, { saving: pending });
  useEffect(() => {
    if (!opening) return;
    window.location.reload();
    // Still here, the person may have stopped the load: everything's as it was then.
    const timer = setTimeout(() => setOpening(false), 1000);
    return () => clearTimeout(timer);
  }, [opening]);
  const replaced = !sameValue(recordOf(started), recordOf(saved));
  // The take in use, when it isn't the one this page was loaded with: what the last check said.
  const [lastTold, setLastTold] = useState<{ page: S; take: number } | null>(null);
  const otherTake = lastTold?.page === saved && lastTold.take !== saved.parts.take ? lastTold.take : null;
  function open(next: S) {
    setStarted(next);
    edit({ type: "reset", draft: recordOf(next) });
  }
  // Only as one arrives, so taking back the last change later doesn't put another take in place.
  const [loaded, setLoaded] = useState(saved);
  if (saved !== loaded) {
    setLoaded(saved);
    // It was there to load.
    setGone(null);
    setMissed(false);
    if (replaced && !unsaved) open(saved);
    // The same record with something else to draw of it, such as a staging in another set, or other pictures on the walls.
    else if (!replaced && !sameValue(started.parts, saved.parts)) setStarted({ ...started, parts: saved.parts });
  }

  // What saving would do, asked once the changes have stopped for a moment, and one question at a time: the actions of a
  // page run one after another, so "Save" would wait for every one asked. Only the answer about what's here now is told,
  // and about the project as the page has it: it's asked again once the page is loaded again (saved is then a new
  // object), since what's out of date already has changed, and after a save that was refused (state), which may say why.
  const [checked, setChecked] = useState<{ of: T; page: S; after: FormSaveState; found: C | null } | null>(null);
  const [asking, setAsking] = useState(false);
  const known = checked?.of === record && checked.page === saved && checked.after === state;
  const ask = useEffectEvent(async () => {
    setAsking(true);
    const answer = await check(record).catch(() => null);
    const refused = answer ? "refusal" in answer && answer.refusal : await sessionRefusal(projectId);
    setAsking(false);
    if (refused) return turnAway(refused);
    const found = answer && !("refusal" in answer) ? answer : null;
    setChecked({ of: record, page: saved, after: state, found });
    if (typeof found?.take === "number") setLastTold({ page: saved, take: found.take });
    if (found?.take === null) setGone("away");
    // The API answers again, or there's a take in use again.
    else if (found && (gone !== null || missed) && (await look())) router.refresh();
  });
  // Once it's looked for and there, or for a page with nothing to lose, the page is loaded again.
  // One question at a time, or "Save" would wait for them all.
  const looking = useRef(false);
  const again = useEffectEvent(async () => {
    if (document.visibilityState !== "visible" || looking.current) return;
    looking.current = true;
    const load = await look();
    looking.current = false;
    if (load) router.refresh();
  });
  const away = gone !== null || missed;
  useEffect(() => {
    if (!away) return;
    // With nothing to lose any more, it leads wherever it leads now.
    if (!atStake) void again();
    // As the person comes back, who may have put it back in another tab.
    const back = () => void again();
    window.addEventListener("focus", back);
    document.addEventListener("visibilitychange", back);
    // A job has moved on, which what the page says of it waits for.
    const timer = missed && refusal === null ? setInterval(back, ASK_AGAIN_AFTER) : undefined;
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", back);
      document.removeEventListener("visibilitychange", back);
    };
  }, [atStake, away, missed, refusal]);
  useEffect(() => {
    if (!unsaved || known || asking || refusal !== null) return;
    const timer = setTimeout(() => void ask(), CHECK_AFTER);
    return () => clearTimeout(timer);
  }, [record, saved, unsaved, known, asking, refusal]);

  // What the last save said is about what it sent.
  const [sent, setSent] = useState<T | null>(null);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    setSent(record);
    // Over the take in use as far as this page knows, which it says so of when that isn't the one it started from (newer).
    startTransition(() => dispatch({ record, take: otherTake ?? saved.parts.take }));
  }

  return {
    record,
    started,
    unsaved,
    change: (draft, gesture) => edit({ type: "change", draft, gesture }),
    gesture: edits.gesture,
    before: (gesture) => (edits.gesture === gesture ? edits.past.at(-1)! : record),
    step(type) {
      const next = pending ? null : type === "undo" ? edits.past.at(-1) : edits.future[0];
      if (!next) return null;
      edit({ type });
      return next;
    },
    steps: { undo: edits.past.length > 0, redo: edits.future.length > 0 },
    refusal,
    jobs: unfinished,
    gone: atStake ? gone : null,
    newer: replaced || otherTake !== null ? (otherTake ?? saved.parts.take) : null,
    openNewer: () => (otherTake === null ? open(saved) : setOpening(true)),
    opening,
    check: known ? (checked.found ?? "unknown") : null,
    pending,
    refused: sent === record && !pending ? state?.error : undefined,
    form: {
      onSubmit: submit,
      // Enter in a field, a slider too, would press "Save".
      onKeyDown: (event) => event.key === "Enter" && event.target instanceof HTMLInputElement && event.preventDefault(),
      noValidate: true,
      autoComplete: "off",
    },
  };
}

/** Undo and redo with the keyboard, from anywhere on the page but a field, which undoes its own typing. */
export function useUndoKeys(step: (type: "undo" | "redo") => void) {
  const shortcut = useEffectEvent((event: KeyboardEvent) => {
    const typing = (event.target as Element).closest?.(
      "textarea, input:not([type=range], [type=color], [type=radio], [type=checkbox]), dialog",
    );
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "z" || typing) return;
    event.preventDefault();
    step(event.shiftKey ? "redo" : "undo");
  });
  useEffect(() => {
    const pressed = (event: KeyboardEvent) => shortcut(event);
    window.addEventListener("keydown", pressed);
    return () => window.removeEventListener("keydown", pressed);
  }, []);
}

/** Gives something the focus once the page is drawn again, when what had it is gone: Undo can take it away. */
export function focusIfLost(to: () => HTMLElement | null) {
  requestAnimationFrame(() => {
    if (document.activeElement === document.body) to()?.focus({ preventScroll: true });
  });
}
