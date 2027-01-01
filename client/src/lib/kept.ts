/** What keeps something changed by hand from being saved: it's away for now, as a set that's turned off, or it's gone. */
export type Gone = "away" | "missing";

/** The cookie that a page with unsaved changes has while it's loaded again, for the page alone (see keeping). */
export const LOADS_AGAIN = "mythra_loads_again";

/** Tells the server that this page is loaded again with what isn't saved in it, for the next few seconds. */
export function sayLoadsAgain() {
  document.cookie = `${LOADS_AGAIN}=1; path=${window.location.pathname}; max-age=10; samesite=lax`;
}

/** And that it has been. */
export function sayLoaded() {
  document.cookie = `${LOADS_AGAIN}=; path=${window.location.pathname}; max-age=0`;
}

/**
 * Why a page leads elsewhere, from what it threw for that: what it's about is away (redirect), or missing (notFound), or
 * it's the session that has ended (or whose password has to be changed), which the form finds out itself. Null for
 * anything else that went wrong.
 */
export function whyLeft(error: unknown): Gone | "session" | null {
  // As Next marks the two, which it has no public way to ask of an error.
  const digest = error instanceof Error && "digest" in error ? String(error.digest) : "";
  if (digest === "NEXT_HTTP_ERROR_FALLBACK;404") return "missing";
  if (!digest.startsWith("NEXT_REDIRECT;")) return null;
  return ["/login", "/change-password"].includes(digest.split(";")[2]) ? "session" : "away";
}
