"use client";

import { useEffect, useRef } from "react";

import { PEAKS_PER_SECOND } from "./preview";

/**
 * A sound drawn by its level over time, across a block width pixels wide at zoom pixels a second, starting offset
 * seconds into the sound. period: for a sound that repeats, how often it comes round.
 */
export function Waveform({
  peaks,
  width,
  zoom,
  offset,
  period,
}: {
  peaks: number[];
  width: number;
  zoom: number;
  offset: number;
  period?: number | null;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    const ratio = window.devicePixelRatio || 1;
    const height = element.clientHeight;
    const columns = Math.max(Math.round(width), 1);
    element.width = columns * ratio;
    element.height = height * ratio;
    context.scale(ratio, ratio);
    context.clearRect(0, 0, columns, height);
    context.fillStyle = getComputedStyle(element).color;
    for (let x = 0; x < columns; x += 1) {
      let time = offset + x / zoom;
      if (period) time %= period;
      // The loudest of the slices the column covers.
      const first = Math.floor(time * PEAKS_PER_SECOND);
      const last = Math.max(Math.floor((time + 1 / zoom) * PEAKS_PER_SECOND), first + 1);
      let peak = 0;
      for (let index = first; index < last && index < peaks.length; index += 1) peak = Math.max(peak, peaks[index]);
      const bar = Math.max(peak * (height - 2), 1);
      context.fillRect(x, (height - bar) / 2, 1, bar);
    }
  }, [peaks, width, zoom, offset, period]);
  return <canvas ref={canvas} style={{ width: Math.max(Math.round(width), 1) }} aria-hidden />;
}
