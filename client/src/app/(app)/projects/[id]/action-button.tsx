"use client";

import type { ReactNode } from "react";

import controls from "@/components/controls.module.css";
import type { ActionState } from "@/lib/action-errors";

import { useRun } from "./use-run";

/**
 * A button that runs a Server Action (such as queuing a run), then refreshes the page so it shows what changed, and
 * says why if it failed. pendingLabel: what it says meanwhile.
 */
export function ActionButton({
  action,
  children,
  pendingLabel,
  className,
  title,
  disabled = false,
}: {
  action: () => Promise<ActionState>;
  children: ReactNode;
  pendingLabel?: ReactNode;
  className?: string;
  title?: string;
  disabled?: boolean;
}) {
  const { pending, error, run } = useRun();
  return (
    <>
      <button
        type="button"
        className={className}
        title={title}
        disabled={disabled || pending}
        onClick={() => run(action)}
      >
        {pending && pendingLabel ? pendingLabel : children}
      </button>
      {error && (
        <span className={controls.error} role="alert">
          {error}
        </span>
      )}
    </>
  );
}
