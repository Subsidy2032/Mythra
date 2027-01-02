"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import type { ActionState } from "@/lib/action-errors";

import { followJobs } from "./use-live-jobs";

/**
 * Runs a Server Action, then shows its error, has the page follow the jobs it queued, and refreshes the page to show
 * what changed: after an error too, since what the action met may be what the page doesn't show yet. then: what's done
 * when it didn't fail.
 */
export function useRun() {
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  function run(action: () => Promise<ActionState>, then?: () => void) {
    startPending(async () => {
      const result = await action();
      setError(result?.error ?? null);
      followJobs(result?.queued ?? []);
      if (!result?.error) then?.();
      router.refresh();
    });
  }
  return { pending, error, run };
}

/**
 * Why an action was refused (error, as useRun has it), for as long as that can be so: null while it's run again, and
 * once what it was asked of can be asked it (possible) after it couldn't, as when what was being made is done.
 */
export function useRefusal(error: string | null, pending: boolean, possible: boolean): string | null {
  const [stands, setStands] = useState<"new" | "blocked" | "over">("new");
  let now = stands;
  if (pending) now = "new";
  else if (stands === "new" && !possible) now = "blocked";
  else if (stands === "blocked" && possible) now = "over";
  if (now !== stands) setStands(now);
  return pending || now === "over" ? null : error;
}
