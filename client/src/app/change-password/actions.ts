"use server";

import { redirect } from "next/navigation";

import { ApiError, changePassword } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

export type ChangePasswordState = { error: string } | undefined;

export async function changeOwnPassword(_state: ChangePasswordState, formData: FormData): Promise<ChangePasswordState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const current = String(formData.get("current") ?? "");
  const next = String(formData.get("new") ?? "");
  if (next !== String(formData.get("confirm") ?? "")) return { error: "The new passwords don't match" };
  try {
    await changePassword(token, current, next);
  } catch (error) {
    // The API explains what's wrong: the current password, or the new one's length.
    if (error instanceof ApiError && (error.status === 400 || error.status === 401)) return { error: error.message };
    throw error;
  }
  redirect("/");
}
