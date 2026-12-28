"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import type { LiveJobs } from "@/app/live/[project]/route";
import type { Job } from "@/lib/api";

// How often the jobs are checked while some haven't finished, in milliseconds.
const POLL_EVERY = 2000;

/** What changes the page: which jobs there are, how far each is, what each is working on, and what it waits for. */
const signature = (jobs: Job[]) =>
  JSON.stringify(
    jobs.map((job) => [job.id, job.status, job.cancel_requested, job.progress.length, job.current, job.waiting]),
  );

/**
 * Follows the project's unfinished jobs (through /live/{project}) and refreshes the page as each moves on, so what it
 * shows updates; it stops when none is left. loaded: those that hadn't finished when the page was loaded. failed:
 * those that failed since, until dismissed.
 */
export function useLiveJobs(
  projectId: string,
  loaded: Job[],
): { jobs: Job[]; failed: Job[]; dismiss: (id: number) => void } {
  const router = useRouter();
  const [jobs, setJobs] = useState(loaded);
  const [failed, setFailed] = useState<Job[]>([]);
  // The page loaded again (refreshed, or after an action queued a job): it knows the jobs as they are now.
  const [lastLoaded, setLastLoaded] = useState(loaded);
  if (loaded !== lastLoaded) {
    setLastLoaded(loaded);
    setJobs(loaded);
  }

  useEffect(() => {
    if (!jobs.length) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const response = await fetch(
          `/live/${encodeURIComponent(projectId)}?seen=${jobs.map((job) => job.id).join(",")}`,
          { cache: "no-store" },
        );
        if (stopped) return;
        if (response.ok) {
          const live: LiveJobs = await response.json();
          if (stopped) return;
          if (signature(live.active) !== signature(jobs)) {
            setFailed((shown) => [...shown, ...live.finished.filter((job) => job.status === "failed")]);
            setJobs(live.active);
            router.refresh();
            return;
          }
        }
      } catch {
        // Offline for a moment, or the server restarting: try again next time.
      }
      if (!stopped) timer = setTimeout(check, POLL_EVERY);
    }
    timer = setTimeout(check, POLL_EVERY);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [jobs, projectId, router]);

  return { jobs, failed, dismiss: (id) => setFailed((shown) => shown.filter((job) => job.id !== id)) };
}
