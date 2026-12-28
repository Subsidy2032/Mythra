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
