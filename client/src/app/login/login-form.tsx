"use client";

import { useActionState } from "react";

import { logIn } from "./actions";

/** autoFocus: whether the username field takes the focus, as it does when the form is the page's only one. */
export default function LoginForm({ autoFocus = true }: { autoFocus?: boolean }) {
  const [state, action, pending] = useActionState(logIn, undefined);
  return (
    <form action={action}>
      <label>
        Username
        <input name="username" autoComplete="username" defaultValue={state?.username} required autoFocus={autoFocus} />
      </label>
      <label>
        Password
        <input name="password" type="password" autoComplete="current-password" required />
      </label>
      {state?.error && (
        <p className="error" role="alert">
          {state.error}
        </p>
      )}
      <button type="submit" disabled={pending}>
        {pending ? "Logging in…" : "Log in"}
      </button>
    </form>
  );
}
