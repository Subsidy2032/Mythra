"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useTimeZone } from "@/components/local-date";
import { ModelOptions } from "@/components/model-options";
import { useNames } from "@/components/names";
import { StateBadge } from "@/components/state-badge";
import type {
  ApiModelChoice,
  CropBox,
  FoundCrop,
  LocationParts,
  Model,
  OutputCosts,
  Script,
  Slot,
  SlotStatus,
  FoundSpeaker,
  SpeakerMark,
  StepInfo,
  Take,
  TakeInput,
} from "@/lib/api";
import { describeSpent, formatCost, startNote } from "@/lib/costs";
import { centred, moved, resized, sameBox } from "@/lib/crop";
import { modelKey, modelRef, sizeError } from "@/lib/project-form";
import {
  EDITS_WAIT,
  LEFT_OUT_WAITS,
  needsWork,
  ofBible,
  outOfDateNotice,
  outputKey,
  takeNotices,
  type CellState,
  type OutOfDate,
  type ReferenceParts,
} from "@/lib/scene-board";
import { pointIn } from "@/lib/speaker";
import type { Viewpoint } from "@/lib/stage-room";
import { comparable, describeTake } from "@/lib/takes";

import { CompareTakes } from "./compare-takes";
import {
  changeOutputTake,
  changeScriptTake,
  chooseModel,
  cropOutputTake,
  chooseTake,
  keepTake,
  makeTake,
  pinSeed,
  saveSettings,
  uploadOutputTake,
  type Output,
} from "./take-actions";
import { ReferenceName } from "./reference-name";
import { RoomView } from "./room-view";
import { ScriptChangeForm, type ScriptChangeInfo } from "./script-change";
import styles from "./take-drawer.module.css";
import { useRun } from "./use-run";

/**
 * The takes of one output, beside the page (which the URL's ?output= opens): the take looked at, every take with how
 * it was made, and what can be done: compare them beside each other (CompareTakes), use another take, make one (or
 * another), upload one, keep an out-of-date one as it is, and pin the seed. Closing it goes to closeHref, the page
 * without it. status: where the output stands, as the API says (its message, whether it's ready, what it needs from the
 * user, which stops a take being made); state: as the page shows it, with the jobs. madeFrom: by take, what the model
 * made it from, for the takes that recorded it.
 * costs: what each take cost, what the output cost in all, and what another take costs. outOfDate: what another take
 * puts out of date once it's in use; outOfDateBy: the same for each take that isn't in use, which keeps what was made
 * from it. Both are said under the takes' buttons, and outOfDate by the change form and the crop too.
 * urls: each take's file; poster: the image a video is shown by; tall: the project's pictures are upright. generates:
 * whether the model can make it (a must-match prop's image can only be uploaded); mustMatch: whether it's a
 * must-match prop's image. change: for an image or a video, what changing a take by describing the change needs and
 * does (see ChangeInfo); null for other outputs. scriptChange: for a scene's script, what changing a take of it needs
 * (see ScriptChangeForm); null for other outputs. models: those that can run of the
 * step's model type (none for a step made without one); model: the one the project's step uses. seedable: whether the step's model takes a seed; seed: the one the next run uses, if any,
 * with where it comes from (inherited, when it isn't the output's own). busy: a script is being written, so edits wait;
 * they wait while this output is being made too (state), since its run would undo them. neededWaits: why turning the
 * output on or off waits besides, or null (placesWait, for a staging).
 * speakerPicture: for an output whose step has the speaker setting (lip sync), the picture the speaker is marked on
 * (the shot's keyframe in use, or for a shot without one, its video's); undefined for other outputs. foundSpeaker:
 * where lip sync finds the speaker on that picture by their reference images, or null when it couldn't be asked.
 * crop: for the keyframe of a shot cropped out of another's, the keyframe it's cut out of and where (see CropInfo);
 * undefined for other outputs. cropping: for a shot's keyframe or end frame, what cropping a take of it into a new
 * take needs and does (see CroppingInfo); undefined for other outputs. views: for a set or a staging, the pictures of
 * its take in use; for a staged shot's plate and keyframe, the shot's view in the staging; none for other outputs.
 * byHand: for those two, where the shot's camera is moved by hand, and for a set, where it's changed by hand (href, and
 * what the link there says); null for the rest. room: for a set, what there is to draw of its
 * take in use, to look round it; null for other outputs, and where that couldn't be read. accept: the extensions of the
 * files that can be uploaded as a take of it; maxUploadBytes: the largest such file for this output, in bytes, and uploadHint: the
 * sentence under the field that says so (uploadLimit); null when the API doesn't say.
 */
export function TakeDrawer({
  projectId,
  output,
  step,
  title,
  status,
  state,
  leftOut,
  waitsFor,
  slot,
  costs,
  outOfDate,
  outOfDateBy,
  madeFrom,
  urls,
  poster,
  tall,
  closeHref,
  busy,
  neededWaits = null,
  generates,
  mustMatch,
  change,
  scriptChange = null,
  views = [],
  room = null,
  byHand = null,
  models,
  model,
  seedable,
  seed,
  maxSeed,
  speakerPicture,
  foundSpeaker,
  crop,
  cropping,
  accept,
  maxUploadBytes,
  uploadHint,
}: {
  projectId: string;
  output: Output;
  step: StepInfo;
  title: string;
  status: SlotStatus;
  state: CellState;
  // A run going on leaves the output out, so its takes aren't changed or cropped meanwhile (leftOutOfRun).
  leftOut: boolean;
  waitsFor: ({ key: string } & ReferenceParts)[];
  slot: Slot;
  costs: OutputCosts;
  outOfDate: OutOfDate | null;
  outOfDateBy: Record<number, OutOfDate | null>;
  madeFrom: Record<number, MadeFrom | null>;
  urls: Record<number, string>;
  poster: string | null;
  tall: boolean;
  closeHref: string;
  busy: boolean;
  neededWaits?: string | null;
  generates: boolean;
  mustMatch: boolean;
  change: ChangeInfo | null;
  scriptChange?: ScriptChangeInfo | null;
  views?: LayoutView[];
  room?: SetRoom | null;
  byHand?: ByHand | null;
  models: Model[];
  model: ApiModelChoice | null;
  seedable: boolean;
  seed: SeedInUse;
  maxSeed: number;
  speakerPicture?: SpeakerPicture;
  foundSpeaker?: FoundSpeaker | null;
  crop?: CropInfo;
  cropping?: CroppingInfo;
  accept: string[];
  maxUploadBytes: number | null;
  uploadHint: string | null;
}) {
  const { message, needs, ready } = status;
  const needed = needsWork(status.state);
  // Turned off by the user: only turning it back on, and looking at its takes, are left.
  const off = status.state === "skipped";
  // A run failed at making another take, so the one in use can be kept instead. It may be out of date as well, which a
  // failed output doesn't say, so the button does. Not when that take is what's wrong
  // (a failed output without an error on its slot), which keeping it can't put right.
  const redoFailed = state === "failed" && slot.error !== null && slot.selected !== null;
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const { pending, error, run } = useRun();
  // The field of the file to upload, and why the file chosen was too large to send, until another is chosen.
  const uploadField = useRef<HTMLInputElement>(null);
  const [tooLarge, setTooLarge] = useState<string | null>(null);
  // The take looked at: the one in use, or the last while none is (it's turned off), until another is chosen; a new one
  // in use is looked at when it comes.
  const inUseOrLast = slot.selected ?? slot.takes.at(-1)?.number ?? null;
  const [looked, setLooked] = useState(inUseOrLast);
  const [lastSelected, setLastSelected] = useState(slot.selected);
  if (slot.selected !== lastSelected) {
    setLastSelected(slot.selected);
    setLooked(inUseOrLast);
  }
  const take = slot.takes.find((each) => each.number === looked) ?? null;
  const made = take && madeFrom[take.number];
  // Whether its takes are shown beside each other, over the panel.
  const [comparing, setComparing] = useState(false);
  const timeZone = useTimeZone();
  const describe = (each: Take) => describeTake(each, outputKey(output), costs, timeZone, crop?.source);
  const making = state === "queued" || state === "making";
  const { per_take: perTake, spent } = costs.output;
  // Of the take looked at, which is the one that's changed.
  const changeCost = costs.changes.find((each) => each.take === looked);
  const changePrice = changeCost ? startNote("a change", changeCost, costs.currency) : "";

  // The words of a script's change, gone to at once when the panel was opened to change one shot.
  const changeWords = useRef<HTMLTextAreaElement>(null);
  const forShot = !!scriptChange?.shot;
  useEffect(() => {
    if (dialog.current?.open) return;
    dialog.current?.showModal();
    // Once it's open, since opening moves the focus itself.
    if (!forShot) return;
    changeWords.current?.focus({ preventScroll: true });
    changeWords.current?.form?.scrollIntoView();
    // Under a long list of rules the take was written before, they're further down.
    changeWords.current?.scrollIntoView({ block: "nearest" });
  }, [forShot]);

  /** Whether the file in the upload field can be sent; one too large is said and taken out of the field. */
  function fits(field: HTMLInputElement): boolean {
    const chosen = field.files?.[0];
    const problem = chosen && maxUploadBytes !== null ? sizeError(chosen, maxUploadBytes) : null;
    if (problem) field.value = "";
    setTooLarge(problem);
    return !problem;
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    // A browser can put a file back in the field without the change the field's own check hears of, so the file is
    // checked again as it's sent.
    if (!fits(uploadField.current!)) return;
    const data = new FormData(form);
    run(async () => {
      const result = await uploadOutputTake(projectId, output, step.media, data);
      if (!result?.error) form.reset();
      return result;
    });
  }

  const editsWait = busy || state === "making";
  const busyTitle = busy ? EDITS_WAIT : state === "making" ? "Wait until the take being made is done" : undefined;
  // What using the take looked at, and another take, put out of date: said under the buttons before one is pressed.
  const using = take && take.number !== slot.selected ? outOfDateBy[take.number] : null;
  // Not before there's a first take: what it goes into waits for it.
  const how = generates ? (step.uploadable ? "Making or uploading" : "Making") : step.uploadable ? "Uploading" : null;
  const notices = takeNotices(
    take && using ? { take: take.number, outOfDate: using } : null,
    how && outOfDate && slot.takes.length > 0 ? { how, outOfDate } : null,
  );
  return (
    <>
      <dialog
        ref={dialog}
        className={styles.drawer}
        aria-labelledby="take-drawer-title"
        onClose={() => router.replace(closeHref, { scroll: false })}
        // A click on the backdrop targets the dialog itself.
        onClick={(event) => event.target === event.currentTarget && dialog.current?.close()}
      >
        <div className={styles.panel}>
          <header className={styles.header}>
            <div>
              <p className={controls.eyebrow}>{step.label}</p>
              <h2 id="take-drawer-title">{title}</h2>
            </div>
            <button type="button" className={styles.close} onClick={() => dialog.current?.close()} aria-label="Close">
              ×
            </button>
          </header>

          <div className={styles.state}>
            <StateBadge state={state} />
            {waitsFor.length > 0 && state === "waiting" ? (
              // In place of the message about the missing take, which names the image by its ID.
              <p>
                {/* A set is no scene's either, so there's no run to speak of. */}
                It waits for reference images
                {output.target.scene !== null && <>, which running the scene doesn&apos;t make</>}:{" "}
                {waitsFor.map(({ key, name, label }, index) => (
                  <span key={key}>
                    {index > 0 && ", "}
                    <Link href={`?output=${key}`} scroll={false}>
                      <ReferenceName name={name} label={label} />
                    </Link>
                  </span>
                ))}
                .
              </p>
            ) : (
              message && <p>{message}</p>
            )}
            {needs && <p>{needs}.</p>}
            {!message && !needs && !waitsFor.length && state === "waiting" && <p>It waits for what it&apos;s made from to be done.</p>}
          </div>

          {step.settings.includes("needed") && (
            <NeededToggle
              label={step.label}
              of={step.scope === "place" ? "staging" : ofBible(output.target) ? "set" : "shot"}
              needed={status.settings.needed ?? true}
              disabled={pending || editsWait || neededWaits !== null}
              title={busyTitle ?? neededWaits ?? undefined}
              onChange={(on) => run(() => saveSettings(projectId, output, { ...slot.settings, needed: on }))}
            />
          )}

          {speakerPicture !== undefined && !off && (
            <SpeakerMarker
              picture={speakerPicture}
              mark={slot.settings.speaker ?? null}
              found={foundSpeaker ?? null}
              disabled={pending || editsWait}
              title={busyTitle}
              onMark={(mark) => run(() => saveSettings(projectId, output, { ...slot.settings, speaker: mark }))}
            />
          )}

          {crop !== undefined && !off && (
            <CropFrame
              info={crop}
              drawn={slot.settings.crop ?? null}
              disabled={pending || editsWait}
              title={busyTitle}
              onCrop={(box) =>
                run(async () => {
                  if (box) {
                    const saved = await saveSettings(projectId, output, { ...slot.settings, crop: box });
                    if (saved) return saved;
                  }
                  return makeTake(projectId, output, true);
                })
              }
              onClear={() => run(() => saveSettings(projectId, output, { ...slot.settings, crop: null }))}
            />
          )}

          <div className={styles.preview}>
            {!take ? (
              <p>No take yet.</p>
            ) : step.media === "layout" ? (
              <LayoutPreview
                projectId={projectId}
                take={take}
                views={views}
                room={room}
                byHand={byHand}
                inUse={take.number === slot.selected}
                off={off}
              />
            ) : (
              <Preview take={take} step={step} url={urls[take.number]} poster={poster} />
            )}
          </div>

          {step.media !== "layout" && views.length > 0 && (
            <div className={styles.staged}>
              <h3>In the staging</h3>
              <p className={controls.hint}>
                The shot&apos;s view of the set, each character a plain figure where the staging places them: the plate is
                drawn from it, and the keyframe on the plate, one person at a time.
              </p>
              <Views views={views} label="Its view in the staging" />
              {byHand && (
                <Link href={byHand.href} className={`${controls.secondary} ${styles.byHand}`}>
                  <Icon name="video" size={16} />
                  {byHand.label}
                </Link>
              )}
            </div>
          )}

          {!off && comparable(slot.takes, step.media) && (
            <button
              type="button"
              className={`${controls.secondary} ${styles.compareButton}`}
              onClick={() => setComparing(true)}
            >
              <Icon name="compare" size={16} />
              Compare takes
            </button>
          )}

          {slot.takes.length > 0 && (
            <ol className={styles.takes} aria-label="Takes">
              {slot.takes.map((each) => (
                <li key={each.number}>
                  <button
                    type="button"
                    className={styles.take}
                    aria-pressed={each.number === looked}
                    onClick={() => setLooked(each.number)}
                  >
                    <span className={styles.takeName}>
                      Take {each.number}
                      {each.number === slot.selected && <span className={styles.inUse}>In use</span>}
                    </span>
                    <span className={styles.takeMeta}>{describe(each)}</span>
                  </button>
                </li>
              ))}
            </ol>
          )}

          {(spent.cost > 0 || spent.unpriced > 0 || spent.unrecorded > 0) && (
            <p className={styles.costNote}>Spent on it in all: {describeSpent(spent, costs.currency)}</p>
          )}

          {error && (
            <p className={controls.error} role="alert">
              {error}
            </p>
          )}

          {!off && (
            <div className={styles.actions}>
              {take && take.number !== slot.selected && (
                <button
                  type="button"
                  className={controls.primary}
                  disabled={pending || editsWait}
                  title={busyTitle}
                  onClick={() => run(() => chooseTake(projectId, output, take.number))}
                >
                  <Icon name="check" size={16} />
                  Use take {take.number}
                </button>
              )}
              {(state === "stale" || redoFailed) && (
                <button
                  type="button"
                  className={controls.secondary}
                  disabled={pending || editsWait}
                  title={
                    busyTitle ??
                    (redoFailed
                      ? "Keep the take in use instead of making another, even if what it was made from changed"
                      : "Keep the take in use although what it was made from changed")
                  }
                  onClick={() => run(() => keepTake(projectId, output))}
                >
                  Keep as it is
                </button>
              )}
              {generates && (
                <button
                  type="button"
                  className={slot.takes.length && !needed ? controls.secondary : controls.primary}
                  disabled={pending || making || !!needs || (!ready && !slot.takes.length)}
                  title={needs ?? (!ready ? "What it's made from isn't done yet" : undefined)}
                  onClick={() => run(() => makeTake(projectId, output, !needed))}
                >
                  <Icon name={slot.takes.length ? "redo" : "play"} size={16} />
                  {making ? "Queued…" : slot.takes.length ? "Make another take" : "Make it"}
                </button>
              )}
              {generates && perTake !== null && perTake > 0 && (
                <p className={styles.costNote}>
                  {slot.takes.length ? "Another take" : "A take"} costs about {formatCost(perTake, costs.currency)}.
                </p>
              )}
              {generates && perTake === null && costs.output.gap && <p className={styles.costNote}>{costs.output.gap}.</p>}
              {generates && !making && status.run_changes && (
                <p className={styles.costNote} data-testid="run-changes">{status.run_changes}</p>
              )}
              {notices.map((notice) => (
                <p key={notice} className={`${styles.costNote} ${styles.outOfDate}`} data-testid="take-dependents">
                  {notice}
                </p>
              ))}
            </div>
          )}

          {change && take && !off && (
            <ChangeForm
              // A take looked at starts its own description.
              key={take.number}
              take={take.number}
              change={change}
              outOfDate={outOfDate}
              suggested={change.references.suggested[take.number] ?? []}
              mustMatch={mustMatch}
              price={changePrice}
              disabled={pending || making || leftOut}
              title={making ? "Wait for the take being made" : leftOut ? LEFT_OUT_WAITS : undefined}
              onChange={(form, words, references) =>
                run(async () => {
                  const result = await changeOutputTake(projectId, output, take.number, words, references);
                  if (!result?.error) form.reset();
                  return result;
                })
              }
            />
          )}

          {cropping && take && urls[take.number] && !off && (
            <CropTakeForm
              // A take looked at starts its own crop; the key differs from the change form's beside it.
              key={`crop-${take.number}`}
              take={take.number}
              url={urls[take.number]}
              info={cropping}
              outOfDate={outOfDate}
              disabled={pending || making || leftOut || editsWait}
              title={busyTitle ?? (making ? "Wait for the take being made" : leftOut ? LEFT_OUT_WAITS : undefined)}
              onCrop={(box) => run(() => cropOutputTake(projectId, output, take.number, box))}
            />
          )}

          {scriptChange && take?.content && output.target.scene != null && !off && (
            <ScriptChangeForm
              take={take.number}
              inUse={slot.selected}
              script={take.content as Script}
              info={scriptChange}
              price={changePrice}
              making={making}
              disabled={pending || making}
              title={making ? "Wait for the script being written" : undefined}
              field={changeWords}
              onChange={(words, shots, keepAsRule) =>
                run(() => changeScriptTake(projectId, output.target.scene!, take.number, words, shots, keepAsRule))
              }
            />
          )}

          {step.uploadable && !off && (
            <form className={`${styles.upload} ${controls.fields}`} onSubmit={upload}>
              <label>
                Upload a take <span className={controls.optional}>made elsewhere</span>
                <input
                  ref={uploadField}
                  type="file"
                  name="file"
                  accept={accept.join(",")}
                  required
                  aria-describedby={uploadHint ? "upload-limits" : undefined}
                  // A file the API would refuse for its size isn't kept, so it's never sent.
                  onChange={(event) => fits(event.target)}
                />
              </label>
              <button type="submit" className={controls.secondary} disabled={pending || editsWait} title={busyTitle}>
                <Icon name="upload" size={16} />
                Upload
              </button>
              {uploadHint && (
                <p id="upload-limits" className={`${controls.hint} ${styles.uploadLimits}`}>
                  {uploadHint}
                </p>
              )}
              {tooLarge && (
                <p className={controls.error} role="alert">
                  {tooLarge}
                </p>
              )}
            </form>
          )}

          {generates && models.length > 0 && !off && (
            <ModelChoice
              step={step}
              models={models}
              chosen={model}
              disabled={pending || editsWait}
              title={busyTitle}
              onChoose={(choice) => run(() => chooseModel(projectId, step.name, choice))}
            />
          )}

          {seedable && !off && (
            <SeedPin
              pinned={slot.seed}
              inUse={seed}
              looked={take}
              max={maxSeed}
              disabled={pending || editsWait}
              onPin={(pin) => run(() => pinSeed(projectId, output, pin))}
            />
          )}

          {made && (made.used.length > 0 || made.leftOut.length > 0) && (
            <MadeFromList madeFrom={made} onLook={(number) => setLooked(number)} />
          )}

          {take?.prompt && (
            <details className={styles.prompt}>
              <summary>What the model was asked</summary>
              <pre>{take.prompt}</pre>
            </details>
          )}
        </div>
      </dialog>
      {comparing && (
        <CompareTakes
          projectId={projectId}
          output={output}
          step={step}
          title={title}
          slot={slot}
          looked={looked}
          urls={urls}
          describe={describe}
          outOfDateBy={outOfDateBy}
          running={{ pending, error, run }}
          tall={tall}
          waits={busyTitle}
          onClose={() => setComparing(false)}
        />
      )}
    </>
  );
}

/**
 * Whether the output is needed (its needed setting), which the user turns off for one that isn't, and back on: lip sync
 * for a shot whose speaker's mouth isn't seen, a set for a place that isn't worth one, or the staging of a scene at a
 * place, which the API can have off without them saying so (of: which of these). label: the step's. It shows a click at
 * once, and what's saved once the page has it.
 */
function NeededToggle({
  label,
  of,
  needed,
  disabled,
  title,
  onChange,
}: {
  label: string;
  of: "shot" | "set" | "staging";
  needed: boolean;
  disabled: boolean;
  title?: string;
  onChange: (needed: boolean) => void;
}) {
  const [shown, setShown] = useState(needed);
  const [saved, setSaved] = useState(needed);
  if (needed !== saved) {
    setSaved(needed);
    setShown(needed);
  }
  const [on, off] = {
    shot: [
      "Turn it off for a shot that doesn't need it, such as one where the speaker's mouth isn't seen; its video is used as it is.",
      "Turned off for this shot. Its takes are kept, so turning it back on uses the one it had again if it still fits.",
    ],
    set: [
      "Turn it off for a place that isn't worth one, such as a plain sky: its shots are drawn as without staging, and " +
        "those that were staged there go out of date.",
      "Turned off for this place. Its takes are kept, so turning it back on uses the one it had again if it still fits.",
    ],
    staging: [
      "Turn it off to have the shots here drawn from the script instead, in this scene alone. The keyframes drawn from the " +
        "staging then go out of date.",
      "Off, the shots here are drawn from the script. Turning it on makes nothing by itself: the keyframes drawn without " +
        "it are to be drawn again, and the next run says what it makes. A staging it had is used again, as far as it still fits.",
    ],
  }[of];
  return (
    <div className={`${styles.needed} ${controls.fields}`}>
      <label className={styles.neededLabel}>
        <input
          type="checkbox"
          checked={shown}
          disabled={disabled}
          title={title}
          // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
          autoComplete="off"
          onChange={(event) => {
            setShown(event.target.checked);
            onChange(event.target.checked);
          }}
        />
        Needs {of === "set" && "a "}{label.toLowerCase()}
      </label>
      <p className={controls.hint}>
        {shown ? on : off}
      </p>
    </div>
  );
}

/**
 * The picture a speaker is marked on: the shot's keyframe, or for a shot without one, its video (on its first frame);
 * its file and which take it is, or nulls while it has none.
 */
export type SpeakerPicture = { kind: "keyframe" | "video"; url: string | null; take: number | null };

/**
 * Who speaks in the shot: the keyframe in use (or the video's first frame), where a click marks the speaker's face (and
 * saves it at once), with a dot on the face marked, unless it was marked on another take. Unmarked, lip sync finds the
 * speaker by their reference images in each frame of the video, and the face it finds on this picture (found) is
 * outlined; a mark can be cleared to go back to that. A click from the keyboard has no position, so it marks nothing.
 */
function SpeakerMarker({
  picture,
  mark,
  found,
  disabled,
  title,
  onMark,
}: {
  picture: SpeakerPicture;
  mark: SpeakerMark | null;
  found: FoundSpeaker | null;
  disabled: boolean;
  title?: string;
  onMark: (mark: SpeakerMark | null) => void;
}) {
  const { kind, url, take } = picture;
  const marked = mark && (kind === "keyframe" ? mark.keyframe : mark.video);
  const shown = mark && take !== null && marked === take ? mark : null;
  const outline = !mark && found?.box && found.take === take ? found.box : null;
  const speaker = found?.speaker ?? "the speaker";
  return (
    <section className={styles.speaker} aria-labelledby="speaker-title">
      <h3 id="speaker-title">Who speaks{found?.speaker ? `: ${found.speaker}` : ""}</h3>
      {url && take !== null ? (
        <>
          <button
            type="button"
            className={styles.speakerImage}
            disabled={disabled}
            title={title}
            aria-label={shown ? "Move the mark on the speaker's face" : "Mark the speaker's face"}
            onClick={(event) => {
              if (event.detail === 0) return;
              const image = event.currentTarget.querySelector("img, video")!;
              const point = pointIn(image.getBoundingClientRect(), event.clientX, event.clientY);
              onMark(kind === "keyframe" ? { ...point, keyframe: take } : { ...point, video: take });
            }}
          >
            {kind === "keyframe" ? (
              // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
              <img src={url} alt={`Keyframe take ${take}`} />
            ) : (
              // The clip's first frame, where lip sync looks for the face; it doesn't play.
              <video src={`${url}#t=0.001`} preload="auto" muted playsInline aria-label={`Video take ${take}, first frame`} />
            )}
            {shown && (
              <span
                className={styles.speakerDot}
                style={{ left: `${shown.x * 100}%`, top: `${shown.y * 100}%` }}
                data-testid="speaker-dot"
              />
            )}
            {outline && (
              <span
                className={styles.speakerFound}
                style={{
                  left: `${outline[0] * 100}%`,
                  top: `${outline[1] * 100}%`,
                  width: `${outline[2] * 100}%`,
                  height: `${outline[3] * 100}%`,
                }}
                data-testid="speaker-found"
              />
            )}
          </button>
          <p className={controls.hint}>
            {shown
              ? "Lip sync follows the face under the dot through the video. Click another face to move it."
              : mark
                ? "The speaker's face was marked on another take. Click it again here, or let lip sync find them."
                : outline
                  ? `Lip sync looks for ${speaker} in each frame of the video by their reference image, and finds them here. If that's the wrong face, click the right one.`
                  : `${found?.message ? `${found.message}. ` : ""}Lip sync looks for ${speaker} in each frame of the video by their reference image; to choose the face yourself, click it.`}
          </p>
          {mark && (
            <div className={styles.speakerActions}>
              <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => onMark(null)}>
                Let lip sync find them
              </button>
            </div>
          )}
        </>
      ) : (
        <p className={controls.hint}>
          {kind === "keyframe"
            ? `Lip sync looks for ${speaker} by their reference image, and shows where on the shot's keyframe once it has one.`
            : `The shot has no keyframe, so where lip sync finds ${speaker} shows on its video's first frame, once it's made.`}
        </p>
      )}
    </section>
  );
}

/**
 * Where a cropped shot's keyframe is cut out of the keyframe of the shot it matches: source, that shot ("Shot 20");
 * picture, its keyframe in use (its file and take), or null while it has none; found, where the keyframe is placed
 * around the shot's characters when the user doesn't draw it, or null when that couldn't be asked; aspect, the
 * project's aspect ratio as a number, which the crop is cut at; minWidth, the narrowest crop, as a share of the
 * picture's width.
 */
export type CropInfo = {
  source: string;
  picture: { url: string; take: number } | null;
  found: FoundCrop | null;
  aspect: number;
  minWidth: number;
};

// How far an arrow key moves the crop, and + or - resizes it, as a share of the picture's width or height.
const CROP_STEP = 0.01;

/**
 * Where the keyframe is cut out of the source keyframe: that keyframe with the crop on it, as drawn (drawn) or else as
 * placed around the shot's characters (info.found), which the user drags to move, or by its corner to resize, at the
 * project's aspect ratio; arrow keys move it too, and + and - resize it. "Crop" saves a box that's been moved (or one
 * nothing placed) and makes the take (onCrop, with the box to save or null); a drawn crop can be cleared to have it
 * placed again (onClear).
 */
function CropFrame({
  info,
  drawn,
  disabled,
  title,
  onCrop,
  onClear,
}: {
  info: CropInfo;
  drawn: CropBox | null;
  disabled: boolean;
  title?: string;
  onCrop: (box: CropBox | null) => void;
  onClear: () => void;
}) {
  const { source, picture, found, aspect, minWidth } = info;
  // The picture's width over its height, once it's loaded; the project's until then.
  const [shape, setShape] = useState(aspect);
  // The box as the user moves it; null until they do.
  const [edited, setEdited] = useState<CropBox | null>(null);
  const placed = found?.box && found.take === picture?.take ? { x: found.box[0], y: found.box[1], width: found.box[2] } : null;
  const start = drawn ?? placed;
  const box = edited ?? start ?? centred(shape, aspect);
  const changed = edited !== null && !sameBox(edited, start);

  const hint = changed
    ? "Crop to cut the keyframe here."
    : drawn
      ? "Cut where you drew it. Drag the box to move it, or its corner to resize it."
      : placed
        ? `Placed around the shot's characters, found on ${source}'s keyframe by their reference images. Drag the box to move it, or its corner to resize it.`
        : `${found?.message ? `${found.message}. ` : ""}Drag the box to the part of ${source}'s keyframe this shot shows, or its corner to resize it.`;
  return (
    <section className={styles.crop} aria-labelledby="crop-title">
      <h3 id="crop-title">Cropped out of {source}&apos;s keyframe</h3>
      {picture ? (
        <>
          <CropBoxEditor
            url={picture.url}
            alt={`${source}'s keyframe, take ${picture.take}`}
            box={box}
            shape={shape}
            aspect={aspect}
            minWidth={minWidth}
            disabled={disabled}
            title={title}
            onShape={setShape}
            onChange={setEdited}
          />
          <p className={controls.hint}>{hint}</p>
          <div className={styles.cropActions}>
            <button
              type="button"
              className={controls.primary}
              disabled={disabled}
              title={title}
              onClick={() => onCrop(changed || !start ? box : null)}
            >
              Crop
            </button>
            {changed && (
              <button type="button" className={controls.secondary} disabled={disabled} onClick={() => setEdited(null)}>
                Put it back
              </button>
            )}
            {drawn && (
              <button
                type="button"
                className={controls.secondary}
                disabled={disabled}
                title={title}
                onClick={() => {
                  setEdited(null);
                  onClear();
                }}
              >
                Let Mythra place it
              </button>
            )}
          </div>
        </>
      ) : (
        <p className={controls.hint}>{source} has no keyframe yet; the crop is drawn on it once it has one.</p>
      )}
    </section>
  );
}

/**
 * A picture (url, described by alt) with a crop box on it, darkened outside the box, which keeps the project's aspect
 * ratio (aspect): dragging it moves it, dragging its corner resizes it (no narrower than minWidth, a share of the
 * picture's width), and the arrow keys move it and + and - resize it, always inside the picture (crop.ts). box: where
 * it is, as onChange last moved it; shape: the picture's width over its height, which onShape gives once it's loaded.
 */
function CropBoxEditor({
  url,
  alt,
  box,
  shape,
  aspect,
  minWidth,
  disabled,
  title,
  onShape,
  onChange,
}: {
  url: string;
  alt: string;
  box: CropBox;
  shape: number;
  aspect: number;
  minWidth: number;
  disabled: boolean;
  title?: string;
  onShape: (shape: number) => void;
  onChange: (box: CropBox) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const drag = useRef<{ resize: boolean; x: number; y: number; from: CropBox; width: number; height: number } | null>(null);
  const height = (box.width * shape) / aspect;

  function begin(resize: boolean, event: PointerEvent<HTMLElement>) {
    if (disabled || !frame.current || !area.current) return;
    event.preventDefault();
    event.stopPropagation();
    const { width, height } = frame.current.getBoundingClientRect();
    drag.current = { resize, x: event.clientX, y: event.clientY, from: box, width, height };
    area.current.setPointerCapture(event.pointerId);
  }

  function follow(event: PointerEvent<HTMLElement>) {
    const at = drag.current;
    if (!at) return;
    const dx = (event.clientX - at.x) / at.width;
    const dy = (event.clientY - at.y) / at.height;
    onChange(at.resize ? resized(at.from, dx, shape, aspect, minWidth) : moved(at.from, dx, dy, shape, aspect, minWidth));
  }

  function key(event: KeyboardEvent<HTMLElement>) {
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-CROP_STEP, 0],
      ArrowRight: [CROP_STEP, 0],
      ArrowUp: [0, -CROP_STEP],
      ArrowDown: [0, CROP_STEP],
    };
    if (event.key in moves) {
      const [dx, dy] = moves[event.key];
      onChange(moved(box, dx, dy, shape, aspect, minWidth));
    } else if (event.key === "+" || event.key === "=" || event.key === "-") {
      onChange(resized(box, event.key === "-" ? -CROP_STEP * 2 : CROP_STEP * 2, shape, aspect, minWidth));
    } else {
      return;
    }
    event.preventDefault();
  }

  return (
    <div className={styles.cropImage} ref={frame}>
      {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
      <img
        src={url}
        alt={alt}
        onLoad={(event) => {
          const { naturalWidth, naturalHeight } = event.currentTarget;
          if (naturalWidth && naturalHeight) onShape(naturalWidth / naturalHeight);
        }}
      />
      <div
        ref={area}
        className={styles.cropBox}
        style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.width * 100}%`, height: `${height * 100}%` }}
        role="group"
        aria-label="The crop: drag to move it, or use the arrow keys; + and - resize it"
        tabIndex={disabled ? -1 : 0}
        title={title}
        aria-disabled={disabled}
        data-testid="crop-box"
        onPointerDown={(event) => begin(false, event)}
        onPointerMove={follow}
        onPointerUp={() => (drag.current = null)}
        onPointerCancel={() => (drag.current = null)}
        onKeyDown={disabled ? undefined : key}
      >
        <span className={styles.cropHandle} onPointerDown={(event) => begin(true, event)} data-testid="crop-handle" />
      </div>
    </div>
  );
}

/**
 * What cropping a take of a shot's keyframe or end frame into a new take needs and does: aspect, the project's aspect
 * ratio as a number, which the crop keeps; minWidth, the narrowest crop, as a share of the take's width.
 */
export type CroppingInfo = { aspect: number; minWidth: number };

/**
 * Cropping the take looked at (take, its picture url) into a new take of the same output, to frame it tighter: the box
 * is cut out and enlarged back to the take's size without a model (onCrop), so the new take costs nothing and is in
 * use at once; this one stays as it is. It opens from a button, so the panel isn't crowded, and says first what the new
 * take puts out of date (outOfDate, null for nothing).
 */
function CropTakeForm({
  take,
  url,
  info,
  outOfDate,
  disabled,
  title,
  onCrop,
}: {
  take: number;
  url: string;
  info: CroppingInfo;
  outOfDate: OutOfDate | null;
  disabled: boolean;
  title?: string;
  onCrop: (box: CropBox) => void;
}) {
  const { aspect, minWidth } = info;
  const [open, setOpen] = useState(false);
  // The picture's width over its height, once it's loaded; the project's until then.
  const [shape, setShape] = useState(aspect);
  // The box as the user moves it; centred until they do.
  const [edited, setEdited] = useState<CropBox | null>(null);
  const box = edited ?? centred(shape, aspect);
  if (!open) {
    return (
      <div className={styles.cropTake}>
        <button type="button" className={controls.secondary} disabled={disabled} title={title} onClick={() => setOpen(true)}>
          <Icon name="crop" size={16} />
          Crop take {take}
        </button>
      </div>
    );
  }
  return (
    <section className={`${styles.crop} ${styles.cropTake}`} aria-labelledby={`crop-take-${take}`}>
      <h3 id={`crop-take-${take}`}>Crop take {take}</h3>
      <CropBoxEditor
        url={url}
        alt={`Take ${take}`}
        box={box}
        shape={shape}
        aspect={aspect}
        minWidth={minWidth}
        disabled={disabled}
        title={title}
        onShape={setShape}
        onChange={setEdited}
      />
      <p className={controls.hint}>
        Drag the box over the part to keep, or its corner to resize it. It&apos;s cut out and enlarged back to the
        take&apos;s size as a new take, without a model, so a tight crop is softer; this take stays as it is.
      </p>
      {outOfDate && (
        <p className={controls.hint} data-testid="crop-dependents">
          {outOfDateNotice("The new take is used at once, which puts out of date", outOfDate)}
        </p>
      )}
      <div className={styles.cropActions}>
        <button type="button" className={controls.primary} disabled={disabled} title={title} onClick={() => onCrop(box)}>
          Crop
        </button>
        <button
          type="button"
          className={controls.secondary}
          onClick={() => {
            setOpen(false);
            setEdited(null);
          }}
        >
          Cancel
        </button>
      </div>
    </section>
  );
}

/**
 * What changing a take of an image, a video or a layout (a set or a staging, which the text model changes with words
 * alone) by describing the change needs and does: media, which it is; possible,
 * whether the step's model (model, "platform/id") can change one (an image model that takes an image, a video model
 * that changes videos, up to maxSeconds long); maxChars, the longest
 * description; references, the images a change can send with it (see ChangeReferences), by take for those suggested.
 */
export type ChangeInfo = {
  media: "image" | "video" | "layout";
  possible: boolean;
  model: string | null;
  maxSeconds: number;
  maxChars: number;
  references: { max: number; suggested: Record<number, ChangeImage[]>; available: ChangeImage[] };
};

/**
 * An image a change can send its model as a reference: a take (take) of another output (key, its output key), by its
 * name and its picture, and the group the menu lists it in ("Characters", "This scene").
 */
export type ChangeImage = { key: string; take: number; name: string; image: string | null; group: string };

const sameImage = (one: ChangeImage, other: ChangeImage) => one.key === other.key && one.take === other.take;

/**
 * Changing the take looked at by describing the change ("Remove the water"): its model gets the take with the words
 * and the images chosen as references, starting with those the take was made from (suggested), and makes a new take,
 * in use once it's made, so the form says first what that puts out of date (outOfDate, null for nothing). A must-match
 * prop's label or logo may change with it. A model that can't change the take says so instead.
 */
function ChangeForm({
  take,
  change,
  outOfDate,
  suggested,
  mustMatch,
  price,
  disabled,
  title,
  onChange,
}: {
  take: number;
  change: ChangeInfo;
  outOfDate: OutOfDate | null;
  suggested: ChangeImage[];
  mustMatch: boolean;
  price: string;
  disabled: boolean;
  title?: string;
  onChange: (form: HTMLFormElement, words: string, references: TakeInput[]) => void;
}) {
  const { max } = change.references;
  const [chosen, setChosen] = useState(() => suggested.slice(0, max));
  const video = change.media === "video";
  const layout = change.media === "layout";
  if (!change.possible) {
    return (
      <p className={`${styles.change} ${controls.hint}`}>
        {video
          ? `${change.model ?? "The model"} can't change a video. Choose a video model that changes videos to change a take by describing the change.`
          : `${change.model ?? "The model"} can't take an image to change. Choose a model that takes reference images to change a take by describing the change.`}
      </p>
    );
  }
  // What the menu offers: the suggested images, then the project's others, each once.
  const offered = [...suggested, ...change.references.available].filter(
    (each, index, all) => all.findIndex((other) => sameImage(each, other)) === index,
  );
  const groups = [...new Set(offered.map((each) => each.group))];
  const full = chosen.length >= max;
  const toggle = (image: ChangeImage) =>
    setChosen((current) =>
      current.some((each) => sameImage(each, image)) ? current.filter((each) => !sameImage(each, image)) : [...current, image],
    );
  return (
    <form
      className={`${styles.change} ${controls.fields}`}
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const words = String(new FormData(form).get("change") ?? "").trim();
        if (words) onChange(form, words, chosen.map(({ key, take: number }) => ({ output: key, take: number })));
      }}
    >
      <label>
        Change take {take} <span className={controls.optional}>describe what to change</span>
        <textarea
          name="change"
          dir="auto"
          rows={2}
          maxLength={change.maxChars}
          required
          placeholder={
            layout ? "Sit Ada at the window end of the bench" : video ? "Make him turn toward the window" : "Remove the water drops"
          }
        />
      </label>
      {max > 0 && (
        <section className={styles.references} aria-labelledby={`change-references-${take}`}>
          <h3 id={`change-references-${take}`}>
            Reference images <span className={controls.optional}>sent with your words</span>
          </h3>
          {chosen.length ? (
            <ul className={styles.inputs} data-testid="change-references">
              {chosen.map((image) => (
                <li key={`${image.key}#${image.take}`}>
                  <span className={styles.input}>
                    {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
                    {image.image && <img src={image.image} alt="" />}
                    {image.name}
                    <span className={styles.inputTake}>take {image.take}</span>
                    <button
                      type="button"
                      className={styles.removeInput}
                      onClick={() => toggle(image)}
                      aria-label={`Don't send ${image.name}`}
                    >
                      ×
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className={controls.hint}>None: the model gets the {video ? "clip" : "image"} and your words alone.</p>
          )}
          {offered.length > 0 && (
            <details className={styles.imageMenu}>
              <summary>Add an image</summary>
              <p className={controls.hint}>
                The model takes up to {max} image{max === 1 ? "" : "s"} with a change
                {full ? ", so remove one to add another." : "."} Name them in your words by what they show.
              </p>
              {groups.map((group) => (
                <div key={group} className={styles.imageGroup}>
                  <h4>{group}</h4>
                  <ul className={styles.inputs}>
                    {offered
                      .filter((each) => each.group === group)
                      .map((image) => {
                        const picked = chosen.some((each) => sameImage(each, image));
                        return (
                          <li key={`${image.key}#${image.take}`}>
                            <button
                              type="button"
                              className={styles.input}
                              aria-pressed={picked}
                              disabled={!picked && full}
                              onClick={() => toggle(image)}
                            >
                              {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
                              {image.image && <img src={image.image} alt="" />}
                              {image.name}
                              <span className={styles.inputTake}>take {image.take}</span>
                            </button>
                          </li>
                        );
                      })}
                  </ul>
                </div>
              ))}
            </details>
          )}
        </section>
      )}
      <p className={controls.hint}>
        {layout
          ? "The text model gets this take and your words, and writes it again with the change; this one stays as it is. Check the new take's pictures before anything is drawn from it."
          : video
            ? `The model gets this clip, your words and the images above, and makes the clip again with the change; this one stays as it is. Its motion, timing and sound may shift. What's edited about the shot in the editor belongs to this take, so the new one plays as the script plans it. It changes clips of up to ${change.maxSeconds} s.`
            : "The model gets this take, your words and the images above, and makes a new take from it; this one stays as it is. It draws the whole image again, so other things may shift a little."}
      </p>
      {outOfDate && (
        <p className={controls.hint} data-testid="change-dependents">
          {outOfDateNotice("The new take is used once it's made, which puts out of date", outOfDate)}
        </p>
      )}
      {mustMatch && (
        <p className={controls.hint}>
          This is a real product: a change may alter its label or logo, which must match it exactly.
        </p>
      )}
      {price && (
        <p className={controls.hint}>
          {price}
          {chosen.length > 0 && price.startsWith("A change costs") && " References can add to that."}
        </p>
      )}
      <button type="submit" className={controls.secondary} disabled={disabled} title={title}>
        <Icon name="redo" size={16} />
        Change take {take}
      </button>
    </form>
  );
}

/**
 * What the model made a take from: the takes of other outputs it was given, in order (image: the take's, if it's one),
 * and what it could have been given but left out, and why. href: opens that output's takes, when the page shows it;
 * own: a take of the drawer's own output, which a changed take was made from, looked at instead.
 */
export type MadeFrom = {
  used: { key: string; name: string; href: string | null; own: boolean; take: number; image: string | null }[];
  leftOut: { key: string; name: string; href: string | null; reason: string }[];
};

/** What the model was given for the take, and what it left out, by why; onLook looks at another take of this output. */
function MadeFromList({ madeFrom, onLook }: { madeFrom: MadeFrom; onLook: (take: number) => void }) {
  const reasons = [...new Set(madeFrom.leftOut.map((each) => each.reason))];
  return (
    <section className={styles.madeFrom} aria-labelledby="made-from-title">
      <h3 id="made-from-title">What the model used</h3>
      {madeFrom.used.length ? (
        <ul className={styles.inputs}>
          {madeFrom.used.map((input) => {
            const shown = (
              <>
                {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
                {input.image && <img src={input.image} alt="" />}
                {input.own ? "This output" : input.name}
                <span className={styles.inputTake}>take {input.take}</span>
              </>
            );
            return (
              <li key={`${input.key}#${input.take}`}>
                {input.own ? (
                  <button type="button" className={styles.input} onClick={() => onLook(input.take)}>
                    {shown}
                  </button>
                ) : (
                  <OutputLink href={input.href}>{shown}</OutputLink>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className={controls.hint}>Nothing but what it was asked.</p>
      )}
      {reasons.map((reason) => (
        <div key={reason} className={styles.leftOut}>
          <p>{reason}, so it left out:</p>
          <ul className={styles.inputs}>
            {madeFrom.leftOut
              .filter((each) => each.reason === reason)
              .map((each) => (
                <li key={each.key}>
                  <OutputLink href={each.href}>{each.name}</OutputLink>
                </li>
              ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

/** An output the take was made from: a link to its takes, or its name alone where the page doesn't show it. */
function OutputLink({ href, children }: { href: string | null; children: ReactNode }) {
  if (!href) return <span className={styles.input}>{children}</span>;
  return (
    <Link href={href} scroll={false} className={styles.input}>
      {children}
    </Link>
  );
}

/**
 * A picture of a 3D layout (a set's or a staging's): what it shows ("From above", "Shot 2"), where it's loaded from,
 * and what it opens (a shot's plate, a reference image's takes), if anything. beside: the picture it's compared with,
 * after it.
 */
export type LayoutView = { label: string; url: string; href: string | null; beside?: LayoutView };

/** Where what's shown is changed by hand, and what the link there says. */
export type ByHand = { href: string; label: string };

/** What there is to draw of a location's set (location: its ID). */
export type SetRoom = { location: string; parts: LocationParts };

/** Pictures of a layout, each with what it shows, opening what it's of where there's something to open. */
function Views({ views, label }: { views: LayoutView[]; label: string }) {
  return (
    <ul className={styles.views} aria-label={label}>
      {views.map((view) => (
        <li key={view.url} className={view.beside && styles.pair}>
          <View view={view} />
          {view.beside && <View view={view.beside} />}
        </li>
      ))}
    </ul>
  );
}

function View({ view }: { view: LayoutView }) {
  const content = (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
      <img src={view.url} alt="" loading="lazy" />
      <span>{view.label}</span>
    </>
  );
  if (!view.href) return <div className={styles.view}>{content}</div>;
  return (
    <Link href={view.href} scroll={false} className={styles.view}>
      {content}
    </Link>
  );
}

/**
 * A take of a set or a staging: its pictures, which are drawn of the take in use (inUse), a way to look round a set
 * (room) and to change it by hand (byHand), and the layout itself as JSON, for the curious. off: it's turned off, so none of its takes is in use.
 */
function LayoutPreview({
  projectId,
  take,
  views,
  room,
  byHand,
  inUse,
  off,
}: {
  projectId: string;
  take: Take;
  views: LayoutView[];
  room: SetRoom | null;
  byHand: ByHand | null;
  inUse: boolean;
  off: boolean;
}) {
  const [round, setRound] = useState(false);
  // Where the room is seen from, kept while it's put away.
  const seenFrom = useRef<Viewpoint | null>(null);
  return (
    <div className={styles.layout}>
      {inUse ? (
        <Views views={views} label="Pictures of it" />
      ) : (
        <p className={controls.hint}>
          {off
            ? "Its pictures are drawn of the take in use, and while it's turned off there's none."
            : "Its pictures are drawn of the take in use: use this take to see them."}
        </p>
      )}
      {inUse && byHand && (
        <Link href={byHand.href} className={`${controls.secondary} ${styles.lookRound}`}>
          <Icon name="edit" size={16} />
          {byHand.label}
        </Link>
      )}
      {inUse && room && (
        <>
          <button
            type="button"
            className={`${controls.secondary} ${styles.lookRound}`}
            aria-expanded={round}
            onClick={() => setRound(!round)}
          >
            Look round
          </button>
          {round && (
            <div className={styles.room}>
              <RoomView
                projectId={projectId}
                location={room.location}
                parts={room.parts}
                label="The set from outside"
                instead="The room can't be drawn in 3D in this browser."
                place={seenFrom}
              />
              <p className={controls.hint}>Drag to turn it. Press it first for the wheel to zoom.</p>
            </div>
          )}
        </>
      )}
      <details>
        <summary>The layout, as written</summary>
        <pre>{JSON.stringify(take.content, null, 1)}</pre>
      </details>
    </div>
  );
}

/** The take: an image, a player, the captions' text, the script's shots, or a layout's pictures. */
function Preview({ take, step, url, poster }: { take: Take; step: StepInfo; url?: string; poster: string | null }) {
  if (step.media === "script") return <ScriptPreview script={take.content as Script | null} />;
  if (!url) return null;
  if (step.media === "image") {
    // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
    return <img src={url} alt={`Take ${take.number}`} />;
  }
  if (step.media === "video") {
    return <video key={url} src={url} poster={poster ?? undefined} controls preload="metadata" aria-label={`Take ${take.number}`} />;
  }
  if (step.media === "audio") return <audio key={url} src={url} controls preload="metadata" aria-label={`Take ${take.number}`} />;
  return <Captions url={url} />;
}

/** A subtitles file's text, loaded when shown. */
function Captions({ url }: { url: string }) {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    fetch(url)
      .then((response) => (response.ok ? response.text() : "The captions couldn't be loaded."))
      .then((loaded) => current && setText(loaded));
    return () => {
      current = false;
    };
  }, [url]);
  return <pre className={styles.captions}>{text ?? "Loading…"}</pre>;
}

/** A script take: its summary and a line per shot. */
function ScriptPreview({ script }: { script: Script | null }) {
  if (!script) return <p>This take has no script.</p>;
  return (
    <div className={styles.script}>
      <p dir="auto">{script.summary}</p>
      <ol>
        {script.shots.map((shot, index) => (
          <li key={shot.id ?? index}>
            <strong>Shot {index + 1}</strong> <bdi>{shot.visual}</bdi>
            {shot.line && <em> “<bdi>{shot.line}</bdi>”</em>}
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * The model the step uses, for every output of it in the project: one chosen makes the next take. chosen: the one in
 * use, offered although it can't run any more (retired, or without a client) so the field shows it.
 */
function ModelChoice({
  step,
  models,
  chosen,
  disabled,
  title,
  onChoose,
}: {
  step: StepInfo;
  models: Model[];
  chosen: ApiModelChoice | null;
  disabled: boolean;
  title?: string;
  onChoose: (model: ApiModelChoice) => void;
}) {
  const names = useNames();
  const chosenKey = chosen ? modelKey({ platform: chosen.platform, modelId: chosen.model_id }) : "";
  const keyOf = (model: Model) => modelKey({ platform: model.platform, modelId: model.id });
  const offered = !chosen || models.some((model) => keyOf(model) === chosenKey);
  return (
    <div className={`${styles.model} ${controls.fields}`}>
      <label>
        {step.label} model <span className={controls.optional}>for the whole project</span>
        <select
          value={chosenKey}
          disabled={disabled}
          title={title}
          // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
          autoComplete="off"
          onChange={(event) => {
            const { platform, modelId } = modelRef(event.target.value);
            onChoose({ platform, model_id: modelId });
          }}
        >
          {!offered && chosen && (
            <option value={chosenKey} disabled>
              {chosen.model_id} ({chosen.platform}), not offered any more
            </option>
          )}
          <ModelOptions models={models} />
        </select>
      </label>
      <p className={controls.hint}>
        The next take is the new model&apos;s. Takes made stay in use, unless the new model is asked something else (such
        as fewer reference images or other clip lengths), which makes them out of date.
        {(step.scope === "shot" || step.scope === "effect") &&
          ` To make a ${names.scene}'s again with the new model, use ↻ by the step, over the ${names.scene}'s shots.`}
      </p>
    </div>
  );
}

/**
 * The seed the next run of an output uses (SlotStatus.seed), if any; inherited says where it comes from when it isn't
 * the output's own, such as "the project's image seed".
 */
export type SeedInUse = { seed: number | null; inherited: string | null };

/**
 * The seed every run of the output uses: pinned, so a new take comes out the same way (and changing it makes the
 * output out of date), or else the one it inherits from its entry or the project, or none, for a new one each run.
 * looked: the take looked at, whose seed can be pinned to make it again from changed inputs.
 */
function SeedPin({
  pinned,
  inUse,
  looked,
  max,
  disabled,
  onPin,
}: {
  pinned: number | null;
  inUse: SeedInUse;
  looked: Take | null;
  max: number;
  disabled: boolean;
  onPin: (seed: number | null) => void;
}) {
  const [value, setValue] = useState(pinned === null ? "" : String(pinned));
  const number = Number(value);
  const valid = value.trim() !== "" && Number.isInteger(number) && number >= 0 && number <= max;
  const used =
    pinned !== null
      ? `pinned: ${pinned}`
      : inUse.seed !== null
        ? `${inUse.seed}, ${inUse.inherited ?? "inherited"}`
        : "a new one each run";
  // Only a take the step's run made says what its seed makes; a changed take's seed was for the change.
  const lookedSeed = looked?.source === "generated" ? looked.seed : null;
  return (
    <form
      className={`${styles.seed} ${controls.fields}`}
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onPin(number);
      }}
      // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
      autoComplete="off"
    >
      <label>
        Seed <span className={controls.optional}>{used}</span>
        <input
          inputMode="numeric"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={`0 to ${max}`}
        />
      </label>
      <div className={styles.seedButtons}>
        <button type="submit" className={controls.secondary} disabled={disabled || !valid || number === pinned}>
          Pin
        </button>
        {pinned !== null && (
          <button type="button" className={controls.secondary} disabled={disabled} onClick={() => onPin(null)}>
            Unpin
          </button>
        )}
        {looked && lookedSeed !== null && lookedSeed !== inUse.seed && (
          <button type="button" className={controls.secondary} disabled={disabled} onClick={() => onPin(lookedSeed)}>
            Use take {looked.number}&apos;s seed
          </button>
        )}
      </div>
      <p className={controls.hint}>
        Another take of the same inputs gets a new seed, since the same one would make the same take.
      </p>
    </form>
  );
}
