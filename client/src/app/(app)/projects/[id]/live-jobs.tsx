"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { useNumbering } from "@/components/numbering";
import { StateBadge } from "@/components/state-badge";
import type { Job, StepInfo } from "@/lib/api";
import { allStopping, canAskAgain } from "@/lib/live-jobs";
import { describeFailure, describeJob, describeWaits } from "@/lib/scene-board";

import { stopJobs } from "./actions";
import styles from "./live-jobs.module.css";
import { useLiveJobs } from "./use-live-jobs";

/**
 * A bar at the bottom of the window while the project's jobs run: what's being made, how many wait (and why, when a
 * running job waits to start something), and a way to stop them. What "Stop" couldn't do is said under them, while a
 * job it was for can still be asked. It follows them (useLiveJobs), which refreshes the page as each target finishes,
 * so the page's outputs update; then it says how any that failed ended (describeFailure). When the session has ended
 * it says that instead, with the way to log in again, and doesn't leave by itself: the page may hold what isn't saved.
 * jobs: those that hadn't finished when the page was loaded. inForm: it's a row of a form's action bar (ActionBar's
 * notice) rather than a bar of its own, since two can't both keep the bottom of the window; the way to log in again then
 * opens in another tab, as leaving would lose what the form holds.
 */
export function LiveJobs({
  projectId,
  jobs: loaded,
  steps,
  inForm = false,
}: {
  projectId: string;
  jobs: Job[];
  steps: StepInfo[];
  inForm?: boolean;
}) {
  const router = useRouter();
  const numbering = useNumbering();
  const { jobs, failed, dismiss, refusal } = useLiveJobs(projectId, loaded);
  // What the last "Stop" couldn't do, and the jobs it was for, by ID.
  const [unstopped, setUnstopped] = useState<{ error: string; jobs: number[] } | null>(null);
  const [stopping, startStopping] = useTransition();

  if (!jobs.length && !failed.length && !refusal) return null;
  const [running, ...alsoRunning] = jobs.filter((job) => job.status === "running");
  const waiting = jobs.filter((job) => job.status === "queued");
  const waits = describeWaits(jobs, steps, numbering);
  const cancelling = allStopping(jobs);
  // Told while one of those jobs is still listed and wasn't asked to stop, which is as long as "Stop" can ask it again.
  const stopError = unstopped && canAskAgain(jobs, unstopped.jobs) ? unstopped.error : null;

  function stop() {
    startStopping(async () => {
      const asked = jobs.map((job) => job.id);
      const result = await stopJobs(asked);
      setUnstopped(result ? { error: result.error, jobs: asked } : null);
      // Not after a "Stop" that says what went wrong: the API may fail the page's reads as well, which would take the
      // page away, and the next check shows which jobs go on.
      if (!result) router.refresh();
    });
  }

  return (
    <aside className={inForm ? `${styles.bar} ${styles.inForm}` : styles.bar} aria-label="Jobs">
      {refusal && (
        <div className={styles.row}>
          <p className={styles.what} role="alert">
            {refusal === "/login"
              ? "Your session has ended, so the jobs aren't followed here any more."
              : "Your password has to be changed before the jobs are followed here again."}
          </p>
          <Link
            href={refusal}
            className={styles.go}
            target={inForm ? "_blank" : undefined}
            rel={inForm ? "noreferrer" : undefined}
          >
            {refusal === "/login" ? "Log in again" : "Change it"}
          </Link>
        </div>
      )}
      {/* Not the jobs as they were last known, nor "Stop", which would only lead to the login page. */}
      {!refusal && jobs.length > 0 && (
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
            disabled={stopping || cancelling}
          >
            {cancelling ? "Stopping once these finish…" : stopping ? "Stopping…" : "Stop"}
          </button>
        </div>
      )}
      {/* Nor what the last "Stop" couldn't do, which only another "Stop" would put right. */}
      {!refusal && stopError && (
        <p className={styles.failure} role="alert">
          {stopError}
        </p>
      )}
      {failed.map((job) => (
        <div key={job.id} className={styles.failure} role="alert">
          <p>
            <strong>{describeJob(job, steps, numbering)}</strong> {describeFailure(job, steps, numbering)}
          </p>
          <button type="button" className={styles.dismiss} onClick={() => dismiss(job.id)}>
            Dismiss
          </button>
        </div>
      ))}
    </aside>
  );
}
