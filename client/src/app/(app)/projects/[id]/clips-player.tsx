"use client";

import { useCallback, useEffect, useRef, useState, type PointerEvent, type RefObject } from "react";

import { Icon } from "@/components/icon";
import { ClipsInStep } from "@/lib/clips-in-step";
import { clock } from "@/lib/timeline";

import styles from "./take-drawer.module.css";

// How far an arrow key moves the clips, in seconds: about a frame.
const STEP_SECONDS = 0.04;

/**
 * One play button and time slider for the clips compared (see CompareTakes), which play and stop together (see
 * ClipsInStep). A click on a clip plays or pauses them all too, as it would in a player of its own. stage: the element
 * the clips are in. shown: which takes those are; when it changes, they stay at the moment they're at, and one that's
 * added joins them there once it has loaded. They stop when the page is put in the background, where the browser stops
 * the silent ones and plays the heard one on alone, and while the slider is held.
 */
export function ClipsPlayer({ stage, shown }: { stage: RefObject<HTMLElement | null>; shown: string }) {
  const [clips] = useState(() => new ClipsInStep(() => [...(stage.current?.querySelectorAll("video") ?? [])]));
  const [{ time, seconds, playing, waiting }, setStanding] = useState({
    ...{ time: 0, seconds: 0, playing: false, waiting: false },
  });
  // Whether they go on once the slider is let go.
  const resumes = useRef(false);

  /** Shows how the clips stand, after anything done with them. */
  const tell = useCallback(
    () => setStanding({ time: clips.time, seconds: clips.seconds, playing: clips.playing, waiting: clips.waiting }),
    [clips],
  );
  const moveTo = useCallback(
    (moment: number) => {
      clips.moveTo(moment);
      tell();
    },
    [clips, tell],
  );
  const toggle = useCallback(() => {
    if (clips.playing) clips.pause();
    else clips.play();
    tell();
  }, [clips, tell]);

  useEffect(() => {
    const element = stage.current;
    const gather = () => moveTo(clips.time);
    const click = (event: Event) => event.target instanceof HTMLVideoElement && toggle();
    // One started by the browser, as by a key that plays what was last heard: they all play.
    const started = (event: Event) => {
      if (event.target instanceof HTMLVideoElement && !event.target.paused && !clips.playing) toggle();
    };
    const hidden = () => document.hidden && clips.playing && toggle();
    gather();
    // A clip's loadedmetadata and play don't bubble: they're only heard here on their way down to the clip.
    element?.addEventListener("loadedmetadata", gather, { capture: true });
    element?.addEventListener("play", started, { capture: true });
    element?.addEventListener("click", click);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      element?.removeEventListener("loadedmetadata", gather, { capture: true });
      element?.removeEventListener("play", started, { capture: true });
      element?.removeEventListener("click", click);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [stage, shown, clips, moveTo, toggle]);

  useEffect(() => {
    if (!playing) return;
    let frame = requestAnimationFrame(function follow() {
      clips.follow();
      tell();
      frame = requestAnimationFrame(follow);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing, clips, tell]);

  /** Holds them while the slider is, so its thumb stays under the pointer and what's heard isn't cut into pieces. */
  function hold(event: PointerEvent<HTMLInputElement>) {
    if (!clips.playing) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    resumes.current = true;
    toggle();
  }
  function release() {
    if (resumes.current && !clips.playing && !clips.atEnd) toggle();
    resumes.current = false;
  }

  const length = clock(seconds);
  return (
    <div className={styles.clipsPlayer} role="group" aria-label="All the clips">
      <button
        type="button"
        className={styles.play}
        onClick={toggle}
        disabled={!seconds}
        aria-label={playing ? "Pause" : "Play"}
      >
        <Icon name={playing ? "pause" : "play"} size={18} />
      </button>
      <input
        type="range"
        aria-label="Time"
        // In whole seconds while it moves by itself, or a screen reader would have no end of news.
        aria-valuetext={`${clock(playing ? Math.floor(time) : time)} of ${length}`}
        min={0}
        max={seconds}
        step={STEP_SECONDS}
        value={time}
        disabled={!seconds}
        onChange={(event) => moveTo(Number(event.target.value))}
        onPointerDown={hold}
        onPointerUp={release}
        onPointerCancel={release}
      />
      <span className={styles.clipsTime}>
        {waiting && <span className={styles.clipsLoading}>Loading… </span>}
        {clock(time)} / {length}
      </span>
    </div>
  );
}
