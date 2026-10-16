import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { getCurrentUser } from "@/lib/session";

import ChangePasswordForm from "./change-password-form";

export const metadata: Metadata = {
  title: "Change password · Mythra",
};

export default async function ChangePasswordPage() {
  const user = await getCurrentUser();
  if (!user) redirect("/login");
  return (
    <main className="auth-page">
      <div className="auth-card">
        <h1>Change password</h1>
        <p className="hint">
          {user.must_change_password
            ? `${user.username} has a generated password. Choose your own to continue.`
            : `Choose a new password for ${user.username}.`}
        </p>
        <ChangePasswordForm />
      </div>
    </main>
  );
}
