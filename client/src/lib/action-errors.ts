import "server-only";

import { redirect } from "next/navigation";

import { ApiError } from "@/lib/api";
import { InvalidImageError, toPng } from "@/lib/images";

// What the Server Actions share besides the actions themselves, which a "use server" file can only export.

/** What a form's saving action returns: nothing when it went home, or why it couldn't save. */
export type SaveState = { error: string } | undefined;

export type ExtraPng = { label: string; png: Uint8Array | null };

/** The image as PNG, null without one, or undefined when it can't be read. */
export async function readablePng(image: File | null): Promise<Uint8Array | null | undefined> {
  if (!image) return null;
  try {
    return await toPng(image);
  } catch (error) {
    if (!(error instanceof InvalidImageError)) throw error;
    return undefined;
  }
}

/** The message to show for an API error; sends the user to log in again when their session ended. */
export function errorState(error: unknown): { error: string } {
  if (error instanceof ApiError) {
    if (error.status === 401) redirect("/login");
    if (error.status === 403) redirect("/change-password");
    // Refused, gone (such as a scene deleted elsewhere), busy or out of date: the API says which.
    if ([400, 404, 409].includes(error.status)) return { error: error.message };
    if (error.status === 422) return { error: "The API refused the form's values. Check them and try again." };
  }
  throw error;
}
