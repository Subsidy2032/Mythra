"use client";

import { startTransition, useActionState, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";

import { ActionBar } from "@/components/action-bar";
import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useLeaveWarning } from "@/components/leave-warning";
import { RailLayout, type RailItem } from "@/components/rail";
import { Section } from "@/components/section";
import { useNames } from "@/components/names";
import { useNumbering } from "@/components/numbering";
import type { SaveState } from "@/lib/action-errors";
import type { ExtraImage, Job, Model, ReferenceLimit, Script, ShotReference, Track } from "@/lib/api";
import { scenePlace } from "@/lib/numbering";
import { sameValue } from "@/lib/same-value";
import { editsWait, scriptFailure } from "@/lib/scene-board";
import { capitalized } from "@/lib/workflow";
import {
  blankShot,
  blankSound,
  framesNote,
  fromScriptInput,
  referenceEntries,
  referenceNote,
  scriptChanged,
  toggled,
  toScriptInput,
  validateScript,
  type CueInput,
  type ScriptInput,
  type ShotInput,
  type SoundInput,
} from "@/lib/script-form";

import { useLiveJobs } from "../../../use-live-jobs";
import { shotReferences } from "./actions";
import styles from "./script-form.module.css";

/** A character, location or prop a shot can show, with its extra images. */
export type BibleChoice = { id: string; name: string; images: ExtraImage[] };
export type Bible = {
  characters: BibleChoice[];
  locations: BibleChoice[];
  props: BibleChoice[];
  tracks: Pick<Track, "id" | "name" | "kind">[];
};

/** The list with the item of key changed. */
const changed = <T extends { key: number }>(items: T[], key: number, change: Partial<T>) =>
  items.map((item) => (item.key === key ? { ...item, ...change } : item));

/** What decides a shot's reference images, as a key: shots with the same send the same reference images. */
const entriesKey = (shot: ShotInput) => JSON.stringify(referenceEntries(shot));

/** A shot's reference images, and the steps that picture it. */
type ShotPictures = { references: ShotReference[]; picturedBy: string[] };

/** Each shot's reference images, by entriesKey, with how many each step's model takes. */
type KnownReferences = { limits: ReferenceLimit[]; byEntries: Record<string, ShotPictures> };

/**
 * What the project's workflow and video model say about shots' stills: whether a shot can go without a keyframe, and
 * the video model (null when it isn't known), for what it takes.
 */
export type Stills = { optionalKeyframes: boolean; video: Pick<Model, "supports_first_frame" | "supports_last_frame"> | null };

/**
 * The scene's script as a form: its summary, its music and ambience, and a card per shot (what it shows, who and what
 * is in it, its line and its sound effects), which can be added, moved and removed. Only what's in the bible can be
 * chosen. Saving makes a new take of the script, and what changed shots made goes out of date. jobs: the project's
 * unfinished ones, which it follows: saving waits while one writes a script. When that was this scene's, an untouched
 * form goes on from the new script; one with changes keeps them, says so and offers to open it. failure: why writing
 * the scene's script last failed, in the API's words (its slot's error), null when it didn't: said above the buttons
 * with a way to the script's takes, but not until a job that writes it again has ended, and as an alert when it comes,
 * or comes again, while the form is open (scriptFailure in src/lib/scene-board.ts). When a check of the jobs finds the
 * session refused, it says so above the buttons and holds saving back, which would go to the login page without the
 * script, until the person has logged in again in another tab and come back.
 */
export function ScriptForm({
  projectId,
  projectTitle,
  scene,
  script,
  failure,
  bible,
  stills,
  jobs,
  action,
}: {
  projectId: string;
  projectTitle: string;
  scene: number;
  script: Script | null;
  failure: string | null;
  bible: Bible;
  stills: Stills;
  jobs: Job[];
  action: (state: SaveState, script: Script) => Promise<SaveState>;
}) {
  const names = useNames();
  const place = scenePlace(useNumbering(), scene);
  const [state, dispatch, pending] = useActionState(action, undefined);
  const { refusal } = useLiveJobs(projectId, jobs);
  // From the page's own jobs rather than those followed: they come with the script as it is now, so saving that waited
  // for a script is only offered again once the form knows of it. One written whole between two looks at the jobs is
  // still met late (see the script editor in docs/backlog.md).
  const busy = editsWait(jobs);
  // Why writing this scene's script last failed, and whether that's news, to be announced: then it's why saving is
  // offered again. What the form knows of it is kept from one page to the next (scriptFailure says how it goes on):
  // from the page's own jobs, like busy, so it comes with the page that has the new failure. Kept only when it differs,
  // so a page the form knows already renders once.
  const [known, setKnown] = useState(() => scriptFailure(null, failure, jobs, scene));
  const told = scriptFailure(known, failure, jobs, scene);
  if (!sameValue(told, known)) setKnown(told);
  const failed = told.shown;
  const current = useMemo(() => toScriptInput(script), [script]);
  // The script the form started from, to tell what's changed since: as the page opened with it, or a newer one opened
  // since.
  const [started, setStarted] = useState(current);
  const [input, setInput] = useState(started);
  // How many newer scripts were opened: the shots' cards start afresh with each, though their keys are the same.
  const [opened, setOpened] = useState(0);
  const [invalid, setInvalid] = useState<string | null>(null);
  // What the last save said when a newer script was opened: it was about the script that's gone.
  const [past, setPast] = useState(state);
  const unsaved = scriptChanged(started, input);
  useLeaveWarning(unsaved);
  // Compared field by field, unlike unsaved: opening another script also loses what wouldn't be sent, such as the words
  // of a last frame that's off.
  const untouched = sameValue(started, input);
  const newer = scriptChanged(started, current);
  function open(next: ScriptInput) {
    setStarted(next);
    setInput(next);
    setOpened(opened + 1);
    setInvalid(null);
    setPast(state);
  }
  // Only as a script arrives, so taking back the last change later doesn't put another script in place.
  const [loaded, setLoaded] = useState(script);
  if (script !== loaded) {
    setLoaded(script);
    if (newer && untouched) open(current);
  }
  const back = `/projects/${encodeURIComponent(projectId)}/scenes/${scene}`;

  // The API says which reference images what a shot shows sends; only shots showing something new are asked about,
  // so typing a line asks for nothing.
  const [references, setReferences] = useState<KnownReferences>({ limits: [], byEntries: {} });
  const unknown = JSON.stringify([...new Set(input.shots.map(entriesKey))].filter((key) => !(key in references.byEntries)));
  useEffect(() => {
    const keys: string[] = JSON.parse(unknown);
    if (!keys.length) return;
    void shotReferences(projectId, keys.map((key) => JSON.parse(key))).then((result) => {
      if (!result) return;
      const found = Object.fromEntries(
        keys.map((key, index) => [key, { references: result.shots[index], picturedBy: result.pictured_by[index] }]),
      );
      setReferences((known) => ({ limits: result.limits, byEntries: { ...known.byEntries, ...found } }));
    });
  }, [projectId, unknown]);

  // What a shot was called in the script the form started from, which moving or removing shots changes.
  const placeBefore = ({ id }: ShotInput) => {
    const index = id ? started.shots.findIndex((each) => each.id === id) : -1;
    return index < 0 ? null : `Shot ${index + 1}`;
  };
  const setShots = (shots: ShotInput[]) => setInput({ ...input, shots });
  function move(index: number, by: number) {
    const shots = [...input.shots];
    [shots[index], shots[index + by]] = [shots[index + by], shots[index]];
    setShots(shots);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const problem = validateScript(input);
    setInvalid(problem);
    if (problem) return;
    startTransition(() => dispatch(fromScriptInput(input)));
  }

  const rail: RailItem[] = [
    { id: "summary", label: "Summary", icon: "story" },
    { id: "sound", label: "Music and ambience", icon: "track" },
    { id: "shots", label: "Shots", icon: "video", count: input.shots.length },
  ];
  const tracksOf = (kind: Track["kind"]) => bible.tracks.filter((track) => track.kind === kind);
  return (
    <RailLayout title={`${capitalized(names.scene)} ${place} script`} items={rail}>
      <form
        className={`${styles.form} ${controls.fields}`}
        onSubmit={submit}
        noValidate
        // A refresh or Back mustn't put back what the state doesn't have (Fields start afresh in docs/client.md).
        autoComplete="off"
      >
        <header>
          <LeaveLink href={back} className={styles.back} unsaved={unsaved} saving={pending}>
            ← <bdi>{projectTitle}</bdi>, {names.scene} {place}
          </LeaveLink>
          <p className={controls.eyebrow}>
            {capitalized(names.scene)} {String(place).padStart(2, "0")}
          </p>
          <h1>{script ? "Edit the script" : "Write the script"}</h1>
          <p className={controls.hint}>
            Saving makes a new take of the script; what the changed shots made goes out of date until it&apos;s made
            again.
          </p>
        </header>

        <Section id="summary" icon="story" title="Summary" hint={`What happens, in a few sentences. Later ${names.scenes} are written from it.`}>
          <label>
            Summary
            <textarea
              dir="auto"
              value={input.summary}
              onChange={(event) => setInput({ ...input, summary: event.target.value })}
              rows={3}
              placeholder="Mara climbs the lighthouse and finds the lamp already lit"
            />
          </label>
        </Section>

        <Section id="sound" icon="track" title="Music and ambience" hint="What plays under the whole scene.">
          <CueField
            label="Music"
            cue={input.music}
            tracks={tracksOf("music")}
            variations
            onChange={(music) => setInput({ ...input, music })}
          />
          <CueField
            label="Ambience"
            cue={input.ambience}
            tracks={tracksOf("ambience")}
            onChange={(ambience) => setInput({ ...input, ambience })}
          />
        </Section>

        <Section
          id="shots"
          icon="video"
          title="Shots"
          hint="In the order they play. Each gets a voice, a keyframe and a video, and an end frame where it ends on one."
        >
          {input.shots.map((shot, index) => (
            <ShotCard
              key={`${opened}/${shot.key}`}
              shot={shot}
              index={index}
              was={placeBefore(shot)}
              count={input.shots.length}
              earlier={input.shots.slice(0, index)}
              bible={bible}
              stills={stills}
              pictures={references.byEntries[entriesKey(shot)]}
              limits={references.limits}
              onChange={(change) => setShots(changed(input.shots, shot.key, change))}
              onMove={(by) => move(index, by)}
              onRemove={() =>
                setShots(
                  input.shots
                    .filter((each) => each.key !== shot.key)
                    // Nothing can match a removed shot.
                    .map((each) => (shot.id && each.matchShot === shot.id ? { ...each, matchShot: "" } : each)),
                )
              }
            />
          ))}
          <button type="button" className={styles.add} onClick={() => setShots([...input.shots, blankShot()])}>
            <Icon name="plus" size={16} />
            Add shot
          </button>
        </Section>

        <ActionBar
          notice={
            (refusal !== null || failed !== null || (newer && !pending)) && (
              <>
                {refusal !== null && (
                  <div className={styles.failure}>
                    <p role="alert" data-testid="session-refused">
                      {refusal === "/login" ? "Your session has ended" : "Your password has to be changed first"}, so
                      saving now would lose what&apos;s filled in here.{" "}
                      {refusal === "/login" ? "Log in again" : "Change it"} in another tab, then come back and save.
                    </p>
                    {/* In another tab: leaving this one would lose the script too. */}
                    <a href={refusal} target="_blank" rel="noreferrer" className={controls.secondary}>
                      {refusal === "/login" ? "Log in again" : "Change the password"}
                    </a>
                  </div>
                )}
                {failed !== null && (
                  <div className={styles.failure}>
                    {/* A new reason is a new paragraph, so it's announced whole. */}
                    <p key={failed} role={told.news ? "alert" : undefined} data-testid="script-failed">
                      {script ? "Writing another take of the script failed" : "Writing the script failed"}: {failed}
                    </p>
                    <LeaveLink
                      href={`${back}?output=script`}
                      className={controls.secondary}
                      unsaved={unsaved}
                      saving={pending}
                    >
                      See its takes
                    </LeaveLink>
                  </div>
                )}
                {/* Not while saving: the newer script may be the one just saved. */}
                {newer && !pending && (
                  <>
                    <p role="status">
                      The {names.scene}&apos;s script has changed since this was opened. Saving puts yours in use
                      instead; the other stays among its takes.
                    </p>
                    <ConfirmDialog
                      trigger={(ask) => (
                        <button
                          type="button"
                          className={controls.secondary}
                          onClick={() => (untouched ? open(current) : ask())}
                        >
                          Open the new script
                        </button>
                      )}
                      title="Open the new script?"
                      confirm="Open it"
                      cancel="Keep editing"
                      onConfirm={() => open(current)}
                    >
                      Your changes aren&apos;t saved: opening it loses what&apos;s filled in here.
                    </ConfirmDialog>
                  </>
                )}
              </>
            )
          }
          error={invalid ?? (state === past ? undefined : state?.error)}
          summary={`${input.shots.length} shot${input.shots.length === 1 ? "" : "s"}${busy ? " · wait until the script being written is done to save" : ""}`}
        >
          <LeaveLink href={back} className={controls.secondary} unsaved={unsaved} saving={pending}>
            Cancel
          </LeaveLink>
          <button type="submit" className={controls.primary} disabled={pending || busy || refusal !== null}>
            <Icon name="document" size={16} />
            {pending ? "Saving…" : "Save script"}
          </button>
        </ActionBar>
      </form>
    </RailLayout>
  );
}

/**
 * The scene's music or ambience: none, new (described), a track as it is, or (variations) new music based on one, and
 * what the captions call it.
 */
function CueField({
  label,
  cue,
  tracks,
  variations = false,
  onChange,
}: {
  label: string;
  cue: CueInput;
  tracks: Bible["tracks"];
  variations?: boolean;
  onChange: (cue: CueInput) => void;
}) {
  const what = label.toLowerCase();
  return (
    <div className={styles.cue}>
      <label>
        {label}
        <select value={cue.mode} onChange={(event) => onChange({ ...cue, mode: event.target.value as CueInput["mode"] })}>
          <option value="none">None</option>
          <option value="new">New {what}</option>
          {tracks.length > 0 && <option value="track">One of the project&apos;s tracks, as it is</option>}
          {variations && tracks.length > 0 && <option value="variation">New, based on one of the project&apos;s tracks</option>}
        </select>
      </label>
      {(cue.mode === "track" || cue.mode === "variation") && (
        <label>
          Track
          <select value={cue.track} onChange={(event) => onChange({ ...cue, track: event.target.value })}>
            <option value="">Choose a track</option>
            {tracks.map((track) => (
              <option key={track.id} value={track.id}>
                {track.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {(cue.mode === "new" || cue.mode === "variation") && (
        <label>
          What it sounds like
          <textarea
            dir="auto"
            value={cue.description}
            onChange={(event) => onChange({ ...cue, description: event.target.value })}
            rows={2}
            placeholder={label === "Music" ? "Low strings, slow and uneasy" : "Wind, surf on rocks, a distant foghorn"}
          />
        </label>
      )}
      {cue.mode !== "none" && (
        <label>
          In the captions <span className={controls.optional}>{label === "Music" ? "without it, “Music”" : "without it, not mentioned"}</span>
          <input
            dir="auto"
            value={cue.caption}
            onChange={(event) => onChange({ ...cue, caption: event.target.value })}
            placeholder={label === "Music" ? "Uneasy strings" : "Wind and surf"}
          />
        </label>
      )}
    </div>
  );
}

/**
 * One shot: what it shows, its camera and place, who and what is in it, its line, and its sound effects. was: what it
 * was called in the script the form started from, null for a new shot. pictures: its reference images, once the API
 * said, with what each step's model takes (limits).
 */
function ShotCard({
  shot,
  index,
  was,
  count,
  earlier,
  bible,
  stills,
  pictures,
  limits,
  onChange,
  onMove,
  onRemove,
}: {
  shot: ShotInput;
  index: number;
  was: string | null;
  count: number;
  // The shots before it, which it can match.
  earlier: ShotInput[];
  bible: Bible;
  stills: Stills;
  pictures: ShotPictures | undefined;
  limits: ReferenceLimit[];
  onChange: (change: Partial<ShotInput>) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}) {
  const name = `Shot ${index + 1}`;
  // The shot as its card started, for the places of what's unticked and ticked again.
  const [started] = useState(shot);
  // The shot's entries with images besides their main one, whose images to show can be chosen.
  const shown = [
    ...bible.characters.filter((each) => shot.characters.includes(each.id)),
    ...bible.locations.filter((each) => each.id === shot.location),
    ...bible.props.filter((each) => shot.props.includes(each.id)),
  ].filter((entry) => entry.images.length);
  const entriesOf = { character: bible.characters, location: bible.locations, prop: bible.props };
  const nameOf = ({ kind, id, image }: ShotReference) => {
    if (kind === "shot") {
      const place = earlier.findIndex((each) => each.id === id);
      return place < 0 ? "its own keyframe" : `Shot ${place + 1}'s keyframe`;
    }
    const entry = entriesOf[kind].find((each) => each.id === id);
    const label = entry?.images.find((each) => each.id === image)?.label;
    return `${entry?.name ?? id}${label ? ` (${label})` : ""}`;
  };
  const note = pictures && referenceNote(pictures.references, limits, nameOf, pictures.picturedBy);
  const frames = framesNote(shot, stills.video);
  // Earlier shots it can match: saved ones (a new shot has no ID yet) with keyframes.
  const matchable = earlier.flatMap((each, place) => (each.id && each.keyframe ? [{ id: each.id, place }] : []));
  const effectTracks = bible.tracks.filter((track) => track.kind === "effect");
  return (
    <fieldset className={styles.shot} aria-label={name}>
      <legend>
        {name}
        {/* A moved shot keeps its ID, and with it what was made for it. */}
        {!shot.id && <span className={styles.shotId}>new</span>}
        {was && was !== name && <span className={styles.shotId}>was {was}</span>}
      </legend>
      <div className={styles.shotTools}>
        <button type="button" onClick={() => onMove(-1)} disabled={index === 0} aria-label={`Move ${name} up`}>
          ↑
        </button>
        <button type="button" onClick={() => onMove(1)} disabled={index === count - 1} aria-label={`Move ${name} down`}>
          ↓
        </button>
        <button type="button" className={styles.remove} onClick={onRemove} disabled={count === 1}>
          Remove shot
        </button>
      </div>

      <label className={styles.wide}>
        What happens
        <textarea
          dir="auto"
          value={shot.visual}
          onChange={(event) => onChange({ visual: event.target.value })}
          rows={2}
          placeholder="Mara looks up at the lamp, rain on the glass"
        />
      </label>
      <label className={styles.wide}>
        First frame <span className={controls.optional}>optional</span>
        <textarea
          dir="auto"
          value={shot.firstFrame}
          onChange={(event) => onChange({ firstFrame: event.target.value })}
          rows={2}
          placeholder="Mara at the window, eyes down, rain on the glass"
          aria-describedby={`first-frame-${shot.key}`}
        />
      </label>
      <p id={`first-frame-${shot.key}`} className={`${controls.hint} ${styles.lineHint}`}>
        The picture the shot opens on, before what happens: its keyframe shows this, and its video starts from it. Empty, the
        keyframe pictures what happens, and picks a moment of it.
      </p>
      {stills.optionalKeyframes && (
        <label className={`${styles.wide} ${styles.check}`}>
          <input type="checkbox" checked={shot.keyframe} onChange={(event) => onChange({ keyframe: event.target.checked })} />
          Starts from a keyframe
          <span className={controls.hint}>Off, its video is made from what happens and its reference images, for fast action or a moving camera.</span>
        </label>
      )}
      {shot.keyframe && (
        <>
          <label className={`${styles.wide} ${styles.check}`}>
            <input type="checkbox" checked={shot.endFrame} onChange={(event) => onChange({ endFrame: event.target.checked })} />
            Ends on an end frame
          </label>
          {shot.endFrame && (
            <label className={styles.wide}>
              Last frame
              <textarea
                dir="auto"
                value={shot.lastFrame}
                onChange={(event) => onChange({ lastFrame: event.target.value })}
                rows={2}
                placeholder="Mara at the window, looking out at the rain"
                aria-describedby={`last-frame-${shot.key}`}
              />
            </label>
          )}
          {shot.endFrame && (
            <p id={`last-frame-${shot.key}`} className={`${controls.hint} ${styles.lineHint}`}>
              The picture the shot ends on: its end frame shows this, drawn with its keyframe, and its video ends on it.
            </p>
          )}
          {matchable.length > 0 && (
            <label>
              Matches
              <select value={shot.matchShot} onChange={(event) => onChange({ matchShot: event.target.value })}>
                <option value="">No other shot</option>
                {matchable.map(({ id, place }) => (
                  <option key={id} value={id}>
                    Shot {place + 1}
                  </option>
                ))}
              </select>
              <span className={controls.hint}>Its keyframe is drawn with that shot&apos;s, keeping its place, clothes and light.</span>
            </label>
          )}
          {matchable.length > 0 && shot.matchShot && (
            <label className={`${styles.wide} ${styles.check}`}>
              <input type="checkbox" checked={shot.crop} onChange={(event) => onChange({ crop: event.target.checked })} />
              Cropped out of that shot&apos;s keyframe
              <span className={controls.hint}>
                For the same moment seen nearer from the same angle: its keyframe is a piece of that one, enlarged, so everything stays exactly as it is
                there. The keyframe&apos;s panel shows where it&apos;s cut.
              </span>
            </label>
          )}
        </>
      )}
      {frames && <p className={`${styles.wide} ${styles.leftOut}`}>{frames}</p>}
      <label>
        Camera <span className={controls.optional}>optional</span>
        <input dir="auto" value={shot.camera} onChange={(event) => onChange({ camera: event.target.value })} placeholder="Slow push-in, low angle" />
      </label>
      <label>
        Location
        <select value={shot.location} onChange={(event) => onChange({ location: event.target.value })}>
          <option value="">None</option>
          {bible.locations.map((location) => (
            <option key={location.id} value={location.id}>
              {location.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Length in seconds <span className={controls.optional}>optional</span>
        <input
          inputMode="decimal"
          value={shot.seconds}
          onChange={(event) => onChange({ seconds: event.target.value })}
          placeholder="Just long enough for its line"
        />
      </label>

      <Chips
        label="Characters in it"
        choices={bible.characters}
        started={started.characters}
        chosen={shot.characters}
        onChange={(characters) => onChange({ characters })}
      />
      <Chips
        label="Props in it"
        choices={bible.props}
        started={started.props}
        chosen={shot.props}
        onChange={(props) => onChange({ props })}
      />
      {shown.map((entry) => (
        <Chips
          key={entry.id}
          label={<>Images of <bdi>{entry.name}</bdi></>}
          hint="None chosen shows the main one."
          choices={[{ id: "main", name: "Main" }, ...entry.images.map(({ id, label }) => ({ id, name: label }))]}
          started={started.images[entry.id] ?? []}
          chosen={shot.images[entry.id] ?? []}
          onChange={(ids) => onChange({ images: { ...shot.images, [entry.id]: ids } })}
        />
      ))}
      {note && (
        <div className={`${styles.wide} ${styles.references}`} aria-live="polite">
          <p className={controls.hint}>{note.summary}</p>
          {note.leftOut.map((text) => (
            <p key={text} className={styles.leftOut}>
              {text}
            </p>
          ))}
        </div>
      )}

      <div className={styles.lineRow}>
        <label>
          Line
          <select
            value={shot.lineKind === "dialogue" ? shot.speaker || "?" : ""}
            onChange={(event) => {
              const speaker = event.target.value;
              onChange(speaker ? { lineKind: "dialogue", speaker: speaker === "?" ? "" : speaker } : { lineKind: "narration", speaker: "" });
            }}
          >
            <option value="">Spoken by the narrator</option>
            {bible.characters.map((character) => (
              <option key={character.id} value={character.id}>
                Said by {character.name}
              </option>
            ))}
            {shot.lineKind === "dialogue" && !shot.speaker && <option value="?">Said by…</option>}
          </select>
        </label>
        <label>
          Words <span className={controls.optional}>{shot.lineKind === "dialogue" ? "lip-synced" : "optional"}</span>
          <textarea
            dir="auto"
            value={shot.line}
            onChange={(event) => onChange({ line: event.target.value })}
            rows={2}
            placeholder={shot.lineKind === "dialogue" ? "Who's there?" : "Nobody had lit the lamp in years."}
          />
        </label>
        {shot.line.trim() && (
          <label>
            Starts at (s)
            <input
              inputMode="decimal"
              value={shot.lineStart}
              onChange={(event) => onChange({ lineStart: event.target.value })}
              aria-describedby={`line-start-${shot.key}`}
            />
          </label>
        )}
        {shot.line.trim() && (
          <p id={`line-start-${shot.key}`} className={`${controls.hint} ${styles.lineHint}`}>
            {shot.lineKind === "dialogue"
              ? "For action before the line, so the speaker's mouth is free when it starts. Changing it remakes the lip sync, and the video if the shot then needs a longer clip."
              : "For action before the line. Changing it remakes the video if the shot then needs a longer clip."}
          </p>
        )}
      </div>

      <div className={styles.wide}>
        <p className={controls.fieldLabel}>Sound effects</p>
        {shot.sounds.map((sound, number) => (
          <SoundRow
            key={sound.key}
            sound={sound}
            name={`${name}, sound effect ${number + 1}`}
            tracks={effectTracks}
            onChange={(change) => onChange({ sounds: changed(shot.sounds, sound.key, change) })}
            onRemove={() => onChange({ sounds: shot.sounds.filter((each) => each.key !== sound.key) })}
          />
        ))}
        <button type="button" className={styles.addSmall} onClick={() => onChange({ sounds: [...shot.sounds, blankSound()] })}>
          <Icon name="plus" size={14} />
          Add sound effect
        </button>
      </div>
    </fieldset>
  );
}

/** A sound effect: what it is (or one of the project's effect tracks), when it starts in the shot, how long it lasts. */
function SoundRow({
  sound,
  name,
  tracks,
  onChange,
  onRemove,
}: {
  sound: SoundInput;
  name: string;
  tracks: Bible["tracks"];
  onChange: (change: Partial<SoundInput>) => void;
  onRemove: () => void;
}) {
  return (
    <fieldset className={styles.sound} aria-label={name}>
      {tracks.length > 0 && (
        <label>
          Sound
          <select value={sound.track} onChange={(event) => onChange({ track: event.target.value })}>
            <option value="">New, as described</option>
            {tracks.map((track) => (
              <option key={track.id} value={track.id}>
                The track “{track.name}”
              </option>
            ))}
          </select>
        </label>
      )}
      {!sound.track && (
        <label className={styles.soundWhat}>
          What it is
          <input dir="auto" value={sound.description} onChange={(event) => onChange({ description: event.target.value })} placeholder="A door slams" />
        </label>
      )}
      <label className={styles.seconds}>
        Starts at (s)
        <input inputMode="decimal" value={sound.start} onChange={(event) => onChange({ start: event.target.value })} />
      </label>
      {!sound.track && (
        <label className={styles.seconds}>
          Lasts (s)
          <input inputMode="decimal" value={sound.duration} onChange={(event) => onChange({ duration: event.target.value })} />
        </label>
      )}
      <button type="button" className={styles.remove} onClick={onRemove} aria-label={`Remove ${name}`}>
        Remove
      </button>
    </fieldset>
  );
}

/** Checkboxes as chips: which of choices are chosen. started: those the shot started with, in their order (see toggled). */
function Chips({
  label,
  hint,
  choices,
  started,
  chosen,
  onChange,
}: {
  label: ReactNode;
  hint?: string;
  choices: { id: string; name: string }[];
  started: string[];
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  if (!choices.length) return null;
  return (
    <fieldset className={styles.chips}>
      <legend className={controls.fieldLabel}>
        {label} {hint && <span className={controls.optional}>{hint}</span>}
      </legend>
      {choices.map((choice) => (
        <label key={choice.id} className={styles.chip}>
          <input
            type="checkbox"
            checked={chosen.includes(choice.id)}
            onChange={(event) => onChange(toggled(started, chosen, choice.id, event.target.checked))}
          />
          <bdi>{choice.name}</bdi>
        </label>
      ))}
    </fieldset>
  );
}
