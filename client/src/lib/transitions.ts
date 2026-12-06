// How a scene's shots are put together, in words, and the lengths typed for it: how each shot follows the one before
// it (a cut, a dissolve or a fade through black), how the scene opens and ends, and the end card it ends on.

import type { Cut, CutKind, Edge, Editing, EndCard } from "@/lib/api";

/** Each kind of cut as the storyboard offers it. */
export const CUT_KINDS: { kind: CutKind; label: string; hint: string }[] = [
  { kind: "cut", label: "Cut", hint: "Straight to the next shot." },
  { kind: "dissolve", label: "Dissolve", hint: "The shots blend into each other; they overlap, so the scene gets shorter." },
  {
    kind: "fade_black",
    label: "Fade through black",
    hint: "The shot fades out to black and the next fades in, half the time each; the length stays the same.",
  },
];

/** A cut as the storyboard shows it between two shots: "Cut", "Dissolve · 0.5 s". */
export function cutLabel(cut: Cut | undefined): string {
  if (!cut || cut.kind === "cut") return "Cut";
  const label = CUT_KINDS.find((each) => each.kind === cut.kind)?.label ?? cut.kind;
  return `${label} · ${seconds(cut.seconds)}`;
}

/** How the scene opens and ends, in a sentence: "Cuts in · Fades out over 1 s". */
export function edgesLabel({ opening, ending }: Pick<Editing, "opening" | "ending">): string {
  const open = opening.fade_seconds ? `Fades in over ${seconds(opening.fade_seconds)}` : "Cuts in";
  const close = ending.fade_seconds ? `Fades out over ${seconds(ending.fade_seconds)}` : "Cuts out";
  return [
    opening.black_seconds ? `${seconds(opening.black_seconds)} of black, then ${lower(open)}` : open,
    ending.black_seconds ? `${close}, then ${seconds(ending.black_seconds)} of black` : close,
  ].join(" · ");
}

/**
 * The end card in a sentence, with its graphic's name (null for one no longer in the project): "Ends on Logo, over
 * the last 1 s and held 3 s after".
 */
export function endCardLabel(card: EndCard, name: string | null): string {
  const over = card.over_seconds ? `over the last ${seconds(card.over_seconds)}` : "";
  const after = card.after_seconds ? `held ${seconds(card.after_seconds)} after` : "";
  return `Ends on ${name ?? "a deleted graphic"}, ${[over, after].filter(Boolean).join(" and ")}`;
}

/** What a form says when a typed length isn't one (see parseSeconds). */
export function secondsError(name: string, max: number): string {
  return `Give the ${name} in seconds, from 0 to ${max}`;
}

/** A typed length in seconds from 0 to max (empty is 0), or undefined when it isn't one. */
export function parseSeconds(text: string, max: number): number | undefined {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 && value <= max ? value : undefined;
}

/** An edge's lengths as a form shows them: empty for none. */
export function edgeDraft(edge: Edge): { fade: string; black: string } {
  const text = (value: number) => (value ? String(value) : "");
  return { fade: text(edge.fade_seconds), black: text(edge.black_seconds) };
}

function seconds(value: number): string {
  return `${value} s`;
}

function lower(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}
