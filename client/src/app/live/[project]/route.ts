import { ApiError, getJob, listJobs, type Job } from "@/lib/api";
import type { LiveJobs } from "@/lib/live-jobs";
import { getSessionToken } from "@/lib/session";

// How long a check gives the API, in milliseconds, for all it asks of it: the unfinished jobs, then how each of the
// others ended. The API answers these from its database in milliseconds, so one that hasn't after seconds isn't about
// to, and the browser waits for each answer before it asks again (every 2 seconds: POLL_EVERY in the project's
// use-live-jobs.ts), so it would hear nothing of any job meanwhile.
const ANSWER_WITHIN = 5000;

/**
 * How a job that's no longer among the unfinished ones ended: the job; null when there's none, because it went with
 * its scene (404) or its number is one no job can have (422); or "unanswered" when the API couldn't say this time: it
 * failed (5xx), gave no answer that can be read, or none before the check's time was up (within). Any other error
 * isn't about the job, such as a session that ended (401), and is thrown.
 */
async function howEnded(token: string, id: number, within: AbortSignal): Promise<Job | null | "unanswered"> {
  try {
    return await getJob(token, id, within);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status >= 500) return "unanswered";
    if (error.status === 404 || error.status === 422) return null;
    throw error;
  }
}

/**
 * The project's jobs that haven't finished, and how the ones the browser asks about (?seen=, comma-separated IDs)
 * ended; it polls this while it follows them (useLiveJobs, in the project's use-live-jobs.ts). An OK answer covers
 * every one asked about: one in none of its lists is gone, or isn't the project's, and the browser stops asking about
 * it. One the API couldn't tell of this time is named (unanswered) rather than failing the answer, so the browser
 * hears of the others and asks about that one again. So is one it hasn't told of once the check's time is up
 * (ANSWER_WITHIN): the call is ended rather than waited for. The unfinished jobs not being listed, at all or in that
 * time (504), is still the whole answer, and so is a session the API refuses (401, 403), at which the browser stops
 * asking (refusalOf in src/lib/live-jobs.ts). Without a cookie that's this route's own 401: the proxy leaves it alone
 * (src/proxy.ts). A Route Handler rather than a Server Action: Next runs a page's Server Actions one at a time, so
 * polling through one would hold up the user's own.
 */
export async function GET(request: Request, { params }: RouteContext<"/live/[project]">) {
  const token = await getSessionToken();
  if (!token) return new Response("Not logged in", { status: 401 });
  const { project } = await params;
  const seen = (new URL(request.url).searchParams.get("seen") ?? "")
    .split(",")
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);
  // One limit for the whole check, shared by its calls to the API: those still open when it passes are ended.
  const within = AbortSignal.timeout(ANSWER_WITHIN);
  try {
    const active = await listJobs(token, project, ["queued", "running"], within);
    const gone = seen.filter((id) => !active.some((job) => job.id === id));
    const ends = await Promise.all(gone.map((id) => howEnded(token, id, within)));
    const finished = ends.filter(
      (end): end is Job => end !== null && end !== "unanswered" && end.project_id === project,
    );
    const unanswered = gone.filter((_id, at) => ends[at] === "unanswered");
    return Response.json({ active, finished, unanswered } satisfies LiveJobs);
  } catch (error) {
    if (error instanceof ApiError) return new Response(error.message, { status: error.status });
    // The unfinished jobs weren't listed in time: said plainly (504) rather than thrown, which Next would log at length
    // with every check for as long as the API is that slow. The browser asks again either way.
    const late = error instanceof Error && error.name === "TimeoutError";
    if (late) return new Response("The API didn't answer in time", { status: 504 });
    throw error;
  }
}
