import { messageFor } from "@/lib/action-errors";
import { ApiError, cancelJob } from "@/lib/api";
import { jobIds, notAsked, type Stopped } from "@/lib/live-jobs";
import { getSessionToken } from "@/lib/session";

// How many jobs are asked to stop at a time, so that one call never sends more than that at once, however many it's
// given. The bar seldom lists as many.
const STOP_AT_ONCE = 20;

// 409: it already finished. 404: it isn't there any more.
const nothingToStop = (error: unknown) => error instanceof ApiError && [404, 409].includes(error.status);
// 401: the session ended. 403: the password has to be changed first.
const refused = (error: unknown): error is ApiError => error instanceof ApiError && [401, 403].includes(error.status);

/**
 * Asks every one of the jobs (?jobs=, comma-separated IDs) to stop, whatever the others answer, since one that isn't
 * asked goes on making what it was queued for: queued ones are cancelled at once, and running ones stop once the
 * targets they're working on finish. They're asked STOP_AT_ONCE at a time. One that finished in the meantime is left
 * as it is, as is one that was stopped as its scene was deleted, and one that's gone has nothing left to stop. A session
 * the API refuses ends the asking, since it would refuse the rest too, and is the whole answer (401, 403), as for a
 * check of the jobs (/live/{project}). Anything else that went wrong is told once all were asked, in an answer that's still
 * OK: what the API refused in words (the first, in the jobs' order), or else how many jobs it failed to answer for (a
 * 5xx, no connection), in the client's words. Those go on, and can be asked again.
 *
 * A Route Handler rather than a Server Action: Next runs a page's Server Actions one at a time, so "Stop" would wait
 * for a suggestion being made, which can take a minute, while the jobs go on and spend. Next checks that a Server
 * Action is asked by the site's own page. Here the route does, by Sec-Fetch-Site, which browsers send and a page can't
 * set: the session's cookie also comes with what other addresses of the same site send, such as another port's. It
 * answers those 400, since a 403 would say that the password has to be changed. The project is only in the address:
 * the API knows each job's, and whether the person may stop it.
 */
export async function POST(request: Request) {
  if (request.headers.get("Sec-Fetch-Site") !== "same-origin") {
    return new Response("Only Mythra's own pages can ask this", { status: 400 });
  }
  const token = await getSessionToken();
  if (!token) return new Response("Not logged in", { status: 401 });
  const jobs = jobIds(new URL(request.url).searchParams.get("jobs"));
  const failed: unknown[] = [];
  for (let at = 0; at < jobs.length; at += STOP_AT_ONCE) {
    const asked = jobs.slice(at, at + STOP_AT_ONCE).map((job) => cancelJob(token, job));
    for (const answer of await Promise.allSettled(asked)) {
      if (answer.status === "rejected" && !nothingToStop(answer.reason)) failed.push(answer.reason);
    }
    // The refusal is what to act on, whatever else went wrong beside it: the page tells the person to put it right.
    const refusal = failed.find(refused);
    if (refusal) return new Response(refusal.message, { status: refusal.status });
  }
  // What the API refused in words it would refuse again, so that's told before any it failed to answer for.
  const [worded] = failed.flatMap((error) => messageFor(error) ?? []);
  const error = worded ?? (failed.length ? notAsked(failed.length, jobs.length) : null);
  return Response.json({ error } satisfies Stopped);
}
