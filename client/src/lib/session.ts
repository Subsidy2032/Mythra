import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import { ApiError, getDeployment, me, type Demo, type User } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";

// The same as SESSION_LIFETIME in server/auth/users.py.
const SESSION_MAX_AGE_SECONDS = 14 * 24 * 60 * 60;

export async function getSessionToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

/**
 * Only in Server Actions and Route Handlers: pages can't set cookies.
 * expiresAt: when a guest's session ends (ISO 8601), which the cookie then lasts until; a user's lasts as long as
 * their sessions do.
 */
export async function setSessionToken(token: string, expiresAt: string | null = null): Promise<void> {
  const lasts = expiresAt === null ? { maxAge: SESSION_MAX_AGE_SECONDS } : { expires: new Date(expiresAt) };
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    // Caddy serves the client over HTTPS; browsers also accept secure cookies on http://localhost (npm run dev).
    secure: true,
    sameSite: "lax",
    path: "/",
    ...lasts,
  });
}

/** The logged-in user, or null. The API checks the session, once per request. */
export const getCurrentUser = cache(async (): Promise<User | null> => {
  const token = await getSessionToken();
  if (!token) return null;
  try {
    return await me(token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
});

/** What a guest may use when this is a public demo, or null; asked of the API once per request. */
export const getDemo = cache(async (): Promise<Demo | null> => (await getDeployment()).demo);

/** For every page but login and changing the password: a logged-in user who chose their own password. */
export async function requireUser(): Promise<User> {
  const user = await getCurrentUser();
  if (!user) redirect("/login");
  if (user.must_change_password) redirect("/change-password");
  return user;
}
