import controls from "@/components/controls.module.css";
import type { Refusal } from "@/lib/live-jobs";

/**
 * In a form's action bar once the session was refused (refusal), as the project's jobs were looked at (useLiveJobs), the
 * form asked something itself or was saved (useFormSave): the way to log in again opens in another tab, since this one has
 * what's filled in.
 * className: the row it's in.
 */
export function RefusedSession({ refusal, className }: { refusal: Refusal; className: string }) {
  const ended = refusal === "/login";
  return (
    <div className={className}>
      <p role="alert" data-testid="session-refused">
        {ended ? "Your session has ended" : "Your password has to be changed first"}, so this can&apos;t be saved now.{" "}
        {ended ? "Log in again" : "Change it"} in another tab, then come back and save.
      </p>
      {/* In another tab: leaving this one would lose what's filled in too. */}
      <a href={refusal} target="_blank" rel="noreferrer" className={controls.secondary}>
        {ended ? "Log in again" : "Change the password"}
      </a>
    </div>
  );
}
