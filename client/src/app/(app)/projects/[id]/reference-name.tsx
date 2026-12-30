import type { ReferenceParts } from "@/lib/scene-board";

/**
 * A reference image's name where it sits among the app's own words: its entry's name and, for an extra image, its
 * label, each in its own direction (Text in any script in docs/client.md). It reads as referenceName gives it.
 */
export function ReferenceName({ name, label }: ReferenceParts) {
  return (
    <>
      <bdi>{name}</bdi>
      {label !== null && (
        <>
          : <bdi>{label}</bdi>
        </>
      )}
    </>
  );
}
