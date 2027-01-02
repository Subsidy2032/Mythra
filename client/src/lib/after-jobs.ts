import "server-only";

import { listJobs, type Job } from "@/lib/api";

/**
 * A project's unfinished jobs, and what a page shows beside them, which is only read (read) once the jobs are. A job
 * saves what it made before it ends, so what's read after a job is gone from the list has all it made. Read beside the
 * jobs, it could be older, with no job left to refresh the page (useLiveJobs). The other way round, a job that ends
 * just after it's read as running is met by the next poll.
 */
export async function afterJobs<T>(token: string, projectId: string, read: () => Promise<T>): Promise<[Job[], T]> {
  const jobs = await listJobs(token, projectId, ["queued", "running"]);
  return [jobs, await read()];
}
