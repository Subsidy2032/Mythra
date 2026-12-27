"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { ConfirmDialog } from "./confirm-dialog";

/**
 * A form's own link out, such as its Cancel. With unsaved changes a dialog asks first, since the browser doesn't see
 * moving within the app (see useLeaveWarning); without any, it just goes. saving: a save is under way, which leaving
 * doesn't stop. notSaved and stillSaving: how the dialog says each. alsoLost: what else leaving loses.
 */
export function LeaveLink({
  href,
  className,
  unsaved,
  saving,
  notSaved = "Your changes aren't saved",
  stillSaving = "Your changes are still being saved",
  alsoLost = "",
  children,
}: {
  href: string;
  className: string;
  unsaved: boolean;
  saving: boolean;
  notSaved?: string;
  stillSaving?: string;
  alsoLost?: string;
  children: ReactNode;
}) {
  const router = useRouter();
  return (
    <ConfirmDialog
      trigger={(open) => (
        <Link
          href={href}
          className={className}
          onNavigate={(event) => {
            if (!unsaved) return;
            event.preventDefault();
            open();
          }}
        >
          {children}
        </Link>
      )}
      title="Leave without saving?"
      confirm="Leave"
      cancel="Keep editing"
      onConfirm={() => router.push(href)}
    >
      {saving
        ? `${stillSaving}. Leaving doesn't stop that, but you won't be told if it fails.`
        : `${notSaved}: leaving loses what's filled in here${alsoLost}.`}
    </ConfirmDialog>
  );
}
