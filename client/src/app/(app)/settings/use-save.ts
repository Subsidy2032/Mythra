"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import type { SaveState } from "@/lib/action-errors";

/** Runs a save, then shows its error or refreshes the page to show what changed. */
export function useSave() {
  const router = useRouter();
  const [pending, startPending] = useTransition();
  const [error, setError] = useState<string | null>(null);
  function save(action: () => Promise<SaveState>, then?: () => void) {
    startPending(async () => {
      const result = await action();
      setError(result?.error ?? null);
      if (!result?.error) {
        then?.();
        router.refresh();
      }
    });
  }
  return { pending, error, save };
}
