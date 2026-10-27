// What the scene page says about a scene's length: how long its shots run as planned, against the length it aims for.

/** How far, as a share of the target, the planned length may stray before it's flagged. */
export const OFF_TARGET = 0.25;

/**
 * The scene's length in words, and whether it's far enough off its target to flag. planned: the seconds its shots run
 * as planned, or null without a script. target: the seconds it aims for, or null to leave it to the story. Null when
 * there's nothing to say.
 */
export function lengthNote(planned: number | null, target: number | null): { text: string; offTarget: boolean } | null {
  if (planned === null && target === null) return null;
  if (planned === null) return { text: `Aims for about ${target} s`, offTarget: false };
  if (target === null) return { text: `Runs ${planned} s as planned`, offTarget: false };
  return {
    text: `Runs ${planned} s as planned, aiming for about ${target} s`,
    offTarget: Math.abs(planned - target) > target * OFF_TARGET,
  };
}

/** What a form says when the typed length isn't one (see parseTargetSeconds). */
export const TARGET_SECONDS_ERROR = "Give the length as a whole number of seconds, or leave it empty";

/** A typed length in seconds: a whole number above 0, null for empty, or undefined when it's neither. */
export function parseTargetSeconds(text: string): number | null | undefined {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const seconds = Number(trimmed);
  return Number.isInteger(seconds) && seconds > 0 ? seconds : undefined;
}
