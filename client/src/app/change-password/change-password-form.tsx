"use client";

import { useActionState } from "react";

import { changeOwnPassword } from "./actions";

// The same as MIN_PASSWORD_LENGTH in server/auth/users.py, which is what's enforced.
const MIN_PASSWORD_LENGTH = 12;

export default function ChangePasswordForm() {
  const [state, action, pending] = useActionState(changeOwnPassword, undefined);
  return (
    <form action={action}>
      <label>
        Current password
        <input name="current" type="password" autoComplete="current-password" required autoFocus />
      </label>
      <label>
        New password
        <input name="new" type="password" autoComplete="new-password" minLength={MIN_PASSWORD_LENGTH} required />
      </label>
      <label>
        Repeat the new password
        <input name="confirm" type="password" autoComplete="new-password" minLength={MIN_PASSWORD_LENGTH} required />
      </label>
      {state?.error && (
        <p className="error" role="alert">
          {state.error}
        </p>
      )}
      <button type="submit" disabled={pending}>
        {pending ? "Saving…" : "Change password"}
      </button>
    </form>
  );
}
