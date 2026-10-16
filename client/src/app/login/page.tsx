import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/session";

import LoginForm from "./login-form";

export const metadata: Metadata = {
  title: "Log in · Mythra",
};

export default async function LoginPage() {
  if (await getCurrentUser()) redirect("/");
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
