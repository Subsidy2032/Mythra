import { ApiError, getJob, listJobs, type Job } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

/** What the browser follows while a project's jobs run (useLiveJobs polls it, in the project's use-live-jobs.ts). */
export type LiveJobs = {
  // The jobs that haven't finished, oldest first.
  active: Job[];
  // Those of the jobs it asked about (?seen=) that have finished since, so it can say how they ended.
  finished: Job[];
};

/**
 * The project's jobs that haven't finished, and how the ones the browser saw before (?seen=, comma-separated IDs)
 * ended. A Route Handler rather than a Server Action: Next runs a page's Server Actions one at a time, so polling
 * through one would hold up the user's own.
 */
export async function GET(request: Request, { params }: RouteContext<"/live/[project]">) {
  const token = await getSessionToken();
  if (!token) return new Response("Not logged in", { status: 401 });
  const { project } = await params;
  const seen = (new URL(request.url).searchParams.get("seen") ?? "")
    .split(",")
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);
  try {
    const active = await listJobs(token, project, ["queued", "running"]);
    const gone = seen.filter((id) => !active.some((job) => job.id === id));
    const finished = (await Promise.all(gone.map((id) => getJob(token, id).catch(() => null)))).filter(
      (job): job is Job => job?.project_id === project,
    );
    return Response.json({ active, finished } satisfies LiveJobs);
  } catch (error) {
    if (error instanceof ApiError) return new Response(error.message, { status: error.status });
    throw error;
  }
}
