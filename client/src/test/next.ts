// Fakes for the parts of Next.js the server code calls, for unit tests:
//
//   vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
//   vi.mock("next/navigation", async () => (await import("@/test/next")).navigationMock);

/** What the fake redirect() throws, like the real one, so code after it doesn't run. */
export class Redirect extends Error {
  readonly digest: string;
  constructor(readonly url: string) {
    super(`Redirect to ${url}`);
    this.digest = `NEXT_REDIRECT;replace;${url};307;`;
  }
}

/** What the fake notFound() throws, like the real one, so code after it doesn't run. */
export class NotFound extends Error {
  readonly digest = "NEXT_HTTP_ERROR_FALLBACK;404";
  constructor() {
    super("Not found");
  }
}

type Cookie = { name: string; value: string; [option: string]: unknown };

/** The request's cookies, as cookies() returns them. Tests reset it in beforeEach. */
export class CookieJar {
  readonly cookies = new Map<string, Cookie>();

  get(name: string): Cookie | undefined {
    return this.cookies.get(name);
  }

  has(name: string): boolean {
    return this.cookies.has(name);
  }

  set(name: string, value: string, options: Record<string, unknown> = {}): void {
    this.cookies.set(name, { name, value, ...options });
  }

  clear(): void {
    this.cookies.clear();
  }
}

export const jar = new CookieJar();

/** The request's headers, as headers() returns them. Tests that read them set them in beforeEach. */
export const requestHeaders = { current: new Headers() };

export const headersMock = { cookies: async () => jar, headers: async () => requestHeaders.current };

export const navigationMock = {
  redirect: (url: string): never => {
    throw new Redirect(url);
  },
  RedirectType: { push: "push", replace: "replace" },
  notFound: (): never => {
    throw new NotFound();
  },
};

/** The URL a call redirected to; fails if it returned or threw something else. */
export async function redirectOf(call: Promise<unknown>): Promise<string> {
  try {
    await call;
  } catch (error) {
    if (error instanceof Redirect) return error.url;
    throw error;
  }
  throw new Error("Expected a redirect, but it returned");
}

export function formData(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}
