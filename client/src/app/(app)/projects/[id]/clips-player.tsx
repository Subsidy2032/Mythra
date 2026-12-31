"use client";

import { useCallback, useEffect, useState, type RefObject } from "react";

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
 * added joins them there once it has loaded.
 */
export function ClipsPlayer({ stage, shown }: { stage: RefObject<HTMLElement | null>; shown: string }) {
  const [clips] = useState(() => new ClipsInStep(() => [...(stage.current?.querySelectorAll("video") ?? [])]));
  const [{ time, seconds, playing }, setStanding] = useState({ time: 0, seconds: 0, playing: false });

  /** Shows how the clips stand, after anything done with them. */
  const tell = useCallback(
    () => setStanding({ time: clips.time, seconds: clips.seconds, playing: clips.playing }),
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
    gather();
    // A clip's loadedmetadata doesn't bubble: it's only heard here on its way down to the clip.
    element?.addEventListener("loadedmetadata", gather, { capture: true });
    element?.addEventListener("click", click);
    return () => {
      element?.removeEventListener("loadedmetadata", gather, { capture: true });
      element?.removeEventListener("click", click);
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
        aria-valuetext={`${clock(time)} of ${length}`}
        min={0}
        max={seconds}
        step={STEP_SECONDS}
        value={time}
        disabled={!seconds}
        onChange={(event) => moveTo(Number(event.target.value))}
      />
      <span className={styles.clipsTime}>
        {clock(time)} / {length}
      </span>
    </div>
  );
}
