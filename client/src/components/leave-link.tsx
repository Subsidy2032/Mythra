"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, useContext, useState, type ComponentProps, type ReactNode } from "react";

import { ConfirmDialog } from "./confirm-dialog";

// How a link asks before leaving for where it leads, while the form on the page has unsaved changes; null while none
// has, and then links just go.
const AskContext = createContext<((href: string) => void) | null>(null);

/** How the form on the page says what leaving it would lose, in the dialog's words; null once nothing would be. */
export const LostContext = createContext<(lost: string | null) => void>(() => {});

/**
 * For the logged-in pages: has their links out (LeaveLink) ask before leaving a form with unsaved changes, in one
 * dialog, since the browser doesn't see moving within the app (see useLeaveWarning, by which the form says what would
 * be lost). The dialog goes with the form, so one left open while a save was under way isn't over the page the save
 * leads to.
 */
export function LeaveProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [lost, setLost] = useState<string | null>(null);
  // Where the link being asked about leads; null while none is.
  const [asked, setAsked] = useState<string | null>(null);
  // Nothing is asked about a form that's saved or gone.
  if (lost === null && asked !== null) setAsked(null);
  return (
    <LostContext.Provider value={setLost}>
      <AskContext.Provider value={lost === null ? null : setAsked}>{children}</AskContext.Provider>
      {lost !== null && asked !== null && (
        <ConfirmDialog
          title="Leave without saving?"
          confirm="Leave"
          cancel="Keep editing"
          onConfirm={() => router.push(asked)}
          onClose={() => setAsked(null)}
        >
          {lost}
        </ConfirmDialog>
      )}
    </LostContext.Provider>
  );
}

/**
 * A link out of a page that can hold a form: the form's own, such as its Cancel, and the app bar's. While the form has
 * unsaved changes a dialog asks first (LeaveProvider); without any, or opened in a new tab, it's a link like any other.
 */
export function LeaveLink({
  href,
  ...props
}: Omit<ComponentProps<typeof Link>, "href" | "onNavigate"> & { href: string }) {
  const ask = useContext(AskContext);
  return (
    <Link
      href={href}
      onNavigate={(event) => {
        if (!ask) return;
        event.preventDefault();
        ask(href);
      }}
      {...props}
    />
  );
}
