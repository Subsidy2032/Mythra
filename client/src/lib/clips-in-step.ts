// Plays the takes of a clip together (see ClipsPlayer), each in a <video> of its own. Browsers don't keep players
// together by themselves: each starts when it's ready, and one that has to load falls behind the others for good.

/** What's used of a clip's <video>. */
export type Clip = Pick<
  HTMLVideoElement,
  "currentTime" | "duration" | "ended" | "error" | "paused" | "playbackRate" | "readyState" | "seeking" | "play" | "pause"
>;

// How far ahead of the others a clip may be, in seconds: less than a frame. From there it's slowed a little, too little
// to see or hear, until they're with it.
const AHEAD_SECONDS = 0.02;
const SLOWED = 0.95;
// Further apart than this, slowing would take too long, so they're all moved to the same moment and start again.
const APART_SECONDS = 0.25;
// What has to be left of a clip for it to have anything more to load: about a frame.
const LAST_FRAME = 0.05;
// The readyState from which a clip can go on playing (HTMLMediaElement.HAVE_FUTURE_DATA).
const CAN_PLAY = 3;

const over = (clip: Clip) => clip.ended || clip.currentTime >= clip.duration;
const ready = (clip: Clip) =>
  !clip.seeking && (clip.readyState >= CAN_PLAY || clip.duration - clip.currentTime < LAST_FRAME);

/**
 * Clips that play and stop together, at the same moment of each. They're as long as the longest: a shorter one stays on
 * its last frame while the others play on. all: the clips there are now, which can change. One that hasn't loaded yet,
 * or that the browser can't play, is left out.
 */
export class ClipsInStep {
  /** The moment they stand at, in seconds; while they play, as of the last follow(). */
  time = 0;
  playing = false;
  /** Playing, but held at a moment until every clip is ready there. */
  waiting = false;

  constructor(private readonly all: () => Clip[]) {}

  private get clips(): Clip[] {
    return this.all().filter((clip) => clip.duration > 0 && !clip.error);
  }

  /** How long the longest is, in seconds; 0 while none has loaded. */
  get seconds(): number {
    return Math.max(0, ...this.clips.map((clip) => clip.duration));
  }

  /** Whether they stand at the end, or so near it that there's nothing more to see. */
  get atEnd(): boolean {
    return this.time > this.seconds - LAST_FRAME;
  }

  /** Plays them from where they stand, or from the start once they're at the end. */
  play(): void {
    if (this.atEnd) this.moveTo(0);
    this.playing = true;
    // At once, even those not ready yet, for which follow() then has the others wait: a browser may only let a clip be
    // heard when it's played as the button is pressed.
    this.start();
  }

  pause(): void {
    if (!this.waiting) this.time = this.reached();
    this.playing = false;
    this.moveTo(this.time);
  }

  /** Moves them all to a moment, from which they go on together if they were playing. */
  moveTo(time: number): void {
    this.time = Math.min(Math.max(time, 0), this.seconds);
    this.waiting = this.playing;
    for (const clip of this.clips) {
      clip.pause();
      clip.currentTime = Math.min(this.time, clip.duration);
    }
  }

  /** Keeps them together while they play; to be called at each frame the browser draws. */
  follow(): void {
    if (!this.playing) return;
    const going = this.clips.filter((clip) => !over(clip));
    if (this.waiting && going.length) {
      if (going.every(ready)) this.start();
      return;
    }
    this.time = this.reached();
    if (!going.length) {
      this.playing = false;
      this.waiting = false;
      return;
    }
    const furthest = Math.max(...going.map((clip) => clip.currentTime));
    if (!going.every(ready) || furthest - this.time > APART_SECONDS) this.moveTo(this.time);
    // Stopped by the browser, as by a key that pauses what's heard, or never started, as when it won't play sound.
    else if (going.some((clip) => clip.paused)) this.pause();
    else for (const clip of going) clip.playbackRate = clip.currentTime - this.time > AHEAD_SECONDS ? SLOWED : 1;
  }

  /** The moment every clip still playing has got to, which is that of the one furthest behind. */
  private reached(): number {
    return Math.min(this.seconds, ...this.clips.filter((clip) => !over(clip)).map((clip) => clip.currentTime));
  }

  private start(): void {
    this.waiting = false;
    // One at its end would start over.
    for (const clip of this.clips) if (!over(clip)) void clip.play().catch(() => undefined);
  }
}
