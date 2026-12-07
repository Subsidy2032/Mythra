"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";

import { useNumbering } from "@/components/numbering";
import { StateBadge } from "@/components/state-badge";
import type { Job, StepInfo } from "@/lib/api";
import { describeJob, describeWaits } from "@/lib/scene-board";
import type { LiveJobs as Live } from "@/app/live/[project]/route";

import { stopJobs } from "./actions";
import styles from "./live-jobs.module.css";

// How often the jobs are checked while some haven't finished, in milliseconds.
const POLL_EVERY = 2000;

/** What changes the page: which jobs there are, how far each is, what each is working on, and what it waits for. */
const signature = (jobs: Job[]) =>
  JSON.stringify(
    jobs.map((job) => [job.id, job.status, job.cancel_requested, job.progress.length, job.current, job.waiting]),
  );

/**
 * A bar at the bottom of the window while the project's jobs run: what's being made, how many wait (and why, when a
 * running job waits to start something), and a way to stop them. It follows them (through /live/{project}) and refreshes the page as each target finishes, so the page's
 * outputs update; then it says how any that failed ended. jobs: those that hadn't finished when the page was loaded.
 */
export function LiveJobs({ projectId, jobs: loaded, steps }: { projectId: string; jobs: Job[]; steps: StepInfo[] }) {
  const router = useRouter();
  const numbering = useNumbering();
  const [jobs, setJobs] = useState(loaded);
  const [failed, setFailed] = useState<Job[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [stopping, startStopping] = useTransition();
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
          const live: Live = await response.json();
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

  if (!jobs.length && !failed.length) return null;
  const [running, ...alsoRunning] = jobs.filter((job) => job.status === "running");
  const waiting = jobs.filter((job) => job.status === "queued");
  const waits = describeWaits(jobs, steps, numbering);
  const cancelling = jobs.some((job) => job.cancel_requested);

  function stop() {
    startStopping(async () => {
      const result = await stopJobs(jobs.map((job) => job.id));
      setError(result?.error ?? null);
      router.refresh();
    });
  }

  return (
    <aside className={styles.bar} aria-label="Jobs">
      {jobs.length > 0 && (
        <div className={styles.row} aria-live="polite">
          <StateBadge state={running ? "making" : "queued"} compact />
          <p className={styles.what}>
            {running ? (
              <>
                <strong>{describeJob(running, steps, numbering)}</strong>
                {running.progress.length > 0 && <span> · {running.progress.length} done so far</span>}
                {alsoRunning.length > 0 && (
                  <span className={styles.more}>
                    {" "}
                    · {alsoRunning.length} more {alsoRunning.length === 1 ? "job" : "jobs"} running
                  </span>
                )}
              </>
            ) : (
              <>
                <strong>{describeJob(waiting[0], steps, numbering)}</strong>
                <span> · waiting for a worker to start it</span>
              </>
            )}
            {waiting.length > (running ? 0 : 1) && (
              <span className={styles.more}> · {waiting.length - (running ? 0 : 1)} more queued</span>
            )}
            {waits && <span className={styles.waits}>{waits}</span>}
          </p>
          <button
            type="button"
            className={styles.stop}
            onClick={stop}
            disabled={stopping || (cancelling && !waiting.length)}
          >
            {cancelling && !waiting.length ? "Stopping once these finish…" : stopping ? "Stopping…" : "Stop"}
          </button>
        </div>
      )}
      {error && (
        <p className={styles.failure} role="alert">
          {error}
        </p>
      )}
      {failed.map((job) => (
        <div key={job.id} className={styles.failure} role="alert">
          <p>
            <strong>{describeJob(job, steps, numbering)}</strong> failed: {job.error ?? "no reason was given"}
          </p>
          <button
            type="button"
            className={styles.dismiss}
            onClick={() => setFailed((shown) => shown.filter((each) => each.id !== job.id))}
          >
            Dismiss
          </button>
        </div>
      ))}
    </aside>
  );
}
