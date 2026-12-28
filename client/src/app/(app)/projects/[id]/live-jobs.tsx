"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { useNumbering } from "@/components/numbering";
import { StateBadge } from "@/components/state-badge";
import type { Job, StepInfo } from "@/lib/api";
import { describeJob, describeWaits } from "@/lib/scene-board";

import { stopJobs } from "./actions";
import styles from "./live-jobs.module.css";
import { useLiveJobs } from "./use-live-jobs";

/**
 * A bar at the bottom of the window while the project's jobs run: what's being made, how many wait (and why, when a
 * running job waits to start something), and a way to stop them. It follows them (useLiveJobs), which refreshes the
 * page as each target finishes, so the page's outputs update; then it says how any that failed ended. jobs: those that
 * hadn't finished when the page was loaded.
 */
export function LiveJobs({ projectId, jobs: loaded, steps }: { projectId: string; jobs: Job[]; steps: StepInfo[] }) {
  const router = useRouter();
  const numbering = useNumbering();
  const { jobs, failed, dismiss } = useLiveJobs(projectId, loaded);
  const [error, setError] = useState<string | null>(null);
  const [stopping, startStopping] = useTransition();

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
          <button type="button" className={styles.dismiss} onClick={() => dismiss(job.id)}>
            Dismiss
          </button>
        </div>
      ))}
    </aside>
  );
}
