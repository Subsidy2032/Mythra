import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE } from "@/lib/session-cookie";

/**
 * Sends requests without a session cookie to the login page. This is only an optimistic check, so pages
 * don't render for nobody: pages check the session with the API themselves (requireUser in src/lib/session.ts).
 */
export function proxy(request: NextRequest) {
  if (!request.cookies.has(SESSION_COOKIE)) {
    return NextResponse.redirect(new URL("/login", request.url));
  }
  return NextResponse.next();
}

// Not the login page, static files or the app's icons (app/icon.tsx, app/apple-icon.tsx), which the login page shows too.
export const config = {
  matcher: ["/((?!login|_next/static|_next/image|favicon.ico|icon|apple-icon).*)"],
};
