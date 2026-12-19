"use client";

import { useActionState } from "react";

import { startDemo } from "./actions";

/** "Try the demo": starts a guest of a public demo, or says why the API wouldn't. */
export default function DemoButton() {
  const [state, action, pending] = useActionState(startDemo, undefined);
  return (
    <form action={action}>
      {state?.error && (
        <p className="error" role="alert">
          {state.error}
        </p>
      )}
      <button type="submit" disabled={pending}>
        {pending ? "Starting…" : "Try the demo"}
      </button>
    </form>
  );
}
