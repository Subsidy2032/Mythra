"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import controls from "./controls.module.css";

/**
 * Asks before doing something that loses what was made, such as deleting a scene for good (danger), or that costs, such
 * as running one. trigger renders what opens it, given the function that does. Without one it asks as soon as it's
 * rendered, and onClose says when it's answered, either way, for what rendered it to take it away. The cancel button is
 * focused first, so Enter (or Escape) keeps things as they are; without a trigger, a field in the question is, if it
 * has one. confirmDisabled: there's nothing to confirm as the question is answered so far.
 */
export function ConfirmDialog({
  trigger,
  title,
  children,
  confirm,
  cancel = "Keep",
  danger = true,
  confirmDisabled = false,
  onConfirm,
  onClose,
}: {
  trigger?: (open: () => void) => ReactNode;
  title: string;
  children: ReactNode;
  // The confirming button's label, such as "Remove".
  confirm: string;
  cancel?: string;
  danger?: boolean;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onClose?: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useId();
  const [open, setOpen] = useState(!trigger);
  useEffect(() => {
    if (!open || !dialog.current || dialog.current.open) return;
    dialog.current.showModal();
    // Focusing the cancel button scrolls to it, and a long question is read, and answered, from its top.
    dialog.current.scrollTop = 0;
  }, [open]);
  return (
    <>
      {trigger?.(() => setOpen(true))}
      <dialog
        ref={dialog}
        className={controls.dialog}
        aria-labelledby={heading}
        onClose={() => {
          setOpen(false);
          onClose?.();
        }}
      >
        <h3 id={heading}>{title}</h3>
        <div className={controls.dialogBody}>{children}</div>
        {/* Buttons rather than a form with method="dialog": the dialog may be inside another form. */}
        <div className={controls.dialogActions}>
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>
            {cancel}
          </button>
          <button
            type="button"
            className={danger ? controls.danger : controls.accept}
            disabled={confirmDisabled}
            onClick={() => {
              dialog.current?.close();
              onConfirm();
            }}
          >
            {confirm}
          </button>
        </div>
      </dialog>
    </>
  );
}
