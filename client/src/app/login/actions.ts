"use server";

import { redirect } from "next/navigation";

import { ApiError, login, type Login } from "@/lib/api";
import { setSessionToken } from "@/lib/session";

export type LoginState = { error: string; username: string } | undefined;

export async function logIn(_state: LoginState, formData: FormData): Promise<LoginState> {
  const username = String(formData.get("username") ?? "");
  const password = String(formData.get("password") ?? "");
  let result: Login;
  try {
    result = await login(username, password);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return { error: error.message, username };
    if (error instanceof ApiError && error.status === 422) return { error: "Enter a username and password", username };
    throw error;
  }
  await setSessionToken(result.token);
  // A generated password has to be replaced before anything else.
  redirect(result.user.must_change_password ? "/change-password" : "/");
}
