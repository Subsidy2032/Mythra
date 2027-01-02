"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useReducer, useRef, useState, useTransition, type KeyboardEvent } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { useNames } from "@/components/names";
import { useNumbering, useSceneLabels } from "@/components/numbering";
import type { Graphic, ProjectRules, SceneEdit, Timeline } from "@/lib/api";
import type { ActionState } from "@/lib/action-errors";
import { scenePlace } from "@/lib/numbering";
import { previewNotes } from "@/lib/preview-notes";
import { andList } from "@/lib/project-form";
import { EDITS_WAIT } from "@/lib/scene-board";
import { capitalized } from "@/lib/workflow";
import {
  cardAt,
  cardBox,
  clock,
  draftOf,
  edgeHere,
  history,
  historyOf,
  isChanged,
  layOut,
  lipSyncMoved,
  mixPlan,
  pictureAt,
  removable,
  setEffectRemoved,
  toRequest,
  type Draft,
  type Item,
  type Layout,
} from "@/lib/timeline";

import { followJobs } from "../../../use-live-jobs";
import styles from "./editor.module.css";
import { Inspector } from "./inspector";
import { Preview, SPEEDS, type LoadedSound, type Speed } from "./preview";
import { Tracks, type Selection, type View } from "./tracks";

/** One of the project's graphics, with the URL it's shown from. */
export type EditorGraphic = Graphic & { url: string };

/**
 * The files the editor shows and plays, as URLs (null for what isn't made yet): each shot's picture and the image it's
 * shown by, by shot ID, and the sounds by their key in the mix (lineKey, effectKey, "music", "ambience"). lines: what
 * each shot's line says. visuals: what the script says happens in each shot, which it's shown by while it has no
 * picture. outOfDate: what's shown and played as it was before what it's made from changed: shots, for their pictures,
 * and sounds by their key. clipBeds: of the music and ambience, what the scene has and its clips are made with. graphics:
 * the project's, which an end card shows one of.
 */
export type EditorMedia = {
  pictures: Record<string, string | null>;
  posters: Record<string, string | null>;
  sounds: Record<string, string | null>;
  lines: Record<string, string>;
  visuals: Record<string, string>;
  outOfDate: string[];
  clipBeds: string[];
  graphics: EditorGraphic[];
};

/** Adds an image (form field "image") to the project's graphics, by the name given. */
export type AddGraphic = (name: string, form: FormData) => Promise<{ graphic: EditorGraphic } | { error: string }>;

// The most the timeline zooms in to, in pixels a second.
const MAX_ZOOM = 240;
// How far a clip may be from where it should be before it's moved there: more while it plays, since moving it stalls it.
const DRIFT_PLAYING = 0.15;
const DRIFT_PAUSED = 0.03;
// How long before the preview's end the picture is taken from, once it has stopped there.
const LAST_FRAME = 0.02;


/**
 * The editor of a scene, or of one of its shots (only): the picture, a timeline of everything in it, and the values of
 * what's selected, over the whole window. Changes are seen and heard at once, played in the browser from the scene's
 * own files, and saved together; the page behind then shows what went out of date. save: the action that saves an
 * edit, and with steps, queues those to put the scene together again. assemble: those steps, or null when something
 * else has to be made first. busy: a script is being written, so saving waits. addGraphic: uploads a graphic for the end card.
 */
export function Editor({
  scene,
  timeline,
  rules,
  media,
  only,
  closeHref,
  busy,
  assemble,
  save,
  addGraphic,
}: {
  scene: number;
  timeline: Timeline;
  rules: ProjectRules;
  media: EditorMedia;
  only: string | null;
  closeHref: string;
  busy: boolean;
  assemble: string[] | null;
  save: (edit: SceneEdit, steps: string[]) => Promise<ActionState>;
  addGraphic: AddGraphic;
}) {
  const names = useNames();
  const labels = useSceneLabels();
  const numbering = useNumbering();
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const room = useRef<HTMLDivElement>(null);
  const [state, dispatch] = useReducer(history<Draft>, timeline, (saved) => historyOf(draftOf(saved)));
  const draft = state.present;
  const [selection, setSelection] = useState<Selection>(only ? { kind: "shot", shot: only } : null);
  const [zoomed, setZoomed] = useState<number | null>(null);
  const [available, setAvailable] = useState(960);
  const [withBeds, setWithBeds] = useState(false);
  const [asking, setAsking] = useState(false);
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  // The project's graphics, with those uploaded here since it opened.
  const [graphics, setGraphics] = useState(media.graphics);

  const layout = useMemo(() => layOut(timeline, draft.editing, rules), [timeline, draft.editing, rules]);
  const place = only ? layout.shots.find((each) => each.id === only) : undefined;
  // A shot's editor shows its whole clip, cut-off parts included, and plays what's left of it.
  const view: View = place ? { origin: place.start - place.offset, seconds: place.clipSeconds } : { origin: 0, seconds: layout.seconds };
  const range = useMemo<[number, number]>(
    () => (place ? [place.start, place.start + place.seconds] : [0, layout.seconds]),
    [place, layout.seconds],
  );
  const plan = useMemo(
    () => mixPlan(timeline, draft, rules, only ? { shot: only, beds: withBeds } : undefined),
    [timeline, draft, rules, only, withBeds],
  );
  const { preview, loaded, failed, playing, speed, setSpeed } = usePreview(media.sounds);
  useEffect(() => preview.setScene(plan, rules.mix, range), [preview, plan, rules.mix, range]);

  const fit = Math.max(available / Math.max(view.seconds, 0.1), 8);
  const zoom = Math.min(Math.max(zoomed ?? fit, fit), Math.max(MAX_ZOOM, fit));
  const changed = isChanged(timeline, draft);
  const resynced = lipSyncMoved(timeline, draft);
  // Opened as "Preview the scene" while a shot has no video.
  const unfilmed = !only && timeline.shots.some((shot) => shot.video_take === null);
  const notes = previewNotes(timeline, draft, media, labels, only);

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  useEffect(() => {
    // The part of the timeline that's in view (in tracks.tsx), which the whole scene fits when it isn't zoomed in.
    const element = room.current?.querySelector("[data-timeline-view]");
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setAvailable(Math.max(entry.contentRect.width, 200)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const change = (next: Draft, gesture?: string) => dispatch({ type: "change", draft: next, gesture });
  // How long the music's and ambience's files last, once the preview has read them.
  const bedSeconds = { music: loaded.music?.seconds, ambience: loaded.ambience?.seconds };
  /** Starts, or ends, something at the time the preview stands at (see edgeHere). */
  function here(item: Item, side: "start" | "end") {
    change(edgeHere(timeline, draft, rules, item, side, preview.now(), bedSeconds));
    // A shot cut at its start still starts where it did, with what was at that time: the time goes there with it.
    const shot = item.kind === "shot" ? layout.shots.find((each) => each.id === item.shot) : undefined;
    if (shot && side === "start") preview.seek(shot.start);
  }
  const leave = () => {
    if (changed) setAsking(true);
    else dialog.current?.close();
  };

  function send(steps: string[]) {
    startPending(async () => {
      const result = await save(toRequest(timeline, draft), steps);
      setError(result?.error ?? null);
      // Those queued before one was refused too.
      followJobs(result?.queued ?? []);
      if (result?.error) return;
      // What was saved is what the page now has.
      dispatch({ type: "reset", draft });
      router.replace(closeHref, { scroll: false });
      router.refresh();
    });
  }

  function shortcut(event: KeyboardEvent<HTMLDialogElement>) {
    const target = event.target as HTMLElement;
    const typing = target.closest("input, textarea, select") !== null;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z" && !typing) {
      event.preventDefault();
      dispatch({ type: event.shiftKey ? "redo" : "undo" });
    } else if (event.key === " " && !typing && target.closest("button, a, [role=button]") === null) {
      event.preventDefault();
      preview.toggle();
    } else if ((event.key === "[" || event.key === "]") && !typing && selection && selection.kind !== "cut") {
      event.preventDefault();
      here(selection, event.key === "[" ? "start" : "end");
    } else if ((event.key === "Delete" || event.key === "Backspace") && !typing && selection?.kind === "effect" && removable(timeline, selection.effect)) {
      event.preventDefault();
      change(setEffectRemoved(draft, selection.effect, true));
    } else if ((event.key === "<" || event.key === ">") && !typing) {
      event.preventDefault();
      const next = SPEEDS[SPEEDS.indexOf(speed) + (event.key === "<" ? -1 : 1)];
      if (next) setSpeed(next);
    }
  }

  const title = only ? labels.shot(only) : `${capitalized(names.scene)} ${scenePlace(numbering, scene)}`;
  const busyTitle = busy ? EDITS_WAIT : undefined;
  return (
    <dialog
      ref={dialog}
      className={styles.editor}
      aria-labelledby="editor-title"
      onKeyDown={shortcut}
      // Escape asks first when there are changes to lose.
      onCancel={(event) => {
        if (!changed) return;
        event.preventDefault();
        setAsking(true);
      }}
      onClose={() => router.replace(closeHref, { scroll: false })}
    >
      <div className={styles.window}>
        <header className={styles.header}>
          <div>
            <p className={controls.eyebrow}>{unfilmed ? "Preview" : "Edit"}</p>
            <h2 id="editor-title">{title}</h2>
          </div>
          <div className={styles.headerActions}>
            <button type="button" className={styles.tool} disabled={!state.past.length} onClick={() => dispatch({ type: "undo" })}>
              <Icon name="undo" size={16} />
              Undo
            </button>
            <button type="button" className={styles.tool} disabled={!state.future.length} onClick={() => dispatch({ type: "redo" })}>
              <Icon name="redo" size={16} />
              Redo
            </button>
            <button type="button" className={styles.close} onClick={leave} aria-label="Close">
              ×
            </button>
          </div>
        </header>

        <Stage preview={preview} layout={layout} draft={draft} only={only} media={media} graphics={graphics} rules={rules} end={range[1]} />

        <div className={styles.transport}>
          <button type="button" className={styles.play} onClick={() => preview.toggle()} aria-label={playing ? "Pause" : "Play"}>
            <Icon name={playing ? "pause" : "play"} size={18} />
          </button>
          <Time preview={preview} range={range} />
          <label className={styles.speed}>
            Speed
            <select value={speed} onChange={(event) => setSpeed(Number(event.target.value) as Speed)}>
              {SPEEDS.map((each) => (
                <option key={each} value={each}>
                  {each}×
                </option>
              ))}
            </select>
          </label>
          {only && (timeline.music || timeline.ambience) && (
            <label className={styles.check}>
              <input type="checkbox" checked={withBeds} onChange={(event) => setWithBeds(event.target.checked)} />
              With the {names.scene}&apos;s music and ambience
            </label>
          )}
          <label className={styles.zoom}>
            Zoom
            <input
              type="range"
              min={fit}
              max={Math.max(MAX_ZOOM, fit)}
              step="any"
              value={zoom}
              onChange={(event) => setZoomed(Number(event.target.value))}
            />
          </label>
        </div>

        <div ref={room}>
          <Tracks
            timeline={timeline}
            draft={draft}
            layout={layout}
            rules={rules}
            view={view}
            zoom={zoom}
            only={only}
            selection={selection}
            onSelect={setSelection}
            onChange={change}
            preview={preview}
            loaded={loaded}
            posters={media.posters}
            lines={media.lines}
            graphics={graphics}
          />
        </div>

        <Inspector
          timeline={timeline}
          draft={draft}
          layout={layout}
          rules={rules}
          selection={selection}
          only={only}
          preview={preview}
          bedSeconds={bedSeconds}
          onChange={change}
          onHere={here}
          onSelect={setSelection}
          graphics={graphics}
          busy={busy}
          onAddGraphic={async (name, form) => {
            const result = await addGraphic(name, form);
            if ("graphic" in result) setGraphics((before) => [...before, result.graphic]);
            return result;
          }}
        />

        <footer className={styles.footer}>
          <div className={styles.notes}>
            {notes.length > 0 && <p className={styles.unmade}>{notes.join(" ")}</p>}
            <p className={controls.hint}>
              The preview plays the {names.scene}&apos;s own files as they&apos;re mixed here; the finished {names.scene} is
              also brought to the {names.project}&apos;s loudness. Saving only puts the captions and the whole{" "}
              {names.scene} out of date.
            </p>
            {failed.length > 0 && (
              <p className={controls.hint}>
                {failed.length === 1 ? "One sound" : `${failed.length} sounds`} can&apos;t be played in this browser, so the
                preview leaves {failed.length === 1 ? "it" : "them"} out.
              </p>
            )}
            {timeline.problems.map((problem) => (
              <p key={problem} className={styles.warning}>
                As saved, the {names.scene} can&apos;t be put together: {problem}
              </p>
            ))}
            {resynced.length > 0 && (
              <p className={styles.warning}>
                Saving moves the lip-synced line of {andList(resynced.map(labels.shot))}, so lip sync has to be made again
                before the {names.scene} can be put together.
              </p>
            )}
            {error && (
              <p className={controls.error} role="alert">
                {error}
              </p>
            )}
          </div>
          {asking ? (
            <div className={styles.footerActions} role="alertdialog" aria-label="Discard your changes?">
              <span>Discard your changes?</span>
              <button type="button" className={controls.secondary} autoFocus onClick={() => setAsking(false)}>
                Keep editing
              </button>
              <button type="button" className={controls.secondary} onClick={() => dialog.current?.close()}>
                Discard
              </button>
            </div>
          ) : (
            <div className={styles.footerActions}>
              <button type="button" className={controls.secondary} onClick={leave}>
                Cancel
              </button>
              <button
                type="button"
                className={assemble && !resynced.length ? controls.secondary : controls.primary}
                disabled={!changed || pending || busy}
                title={busyTitle}
                onClick={() => send([])}
              >
                {pending ? "Saving…" : "Save"}
              </button>
              {assemble && !resynced.length && (
                <button
                  type="button"
                  className={controls.primary}
                  disabled={!changed || pending || busy}
                  title={busyTitle}
                  onClick={() => send(assemble)}
                >
                  Save and put together
                </button>
              )}
            </div>
          )}
        </footer>
      </div>
    </dialog>
  );
}

/**
 * The preview of the editor's sounds, with which of them are loaded, which can't be played, whether it plays, and the
 * speed it plays at, with a way to change it.
 */
function usePreview(sounds: Record<string, string | null>) {
  const [preview] = useState(() => new Preview());
  const [loaded, setLoaded] = useState<Record<string, LoadedSound>>({});
  const [failed, setFailed] = useState<string[]>([]);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(1);
  useEffect(() => {
    preview.open();
    const stop = preview.subscribe((_time, plays) => {
      setPlaying(plays);
      setSpeed(preview.speed);
    });
    return () => {
      stop();
      preview.close();
    };
  }, [preview]);
  useEffect(() => {
    preview.load(
      sounds,
      (key, sound) => setLoaded((before) => ({ ...before, [key]: sound })),
      (key) => setFailed((before) => (before.includes(key) ? before : [...before, key])),
    );
  }, [preview, sounds]);
  return { preview, loaded, failed, playing, speed, setSpeed: (next: Speed) => preview.setSpeed(next) };
}

/** The time the preview stands at, out of how long it plays. */
function Time({ preview, range }: { preview: Preview; range: [number, number] }) {
  const output = useRef<HTMLOutputElement>(null);
  const [start, end] = range;
  useEffect(
    () =>
      preview.subscribe((time) => {
        if (output.current) output.current.textContent = `${clock(time - start)} / ${clock(end - start)}`;
      }),
    [preview, start, end],
  );
  return <output ref={output} className={styles.time} aria-label="Time" />;
}

/**
 * The picture at the time the preview stands at: each shot's clip, one over the other, shown as the scene shows it
 * then (see pictureAt) and kept at the moment it should be at, with the end card over them (see cardAt). A shot
 * without a clip yet is shown by its image, or while it has none, by what the script says happens in it. end: when the
 * preview stops, where the picture stays on its last frame.
 */
function Stage({
  preview,
  layout,
  draft,
  only,
  media,
  graphics,
  rules,
  end,
}: {
  preview: Preview;
  layout: Layout;
  draft: Draft;
  only: string | null;
  media: EditorMedia;
  graphics: EditorGraphic[];
  rules: ProjectRules;
  end: number;
}) {
  const labels = useSceneLabels();
  const stage = useRef<HTMLDivElement>(null);
  const card = only ? null : draft.editing.end_card;
  const graphic = card ? graphics.find((each) => each.id === card.graphic) : undefined;
  useEffect(
    () =>
      preview.subscribe((time, playing) => {
        const now = Math.min(time, end - LAST_FRAME);
        const element = stage.current;
        if (card && element) {
          const look = cardAt(layout, draft.editing, now);
          const show = (name: string, opacity: number) => {
            const layer = element.querySelector<HTMLElement>(`[data-card="${name}"]`);
            if (layer) layer.style.opacity = String(opacity);
          };
          show("background", look.background ? 1 : 0);
          show("graphic", look.opacity);
          show("dark", look.darkness);
          const image = element.querySelector<HTMLElement>('[data-card="graphic"]');
          if (image && graphic) {
            const box = cardBox(card, graphic, { width: element.clientWidth, height: element.clientHeight }, rules.card_margin);
            Object.assign(image.style, {
              left: `${box.left * 100}%`,
              top: `${box.top * 100}%`,
              width: `${box.width * 100}%`,
              height: `${box.height * 100}%`,
            });
          }
        }
        const layers = pictureAt(layout, draft.editing, now, only ?? undefined);
        for (const element of stage.current?.querySelectorAll<HTMLElement>("[data-shot]") ?? []) {
          const index = layers.findIndex((layer) => layer.id === element.dataset.shot);
          const layer = layers[index];
          element.style.opacity = layer ? String(layer.opacity) : "0";
          element.style.zIndex = String(index + 1);
          if (!(element instanceof HTMLVideoElement)) continue;
          if (element.playbackRate !== preview.speed) element.playbackRate = preview.speed;
          if (!layer) {
            if (!element.paused) element.pause();
            continue;
          }
          const off = Math.abs(element.currentTime - layer.clipTime);
          // Played faster, a clip runs further off between ticks.
          if (off > (playing ? DRIFT_PLAYING * Math.max(preview.speed, 1) : DRIFT_PAUSED)) element.currentTime = layer.clipTime;
          if (playing && element.paused) void element.play().catch(() => undefined);
          if (!playing && !element.paused) element.pause();
        }
      }),
    [preview, layout, draft.editing, only, end, card, graphic, rules.card_margin],
  );
  return (
    <div ref={stage} className={styles.stage} aria-label="Picture">
      {/* Behind the clips: what the last shot fades out to when the card is held after it. */}
      {card && <div data-card="background" style={{ background: card.background }} />}
      {layout.shots.map(({ id }) => {
        const [picture, poster] = [media.pictures[id], media.posters[id]];
        // Without a poster, so it shows the frame it stands at before it has played.
        if (picture) return <video key={id} data-shot={id} src={picture} muted playsInline preload="auto" />;
        // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
        if (poster) return <img key={id} data-shot={id} src={poster} alt="" />;
        return (
          <p key={id} data-shot={id} className={styles.unseen}>
            <strong>{labels.shot(id)}</strong>
            <span dir="auto">{media.visuals[id]}</span>
          </p>
        );
      })}
      {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
      {card && graphic && <img data-card="graphic" className={styles.cardGraphic} src={graphic.url} alt="" />}
      {card && <div data-card="dark" className={styles.cardDark} />}
    </div>
  );
}
