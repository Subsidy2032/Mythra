"use client";

import { useState } from "react";

import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { useGuest } from "@/components/demo";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";
import { useNumbering } from "@/components/numbering";
import { scenePlace } from "@/lib/numbering";
import { andList } from "@/lib/project-form";
import { EDITS_WAIT, MAKING, toMakeTitle } from "@/lib/scene-board";
import { lengthNote } from "@/lib/scene-length";
import type { Offer } from "@/lib/step-offer";
import { capitalized } from "@/lib/workflow";

import { makeReferences } from "../../actions";
import { useRun } from "../../use-run";
import { removeScene, runScene, saveDirection } from "./actions";
import { MakeButton } from "./make-button";
import styles from "./scene.module.css";

const VIDEOS_COST =
  "Videos cost the most, and a line that comes out longer than its clip makes the clip longer, which costs more.";

// What a run goes on to once it has written the script, whose shots aren't known until then.
const UNWRITTEN = {
  everything:
    "The script comes first; then each of its shots gets a voice. Its keyframes and videos, which cost the most, wait " +
    "for the reference images of who and what they show: those that aren't made yet, you make and check, then run it " +
    "again; a shot whose images are all made goes on to its video in this run. What the shots cost isn't in the price, " +
    "since they aren't written yet.",
  butVideos:
    "The script comes first; then each of its shots gets a voice. Its keyframes wait for the reference images of who " +
    "and what they show: those that aren't made yet, you make and check, then run it again. What the shots cost isn't " +
    "in the price, since they aren't written yet.",
};

/** The bible's outputs of one kind that a scene waits for (see SceneHeader's images and sets). */
type ToMake = {
  offer: Offer | null;
  making: boolean;
  refused: { count: number; why: string } | null;
};

/**
 * What a run of the scene makes, by step, with what one take of each costs, and what that comes to, as a sentence
 * (total); the same for what it may go on to make after those (mayMake and mayCost; see runMayMake); price: what it all
 * comes to at most;
 * waiting: the outputs it stops before, since they need the user first; refused: those their steps refuse to make as
 * the scene is now, which it leaves out, and why. A cost is "" for what's made without a model.
 */
export type RunList = {
  makes: { label: string; count: number; cost: string }[];
  total: string;
  mayMake: { label: string; count: number; cost: string }[];
  mayCost: string;
  price: string;
  waiting: { output: string; needs: string }[];
  refused: { outputs: string; reason: string }[];
};

/**
 * The scene's number and direction (what happens in it, which the script is written from) with about how long it
 * should run (targetSeconds) against how long its shots run as planned (plannedSeconds, null without a script), the
 * button that runs everything that can run, and deleting the scene. everything: what a run makes. butVideos: what one
 * that leaves out the shots' videos, and what's made from them, makes. videos: whether a run makes the videos: "asked"
 * when it comes to some shot's first one and has anything else to make, since they cost the most and the scene can be
 * previewed without them; "left" out when some shot has none and the run would list none; "made" otherwise (see
 * videosOfRun). previewFirst: the videos are what's left to make, so the dialog says to preview the
 * scene before paying for them. scriptAgain: the run writes the scene's script again. staged: what's said of
 * the scene's stagings before a run (stagingNotes). costs: what the scene has cost and
 * is expected to, and how that was worked out.
 * scripted: the scene has a script, so a run's list counts its shots' outputs. images: the reference images the
 * scene's outputs wait for, which a run doesn't make: those "Make the reference images" makes, asking first when that
 * costs (offer, null when the scene waits for none; see MakeButton), whether others are queued or being made already,
 * and how many their step refuses to make as the scene is now, with why (refused). sets: the same for the sets of a
 * project staged in 3D ("Make the sets"), which are made from their locations' images. shotsWaiting: the shots whose
 * outputs wait for them, with their names.
 * stalled: some of what's left waits, so with nothing a run can make, it isn't all done. running: one of the scene's
 * jobs hasn't finished. busy: a script is being written, so edits wait. making: one of the scene's outputs is being
 * made, so deleting the scene waits. trashDays: how long it can be restored once it's deleted.
 */
export function SceneHeader({
  projectId,
  scene,
  busy,
  direction,
  targetSeconds,
  plannedSeconds,
  everything,
  butVideos,
  videos,
  previewFirst,
  scriptAgain,
  staged,
  costs,
  images,
  sets,
  shotsWaiting,
  stalled,
  scripted,
  running,
  making,
  trashDays,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  direction: string | null;
  targetSeconds: number | null;
  plannedSeconds: number | null;
  everything: RunList;
  butVideos: RunList;
  videos: "asked" | "left" | "made";
  previewFirst: boolean;
  scriptAgain: boolean;
  staged: string[];
  costs: { text: string; note: string };
  images: ToMake;
  sets: ToMake;
  shotsWaiting: { shot: string; images: string[] }[];
  stalled: boolean;
  scripted: boolean;
  running: boolean;
  making: boolean;
  trashDays: number;
}) {
  const names = useNames();
  // A guest's projects are deleted before the trash is emptied, so they're told no days.
  const guest = useGuest();
  // Its place among the project's scenes, which is how people number it.
  const numbering = useNumbering();
  const place = scenePlace(numbering, scene);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(direction ?? "");
  const [targetDraft, setTargetDraft] = useState(targetSeconds === null ? "" : String(targetSeconds));
  const length = lengthNote(plannedSeconds, targetSeconds);
  const { pending, error, run } = useRun();
  // Since the question of what to run was opened: whether it left out the videos, whether it offered them, and whether
  // the person chose everything. What's left out or offered stays so, and what's chosen is only theirs to change, whatever
  // the page learns while the question is open (a job ends, and it loads again): a run that was to leave out the videos
  // never makes them.
  const [left, setLeft] = useState(false);
  const [offered, setOffered] = useState(false);
  const [choseAll, setChoseAll] = useState(false);
  if (videos !== "made" && !left) setLeft(true);
  if (videos === "asked" && !offered) setOffered(true);
  const leavingVideos = left && !choseAll;
  const { makes, total, mayMake, mayCost, waiting } = leavingVideos ? butVideos : everything;
  // Left out without a choice, the videos that can't be made are named all the same.
  const { refused } = leavingVideos && offered ? butVideos : everything;
  // Whether there's anything for a run to make now, as it would be asked for.
  const runnable = (videos === "left" ? butVideos : everything).makes.length > 0;
  const toMake = images.offer?.outputs ?? [];
  const count = toMake.length;
  const checkImages = `Check each and choose a take before running the ${names.scene}: running it doesn't make them.`;
  const imagesTitle = toMakeTitle(
    { ...images, toMake },
    "The reference images",
    `Makes ${count === 1 ? "the reference image" : `${count} reference images`} the ${names.scene} waits for (` +
      `${andList(toMake.map(({ name }) => name))})${images.offer?.price ? `, ${images.offer.price}` : ""}. ${checkImages}`,
  );
  const setsToMake = sets.offer?.outputs ?? [];
  const setCount = setsToMake.length;
  const whatSets =
    `a simple 3D model of the place, from its reference images. Check it from above before staging the ${names.scene}.`;
  const setsTitle = toMakeTitle(
    { ...sets, toMake: setsToMake },
    "The sets",
    `Makes ${setCount === 1 ? "the set" : `${setCount} sets`} the ${names.scene} is staged in ` +
      `(${andList(setsToMake.map(({ name }) => name))})${sets.offer?.price ? `, ${sets.offer.price}` : ""}: ${whatSets}`,
  );
  const makeImages = ({ outputs, model }: Offer) =>
    run(() => makeReferences(projectId, scene, model, outputs.map(({ step, target }) => ({ step, target }))));

  // Why there's nothing to run, though some of it isn't made.
  const [refusedNow] = everything.refused;
  const stalledTitle = refusedNow
    ? `${refusedNow.outputs} can't be made as the ${names.scene} is now: ${refusedNow.reason}`
    : "What's left waits for reference images, or for you";
  // What a run would leave for the videos, such as the subtitles, can still be made by itself.
  const alone = everything.makes.map(({ label }) => label);

  return (
    <header className={styles.header}>
      <div className={styles.heading}>
        <p className={controls.eyebrow}>{capitalized(names.scene)} {String(place).padStart(2, "0")}</p>
        {editing ? (
          <form
            className={`${styles.directionForm} ${controls.fields}`}
            onSubmit={(event) => {
              event.preventDefault();
              run(() => saveDirection(projectId, scene, draft, targetDraft), () => setEditing(false));
            }}
          >
            <label>
              What happens in this {names.scene}? <span className={controls.optional}>optional</span>
              <textarea dir="auto" value={draft} onChange={(event) => setDraft(event.target.value)} rows={3} autoFocus />
            </label>
            <label>
              About how long, in seconds? <span className={controls.optional}>optional</span>
              <input value={targetDraft} onChange={(event) => setTargetDraft(event.target.value)} inputMode="numeric" />
            </label>
            <p className={controls.hint}>The script is written from these, so changing them puts the script out of date.</p>
            <div className={styles.directionActions}>
              <button type="button" className={controls.secondary} onClick={() => setEditing(false)}>
                Cancel
              </button>
              <button type="submit" className={controls.primary} disabled={pending || busy} title={busy ? EDITS_WAIT : undefined}>
                {pending ? "Saving…" : "Save direction"}
              </button>
            </div>
          </form>
        ) : (
          <>
            <h1 className={direction ? undefined : styles.muted} dir="auto">
              {direction ?? `The story goes on from the ${names.scenes} before.`}
            </h1>
            {length && (
              <p className={length.offTarget ? `${styles.length} ${styles.offTarget}` : styles.length}>
                {length.text}
                {length.offTarget && " — edit the script's shot lengths, or write it again"}
              </p>
            )}
            <button
              type="button"
              className={styles.link}
              onClick={() => {
                setDraft(direction ?? "");
                setTargetDraft(targetSeconds === null ? "" : String(targetSeconds));
                setEditing(true);
              }}
            >
              {direction ? "Change direction" : "Give it a direction"}
            </button>
          </>
        )}
        <p className={styles.costs} title={costs.note}>
          {costs.text}
        </p>
        {error && (
          <p className={controls.error} role="alert">
            {error}
          </p>
        )}
      </div>

      <div className={styles.headerActions}>
        <ConfirmDialog
          title={`Delete ${names.scene} ${place}?`}
          confirm="Delete"
          onConfirm={() => run(() => removeScene(projectId, scene))}
          trigger={(open) => (
            <button type="button" className={controls.secondary} onClick={open} disabled={busy || making} title={busy ? EDITS_WAIT : making ? MAKING : undefined}>
              Delete
            </button>
          )}
        >
          <p>
            It goes to the {names.project}&apos;s trash with its script, shots and every take made for it. You can restore
            it from the {names.project}&apos;s page
            {guest ? "." : ` for ${trashDays} days; after that it's deleted for good.`}
          </p>
          {(running || place < numbering.length) && (
            <p>
              {running && "What's queued in it is cancelled. "}
              {place < numbering.length && `The ${names.scenes} after it move up one.`}
            </p>
          )}
        </ConfirmDialog>
        <MakeButton
          offer={count > 0 || images.making || images.refused ? images.offer : null}
          question="Make the reference images?"
          note={checkImages}
          make={makeImages}
          className={controls.secondary}
          title={imagesTitle}
          disabled={pending}
        >
          <Icon name="image" size={16} />
          {!count && images.making ? "Making the reference images…" : "Make the reference images"}
        </MakeButton>
        <MakeButton
          offer={setCount > 0 || sets.making || sets.refused ? sets.offer : null}
          question="Make the sets?"
          note={`${setCount === 1 ? "It's" : "Each is"} ${whatSets}`}
          make={makeImages}
          className={controls.secondary}
          title={setsTitle}
          disabled={pending}
        >
          <Icon name="location" size={16} />
          {!setCount && sets.making ? "Making the sets…" : "Make the sets"}
        </MakeButton>
        <ConfirmDialog
          title={`Run ${names.scene} ${place}?`}
          confirm="Run"
          cancel="Not now"
          danger={false}
          onConfirm={() =>
            run(() =>
              runScene(projectId, scene, { action: "run_all", ...(leavingVideos && { without_picture: true }) }),
            )
          }
          trigger={(open) => (
            <button
              type="button"
              className={controls.primary}
              onClick={() => {
                setLeft(videos !== "made");
                setOffered(videos === "asked");
                setChoseAll(false);
                open();
              }}
              disabled={running || !runnable || pending}
              title={
                !running && !runnable && stalled
                  ? `${stalledTitle}${alone.length ? `. ${andList(alone)}: made with the videos, or with ▶` : ""}`
                  : undefined
              }
            >
              <Icon name="play" size={16} />
              {running ? "Running…" : runnable || stalled ? `Run ${names.scene}` : "All done"}
            </button>
          )}
        >
          {offered && (
            <fieldset className={styles.runChoice}>
              <legend>What to make</legend>
              {[
                { label: "Everything but the videos", all: false, price: butVideos.price, shots: "without their videos" },
                { label: "Everything", all: true, price: everything.price, shots: "with their videos" },
              ].map(({ label, all, price, shots }) => (
                <label key={label}>
                  <input
                    type="radio"
                    name="run"
                    checked={choseAll === all}
                    onChange={() => setChoseAll(all)}
                    // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
                    autoComplete="off"
                  />
                  <span className={styles.runWhat}>
                    <span>{label}</span>{" "}
                    <span className={styles.runPrice}>
                      {[price, !scripted && `its shots ${shots}`].filter(Boolean).join(", plus ")}
                    </span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {makes.length > 0 ? (
            <>
              <p>
                This makes, step by step,{" "}
                {leavingVideos
                  ? "what isn't made yet or is out of date, but for the videos and what's made from them:"
                  : "everything that isn't made yet or is out of date:"}
              </p>
              <ul className={styles.summary}>
                {makes.map(({ label, count, cost }) => (
                  <li key={label}>
                    <span>{label}</span>
                    <span>{count}</span>
                    <span className={styles.summaryCost}>{cost}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            !mayMake.length && <p>{leavingVideos ? "Everything but the videos is made." : "Nothing is left to make."}</p>
          )}
          {total && <p>{total}</p>}
          {staged.map((note) => (
            <p key={note} data-testid="run-staging" dir="auto">
              {note}
            </p>
          ))}
          {mayMake.length > 0 && (
            <>
              <p>
                {makes.length ? "It may go on to make these too" : "Nothing can be made yet, but it may go on to make these"},
                once what they&apos;re made from is made: what that puts out of date,
                {!leavingVideos && " sound effects you removed from a clip that's made again,"} and what waits for
                reference images or sets being made now, which it won&apos;t wait for you to check:
              </p>
              <ul className={styles.summary} aria-label="It may also make">
                {mayMake.map(({ label, count, cost }) => (
                  <li key={label}>
                    <span>{label}</span>
                    <span>{count}</span>
                    <span className={styles.summaryCost}>{cost}</span>
                  </li>
                ))}
              </ul>
              {mayCost && <p>{mayCost}</p>}
            </>
          )}
          {scriptAgain && (
            <p>The script is written again, and the new one can have other shots, so the price can differ.</p>
          )}
          {shotsWaiting.length > 0 && (
            <>
              <p>
                It leaves out these shots, and what&apos;s made from them, since running the {names.scene} doesn&apos;t
                make the reference images they wait for. If you make those while it runs, it goes on to these shots
                without waiting for you to check them{leavingVideos ? ", but not to their videos" : ", videos included"}:
              </p>
              <ul className={styles.waitingOnYou}>
                {shotsWaiting.map(({ shot, images }) => (
                  <li key={shot}>
                    <span>{shot}</span> {andList(images)}
                  </li>
                ))}
              </ul>
            </>
          )}
          {waiting.length > 0 && (
            <>
              <p>It stops before these, and what&apos;s made from them, until you do what they need:</p>
              <ul className={styles.waitingOnYou}>
                {waiting.map(({ output, needs }) => (
                  <li key={output}>
                    <span>{output}</span> {needs}
                  </li>
                ))}
              </ul>
            </>
          )}
          {refused.length > 0 && (
            <>
              <p>
                These can&apos;t be made as the {names.scene} is now. The run leaves them, and what&apos;s made from
                them, out, unless something it makes changes that:
              </p>
              <ul className={styles.waitingOnYou}>
                {refused.map(({ outputs, reason }) => (
                  <li key={reason}>
                    <span>{outputs}</span> {reason}
                  </li>
                ))}
              </ul>
            </>
          )}
          {!scripted && <p>{leavingVideos ? UNWRITTEN.butVideos : UNWRITTEN.everything}</p>}
          {previewFirst && !leavingVideos && (
            <p>
              To check the timing before paying for the videos, preview the {names.scene} first: it plays without them.
            </p>
          )}
          {leavingVideos && (
            <p>
              Then preview the {names.scene}: it plays without its videos, so you can check the timing, and fix the script
              while that&apos;s cheap. Run it again for the videos.
            </p>
          )}
          <p>
            {scripted && !leavingVideos && `${VIDEOS_COST} `}
            The run stops as soon as making something fails; what can&apos;t be made as the {names.scene} is, it leaves
            out and names at the end.
          </p>
        </ConfirmDialog>
      </div>
    </header>
  );
}
