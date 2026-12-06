import type { Mix } from "@/lib/api";
import { duckPoints, fadePoints, levelAt, peaks, type MixPlan, type PlannedSound, type Point } from "@/lib/timeline";

// Plays a scene's sound as its editor has it, in the browser, and keeps the time the picture follows. It's what
// assembly will mix (server/production/assembly.py) without the last step, bringing the mix to the project's loudness,
// so it's close to the finished scene rather than the same.

/** A sound once it's loaded: how long it lasts and its level over time (see peaks), to draw it by. */
export type LoadedSound = { seconds: number; peaks: number[] };
/** How many slices a second a sound's drawing has. */
export const PEAKS_PER_SECOND = 50;
/** What the preview tells its listeners as it plays, and whenever its time, its speed or its sounds change. */
export type Listener = (time: number, playing: boolean) => void;
/** The speeds the preview plays at, as a share of the real one. */
export const SPEEDS = [0.25, 0.5, 1, 1.5, 2] as const;
export type Speed = (typeof SPEEDS)[number];

// Sounds start this long after they're asked to, so the first of them isn't late.
const LEAD_SECONDS = 0.06;

type AudioWindow = Window & { webkitAudioContext?: typeof AudioContext };

/** A looped sound as assembly loops it: each repeat crossfaded into the one before, coming round every period. */
type Loop = { buffer: AudioBuffer; period: number };

export class Preview {
  private context: AudioContext | null = null;
  private readonly buffers = new Map<string, AudioBuffer>();
  private readonly loops = new Map<string, Loop>();
  private readonly listeners = new Set<Listener>();
  private sources: AudioBufferSourceNode[] = [];
  private plan: MixPlan = { sounds: [], spoken: [] };
  private mix: Mix | null = null;
  private range: [number, number] = [0, 0];
  // Where it stands while paused, and while playing, where it started from and when (performance.now()).
  private position = 0;
  private startedAt = 0;
  private frame = 0;
  private closed = false;
  playing = false;
  /** How fast it plays: scene seconds a real second. Sounds play faster or slower with it, so higher or lower. */
  speed: Speed = 1;

  /** The time in the scene, in seconds. */
  now(): number {
    if (!this.playing) return this.position;
    // Sounds are asked for a moment ahead (see schedule), and the time waits for them.
    const elapsed = Math.max(performance.now() - this.startedAt, 0) / 1000;
    return Math.min(this.position + elapsed * this.speed, this.range[1]);
  }

  /** Plays at another speed from here on, going on from the time it stands at. */
  setSpeed(speed: Speed): void {
    if (speed === this.speed) return;
    this.position = this.now();
    this.startedAt = performance.now();
    this.speed = speed;
    if (this.playing) this.schedule();
    this.tell();
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    listener(this.now(), this.playing);
    return () => this.listeners.delete(listener);
  }

  private tell(): void {
    const time = this.now();
    for (const listener of this.listeners) listener(time, this.playing);
  }

  /**
   * Loads the sounds (by key, see mixPlan) the preview doesn't have yet, telling onLoaded about each as it's ready and
   * onFailed about each that can't be played here. Ones that fail are left out of what's heard.
   */
  load(urls: Record<string, string | null>, onLoaded: (key: string, sound: LoadedSound) => void, onFailed: (key: string) => void): void {
    for (const [key, url] of Object.entries(urls)) {
      if (!url || this.buffers.has(key)) continue;
      this.decode(url)
        .then((buffer) => {
          if (this.closed) return;
          this.buffers.set(key, buffer);
          this.loops.delete(key);
          onLoaded(key, { seconds: buffer.duration, peaks: peaks(loudest(buffer), buffer.sampleRate, PEAKS_PER_SECOND) });
          if (this.playing) this.schedule();
        })
        .catch(() => {
          if (!this.closed) onFailed(key);
        });
    }
  }

  private async decode(url: string): Promise<AudioBuffer> {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: ${response.status}`);
    // A context that plays nothing, so sounds can be read before the user has asked to hear any.
    const reader = new OfflineAudioContext(2, 1, 48_000);
    return reader.decodeAudioData(await response.arrayBuffer());
  }

  /** What to play (see mixPlan), at the mix's levels, between two times in the scene. Heard at once while it plays. */
  setScene(plan: MixPlan, mix: Mix, range: [number, number]): void {
    this.plan = plan;
    this.mix = mix;
    this.range = range;
    const time = this.now();
    if (time < range[0] || time > range[1]) this.seek(Math.min(Math.max(time, range[0]), range[1]));
    else if (this.playing) this.schedule();
  }

  async play(): Promise<void> {
    if (this.playing || this.closed) return;
    // From the start again once it has reached the end.
    if (this.position >= this.range[1] - 0.01) this.position = this.range[0];
    try {
      const Context = window.AudioContext ?? (window as AudioWindow).webkitAudioContext;
      this.context ??= new Context();
      if (this.context.state === "suspended") await this.context.resume();
    } catch {
      // Without sound, the picture still plays.
      this.context = null;
    }
    if (this.closed) return;
    this.playing = true;
    this.startedAt = performance.now();
    this.schedule();
    this.tick();
  }

  pause(): void {
    if (!this.playing) return;
    this.position = this.now();
    this.playing = false;
    cancelAnimationFrame(this.frame);
    this.silence();
    this.tell();
  }

  toggle(): void {
    if (this.playing) this.pause();
    else void this.play();
  }

  seek(time: number): void {
    this.position = Math.min(Math.max(time, this.range[0]), this.range[1]);
    this.startedAt = performance.now();
    if (this.playing) this.schedule();
    this.tell();
  }

  /** Makes a preview that was closed usable again, as a page that mounts it twice needs. */
  open(): void {
    this.closed = false;
  }

  close(): void {
    this.closed = true;
    this.playing = false;
    cancelAnimationFrame(this.frame);
    this.silence();
    this.listeners.clear();
    void this.context?.close().catch(() => undefined);
    this.context = null;
  }

  private tick = (): void => {
    if (!this.playing) return;
    if (this.now() >= this.range[1]) {
      this.position = this.range[1];
      this.playing = false;
      this.silence();
      this.tell();
      return;
    }
    this.tell();
    this.frame = requestAnimationFrame(this.tick);
  };

  private silence(): void {
    for (const source of this.sources) {
      try {
        source.stop();
      } catch {
        // One that never started has nothing to stop.
      }
      source.disconnect();
    }
    this.sources = [];
  }

  /** Starts every sound that's still to be heard from the time it stands at, in place of those playing. */
  private schedule(): void {
    this.silence();
    const { context, mix } = this;
    if (!context || !mix) return;
    // Take the time again from here, so the sounds and the clock start together.
    this.position = this.now();
    this.startedAt = performance.now() + LEAD_SECONDS * 1000;
    const from = this.position;
    const zero = context.currentTime + LEAD_SECONDS;
    // When a time in the scene comes round, in the context's time, at the speed it plays at.
    const at = (time: number) => zero + Math.max(time - from, 0) / this.speed;

    const ducked = context.createGain();
    const duck = duckPoints(this.plan.spoken, mix.duck_ramp_seconds, 10 ** (mix.duck_db / 20));
    ducked.gain.setValueAtTime(levelAt(duck, from, "exponential"), zero);
    for (const point of later(duck, from)) ducked.gain.exponentialRampToValueAtTime(point.value, at(point.time));
    ducked.connect(context.destination);

    for (const sound of this.plan.sounds) {
      const buffer = this.buffers.get(sound.key);
      if (!buffer) continue;
      const { end, points } = fadePoints(sound, buffer.duration, mix.edge_fade_seconds);
      const stop = Math.min(end, this.range[1]);
      if (stop <= from) continue;
      const source = context.createBufferSource();
      // Where in the sound to start is in the sound's own seconds, which are the scene's at any speed.
      source.playbackRate.value = this.speed;
      const elapsed = Math.max(from - sound.start, 0);
      if (sound.loop) {
        const loop = this.loopOf(context, sound, buffer, mix.loop_crossfade_seconds);
        source.buffer = loop.buffer;
        source.loop = true;
        source.loopStart = loop.period;
        source.loopEnd = 2 * loop.period;
        const into = sound.offset + elapsed;
        source.start(at(sound.start), into < 2 * loop.period ? into : loop.period + ((into - loop.period) % loop.period));
      } else {
        source.buffer = buffer;
        source.start(at(sound.start), sound.offset + elapsed);
      }
      source.stop(at(stop));
      const fade = context.createGain();
      fade.gain.setValueAtTime(levelAt(points, from) * sound.gain, zero);
      // Until it starts, it stays at its first level.
      for (const point of later(points, from)) fade.gain.linearRampToValueAtTime(point.value * sound.gain, at(point.time));
      source.connect(fade).connect(sound.ducked ? ducked : context.destination);
      this.sources.push(source);
    }
  }

  private loopOf(context: AudioContext, sound: PlannedSound, buffer: AudioBuffer, crossfade: number): Loop {
    let loop = this.loops.get(sound.key);
    if (!loop) {
      loop = looped(context, buffer, crossfade);
      this.loops.set(sound.key, loop);
    }
    return loop;
  }
}

/** The points still ahead of a time. */
function later(points: Point[], time: number): Point[] {
  return points.filter((point) => point.time > time);
}

/** The louder of a sound's channels at each sample. */
function loudest(buffer: AudioBuffer): Float32Array {
  const first = buffer.getChannelData(0);
  if (buffer.numberOfChannels < 2) return first;
  const second = buffer.getChannelData(1);
  return first.map((value, index) => (Math.abs(second[index]) > Math.abs(value) ? second[index] : value));
}

/**
 * A sound made to repeat as assembly repeats it (_looped): played through once, less the end each repeat overlaps, and
 * then the stretch that comes round, which starts with the sound's end faded into its start. Playing the second
 * stretch over and over, after the first, sounds as the assembled scene does.
 */
function looped(context: AudioContext, buffer: AudioBuffer, crossfade: number): Loop {
  const length = buffer.length;
  const overlap = Math.min(Math.round(crossfade * buffer.sampleRate), Math.floor(length / 2));
  const period = Math.max(length - overlap, 1);
  const twice = context.createBuffer(buffer.numberOfChannels, 2 * period, buffer.sampleRate);
  for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
    const samples = buffer.getChannelData(channel);
    const target = twice.getChannelData(channel);
    target.set(samples.subarray(0, period));
    for (let index = 0; index < overlap; index += 1) {
      const share = overlap > 1 ? index / (overlap - 1) : 1;
      target[period + index] = samples[length - overlap + index] * (1 - share) + samples[index] * share;
    }
    target.set(samples.subarray(overlap, period), period + overlap);
  }
  return { buffer: twice, period: period / buffer.sampleRate };
}
