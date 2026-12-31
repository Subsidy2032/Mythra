"use client";

import { useEffect, useRef, useState } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import type { Slot, StepInfo, Take } from "@/lib/api";
import { takeNotices, type OutOfDate } from "@/lib/scene-board";
import { MOST_COMPARED, takesToCompare } from "@/lib/takes";

import { ClipsPlayer } from "./clips-player";
import { chooseTake, type Output } from "./take-actions";
import styles from "./take-drawer.module.css";
import type { useRun } from "./use-run";

/** Pauses what plays on the page, but for the player given, so one take is heard at a time. */
function pauseOthers(playing?: HTMLMediaElement) {
  for (const player of document.querySelectorAll<HTMLMediaElement>("audio, video")) {
    if (player !== playing) player.pause();
  }
}

/**
 * An output's takes beside each other, over the take panel, to choose between them: each one's picture, clip or player,
 * how it was made (describe, the panel's own words), and "Use take N", with what that puts out of date (outOfDateBy, as
 * in TakeDrawer). Clips have one player for them all (ClipsPlayer), and one of them is heard: the take in use, until
 * "Hear" is pressed for another, or again for none. Using a take closes it, back to the panel; when it can't be used, it
 * stays open and says why under that take. Up to MOST_COMPARED are shown at once, and with more than two takes, which
 * are is chosen above them. looked: the take the panel shows. running: the panel's own way to run what's asked, so the
 * panel waits with it, and tells what failed once this is closed. tall: the project's pictures are upright, so two fit
 * beside each other on a phone. waits: why no take can be used now, if none can.
 *
 * It's rendered beside the panel's dialog, never inside it: React hands a dialog's close event on to what's around it,
 * though the browser doesn't, so closing this one would close the panel too.
 */
export function CompareTakes({
  projectId,
  output,
  step,
  title,
  slot,
  looked,
  urls,
  describe,
  outOfDateBy,
  running,
  tall,
  waits,
  onClose,
}: {
  projectId: string;
  output: Output;
  step: StepInfo;
  title: string;
  slot: Slot;
  looked: number | null;
  urls: Record<number, string>;
  describe: (take: Take) => string;
  outOfDateBy: Record<number, OutOfDate | null>;
  running: ReturnType<typeof useRun>;
  tall: boolean;
  waits?: string;
  onClose: () => void;
}) {
  const { takes, selected } = slot;
  const dialog = useRef<HTMLDialogElement>(null);
  const { pending, error, run } = running;
  // The last take "Use take N" was pressed for, which what went wrong is told under.
  const [asked, setAsked] = useState<number | null>(null);
  const [shown, setShown] = useState(() => takesToCompare(takes, selected, looked));
  const compared = takes.filter((take) => shown.includes(take.number));
  // Where the clips are, for their one player, and the take whose sound is heard, or null for none; the first one shown
  // when that take isn't.
  const stage = useRef<HTMLDivElement>(null);
  const [chosen, setChosen] = useState<number | null>(selected ?? compared[0].number);
  const heard = chosen === null || shown.includes(chosen) ? chosen : compared[0].number;

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
    // What the panel was playing would go on under it, out of reach.
    pauseOthers();
  }, []);

  const toggle = (number: number) =>
    setShown((current) =>
      current.includes(number) ? current.filter((each) => each !== number) : [...current, number],
    );
  return (
    <dialog
      ref={dialog}
      className={styles.compare}
      aria-labelledby="compare-takes-title"
      onClose={onClose}
      // A click on the backdrop targets the dialog itself.
      onClick={(event) => event.target === event.currentTarget && dialog.current?.close()}
    >
      <div className={styles.compareWindow}>
        <header className={styles.header}>
          <div>
            <p className={controls.eyebrow}>
              {step.label} · {title}
            </p>
            <h2 id="compare-takes-title">Compare takes</h2>
          </div>
          <button type="button" className={styles.close} onClick={() => dialog.current?.close()} aria-label="Close">
            ×
          </button>
        </header>

        {takes.length > 2 && (
          <div className={styles.inputs} role="group" aria-label="Takes shown">
            {takes.map(({ number }) => {
              const pressed = shown.includes(number);
              return (
                <button
                  key={number}
                  type="button"
                  className={styles.input}
                  aria-pressed={pressed}
                  // The last one shown stays.
                  disabled={pressed ? shown.length === 1 : shown.length >= MOST_COMPARED}
                  onClick={() => toggle(number)}
                >
                  Take {number}
                  {number === selected && <span className={styles.inUse}>In use</span>}
                </button>
              );
            })}
            {takes.length > MOST_COMPARED && (
              <p className={controls.hint}>Up to {MOST_COMPARED} at once: take one away to see another.</p>
            )}
          </div>
        )}

        {waits && (
          <p className={styles.costNote} role="status">
            {waits}.
          </p>
        )}

        {step.media === "video" && <ClipsPlayer stage={stage} shown={compared.map((take) => take.number).join()} />}

        <div ref={stage} className={styles.compared} data-tall={(tall && step.media !== "audio") || undefined}>
          {compared.map((take) => {
            const { number } = take;
            const outOfDate = number === selected ? null : outOfDateBy[number];
            return (
              <section key={number} className={styles.comparedTake} aria-labelledby={`compared-take-${number}`}>
                <TakeMedia number={number} media={step.media} url={urls[number]} heard={number === heard} />
                <div className={styles.takeName}>
                  <h3 id={`compared-take-${number}`}>Take {number}</h3>
                  {number === selected && <span className={styles.inUse}>In use</span>}
                  {step.media === "video" && (
                    <button
                      type="button"
                      className={`${styles.input} ${styles.hear}`}
                      aria-label={`Hear take ${number}`}
                      aria-pressed={number === heard}
                      onClick={() => setChosen(number === heard ? null : number)}
                    >
                      <Icon name="sound" size={14} />
                      Hear
                    </button>
                  )}
                </div>
                <p className={styles.takeMeta}>{describe(take)}</p>
                {number !== selected && (
                  <button
                    type="button"
                    className={controls.primary}
                    disabled={pending || !!waits}
                    title={waits}
                    onClick={() => {
                      setAsked(number);
                      // Closed rather than only taken off the page, so the focus goes back to where it was opened from.
                      run(() => chooseTake(projectId, output, number), () => dialog.current?.close());
                    }}
                  >
                    <Icon name="check" size={16} />
                    Use take {number}
                  </button>
                )}
                {error && number === asked && !pending && (
                  <p className={controls.error} role="alert">
                    {error}
                  </p>
                )}
                {takeNotices(outOfDate ? { take: number, outOfDate } : null, null).map((notice) => (
                  <p key={notice} className={styles.costNote} data-testid="take-dependents">
                    {notice}
                  </p>
                ))}
              </section>
            );
          })}
        </div>
      </div>
    </dialog>
  );
}

/**
 * A compared take's picture, or its sound's player, which pauses the others as it starts. A clip has no controls of its
 * own (see ClipsPlayer), and is silent but for the one heard.
 */
function TakeMedia({
  number,
  media,
  url,
  heard,
}: {
  number: number;
  media: StepInfo["media"];
  url: string;
  heard: boolean;
}) {
  const name = `Take ${number}`;
  const [unplayable, setUnplayable] = useState(false);
  if (media === "image") {
    // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
    return <img src={url} alt={name} />;
  }
  if (media === "audio") {
    const play = (event: { currentTarget: HTMLMediaElement }) => pauseOthers(event.currentTarget);
    return <audio src={url} controls preload="metadata" aria-label={name} onPlay={play} />;
  }
  // Shown by its own first frame: the panel's poster, the shot's keyframe, would make the clips all look the same.
  // Loaded ahead, so they can start together.
  return (
    <>
      <video
        src={`${url}#t=0.001`}
        playsInline
        preload="auto"
        aria-label={name}
        muted={!heard}
        onError={() => setUnplayable(true)}
      />
      {unplayable && <p className={styles.costNote}>This browser can&apos;t play this take, so it&apos;s left out.</p>}
    </>
  );
}
