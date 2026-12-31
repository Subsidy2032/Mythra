import { beforeEach, describe, expect, it } from "vitest";

import { ClipsInStep, type Clip } from "@/lib/clips-in-step";

/** A clip as a browser plays it, whose time only goes on when the test says so (see pass). */
class FakeClip implements Clip {
  paused = true;
  seeking = false;
  readyState = 4;
  playbackRate = 1;
  error: MediaError | null = null;
  // Why the browser wouldn't play it, if it wouldn't.
  refused = false;
  private at = 0;

  constructor(readonly duration: number) {}

  get currentTime() {
    return this.at;
  }

  // The browser has the frame there only once it has looked for it (see found).
  set currentTime(time: number) {
    this.at = time;
    this.seeking = true;
  }

  get ended() {
    return this.at >= this.duration;
  }

  async play() {
    // As browsers do: one that's at its end starts over.
    if (this.ended) this.currentTime = 0;
    if (this.refused) throw new Error("NotAllowedError");
    this.paused = false;
  }

  pause() {
    this.paused = true;
  }

  pass(seconds: number) {
    if (this.paused || this.seeking || this.readyState < 3) return;
    this.at = Math.min(this.at + seconds, this.duration);
    if (this.ended) this.paused = true;
  }
}

let clips: FakeClip[];
let step: ClipsInStep;

const times = () => clips.map((clip) => Number(clip.currentTime.toFixed(3)));
const paused = () => clips.map((clip) => clip.paused);
/** Every clip has the frame it was moved to. */
const found = () => clips.forEach((clip) => (clip.seeking = false));

/** Time passes, after which the clips are looked after, as they are at each frame the browser draws. */
function pass(seconds: number) {
  for (const clip of clips) clip.pass(seconds);
  step.follow();
}

beforeEach(() => {
  clips = [new FakeClip(5), new FakeClip(4.5)];
  step = new ClipsInStep(() => clips);
});

describe("clips played in step", () => {
  it("play together, and stop at the same moment however far each had got", () => {
    expect(step.seconds).toBe(5);
    step.play();
    expect(paused()).toEqual([false, false]);
    pass(1);
    clips[0].pass(0.04);
    step.pause();
    expect(paused()).toEqual([true, true]);
    expect(times()).toEqual([1, 1]);
    expect([step.time, step.playing]).toEqual([1, false]);
  });

  it("all wait while one loads, at its moment, and go on together", () => {
    step.play();
    pass(1);
    clips[1].readyState = 2;
    pass(0.1);
    expect(paused()).toEqual([true, true]);
    expect(times()).toEqual([1, 1]);
    // It's still to go on, once every clip is ready there.
    expect(step.playing).toBe(true);
    found();
    pass(0.1);
    expect(paused()).toEqual([true, true]);
    clips[1].readyState = 4;
    pass(0);
    expect(paused()).toEqual([false, false]);
    pass(0.5);
    expect(times()).toEqual([1.5, 1.5]);
  });

  it("slow one a little ahead until the others are with it, and start again together from further apart", () => {
    step.play();
    pass(1);
    clips[0].pass(0.05);
    pass(0);
    expect(clips.map((clip) => clip.playbackRate < 1)).toEqual([true, false]);
    clips[1].pass(0.05);
    pass(0);
    expect(clips.map((clip) => clip.playbackRate)).toEqual([1, 1]);

    clips[0].pass(1);
    pass(0);
    expect(times()).toEqual([1.05, 1.05]);
    found();
    pass(0);
    expect(paused()).toEqual([false, false]);
  });

  it("play on past the end of a shorter one, which stays on its last frame, and start over from the end", () => {
    step.play();
    pass(4.5);
    pass(0.2);
    expect(times()).toEqual([4.7, 4.5]);
    expect(step.time).toBeCloseTo(4.7);
    step.pause();
    found();
    step.play();
    expect(paused()).toEqual([false, true]);
    pass(0.3);
    expect([step.time, step.playing]).toEqual([5, false]);

    step.play();
    found();
    pass(0);
    expect(times()).toEqual([0, 0]);
    pass(0);
    expect(paused()).toEqual([false, false]);
  });

  it("start over from within a frame of the end, where a slider can stop short of it", () => {
    step.moveTo(4.98);
    found();
    expect(step.atEnd).toBe(true);
    step.play();
    expect(times()).toEqual([0, 0]);
    expect(step.playing).toBe(true);
    step.moveTo(4.9);
    expect(step.atEnd).toBe(false);
  });

  it("go on playing from where they're moved to, or stay there when they were paused", () => {
    step.moveTo(4.8);
    expect(times()).toEqual([4.8, 4.5]);
    expect([step.time, step.playing]).toEqual([4.8, false]);

    found();
    step.play();
    step.moveTo(2);
    expect(times()).toEqual([2, 2]);
    found();
    pass(0);
    expect(paused()).toEqual([false, false]);
    step.moveTo(9);
    expect(step.time).toBe(5);
  });

  it("stop together when the browser stops one, or won't play it", () => {
    step.play();
    pass(1);
    // A key on the keyboard that pauses what's heard.
    clips[0].pause();
    pass(0.1);
    expect(step.playing).toBe(false);
    expect(paused()).toEqual([true, true]);

    found();
    clips[1].refused = true;
    step.play();
    pass(0.1);
    expect(step.playing).toBe(false);
    expect(paused()).toEqual([true, true]);
  });

  it("don't wait for one that can't be played", () => {
    const broken = new FakeClip(NaN);
    broken.readyState = 0;
    clips.push(broken);
    expect(step.seconds).toBe(5);
    step.play();
    pass(1);
    expect(paused()).toEqual([false, false, true]);
    clips = [broken];
    expect(step.seconds).toBe(0);
  });
});
