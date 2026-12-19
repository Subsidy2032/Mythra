"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { ApiError, createGuest, login, type Login } from "@/lib/api";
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

export type DemoState = { error: string } | undefined;

/**
 * Starts a guest of a public demo and sends them home. The API counts the guests each visitor's address starts, so
 * it's given the address Caddy saw: the first in X-Forwarded-For, which Caddy sets itself rather than pass on.
 */
export async function startDemo(): Promise<DemoState> {
  const address = (await headers()).get("x-forwarded-for")?.split(",")[0].trim() || null;
  let result: Login;
  try {
    result = await createGuest(address);
  } catch (error) {
    // The demo is full (503), or the address started too many guests (429): the API says which.
    if (error instanceof ApiError && (error.status === 503 || error.status === 429)) return { error: error.message };
    throw error;
  }
  await setSessionToken(result.token, result.user.expires_at);
  redirect("/");
}
