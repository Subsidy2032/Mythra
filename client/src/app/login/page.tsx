import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { getCurrentUser, getDemo } from "@/lib/session";

import DemoButton from "./demo-button";
import LoginForm from "./login-form";

export const metadata: Metadata = {
  title: "Log in · Mythra",
};

export default async function LoginPage() {
  if (await getCurrentUser()) redirect("/");
  const demo = await getDemo();
  if (demo) {
    // A public demo: visitors start as guests; the form is for whoever runs it.
    return (
      <main className="auth-page">
        <div className="auth-card">
          <h1>Mythra</h1>
          <p className="hint">
            Mythra makes short films and commercials from a premise: a script, reference images, voices, music, sound
            effects and video clips, put together scene by scene. This demo runs only mock models, which make
            placeholders (plain colours, silence, a moving square), so you can try every step without an account or API
            keys. What you make is deleted {demo.guest_hours} hours after you start.
          </p>
          <p className="hint">
            To run Mythra yourself with real providers, see it on <a href={demo.source_url}>GitHub</a>.
          </p>
          <DemoButton />
          <details className="auth-other">
            <summary>Log in with an account</summary>
            <LoginForm autoFocus={false} />
          </details>
        </div>
      </main>
    );
  }
  return (
    <main className="auth-page">
      <div className="auth-card">
        <h1>Mythra</h1>
        <p className="hint">Log in to continue.</p>
        <LoginForm />
      </div>
    </main>
  );
}
