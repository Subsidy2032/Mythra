"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition, type ReactNode } from "react";

import controls from "@/components/controls.module.css";
import type { SaveState } from "@/lib/action-errors";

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
  action: () => Promise<SaveState>;
  children: ReactNode;
  pendingLabel?: ReactNode;
  className?: string;
  title?: string;
  disabled?: boolean;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <button
        type="button"
        className={className}
        title={title}
        disabled={disabled || pending}
        onClick={() =>
          startTransition(async () => {
            const result = await action();
            setError(result?.error ?? null);
            router.refresh();
          })
        }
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
