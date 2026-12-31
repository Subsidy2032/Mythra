import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, changePassword, createGuest, getDeployment, getJob, listJobs, login, me } from "@/lib/api";
import { apiJob } from "@/test/models";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

function respond(status: number, body?: unknown, statusText = "") {
  const text = body === undefined ? null : typeof body === "string" ? body : JSON.stringify(body);
  fetchMock.mockResolvedValueOnce(new Response(text, { status, statusText }));
}

function lastRequest() {
  const [url, init] = fetchMock.mock.lastCall!;
  return { url, ...init, body: init?.body === undefined ? undefined : JSON.parse(String(init.body)) };
}

const USER = { id: 1, username: "mythra", must_change_password: true, expires_at: null };

describe("requests", () => {
  it("logs in with a JSON body and no token", async () => {
    respond(200, { token: "t1", user: USER });
    expect(await login("mythra", "secret")).toEqual({ token: "t1", user: USER });
    expect(lastRequest()).toEqual({
      url: "http://api.test/auth/login",
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: { username: "mythra", password: "secret" },
      cache: "no-store",
    });
  });

  it("sends the session token as a bearer token", async () => {
    respond(200, USER);
    expect(await me("t1")).toEqual(USER);
    expect(lastRequest()).toMatchObject({
      url: "http://api.test/auth/me",
      method: "GET",
      headers: { Authorization: "Bearer t1" },
      body: undefined,
    });
  });

  it("asks whether this is a demo without a token", async () => {
    respond(200, { demo: null });
    expect(await getDeployment()).toEqual({ demo: null });
    expect(lastRequest()).toMatchObject({ url: "http://api.test/deployment", method: "GET", headers: {} });
  });

  it("starts a guest with the visitor's address", async () => {
    const guest = { ...USER, must_change_password: false, expires_at: "2026-12-16T12:00:00Z" };
    respond(201, { token: "t2", user: guest });
    expect(await createGuest("203.0.113.7")).toEqual({ token: "t2", user: guest });
    expect(lastRequest()).toMatchObject({
      url: "http://api.test/auth/guest",
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: { address: "203.0.113.7" },
    });
  });

  it("changes the password with the API's field names", async () => {
    respond(200, { ...USER, must_change_password: false });
    await changePassword("t1", "old password", "new password");
    expect(lastRequest()).toMatchObject({
      url: "http://api.test/auth/password",
      method: "POST",
      headers: { Authorization: "Bearer t1", "Content-Type": "application/json" },
      body: { current_password: "old password", new_password: "new password" },
    });
  });
});

describe("jobs", () => {
  it("are asked for with the caller's time limit", async () => {
    const { signal } = new AbortController();
    const job = apiJob({ id: 6 });
    respond(200, job);
    expect(await getJob("t1", 6, signal)).toEqual(job);
    expect(lastRequest()).toMatchObject({ url: "http://api.test/jobs/6", method: "GET" });
    expect(lastRequest().signal).toBe(signal);

    respond(200, [job]);
    expect(await listJobs("t1", "night-signal", ["queued", "running"], signal)).toEqual([job]);
    expect(lastRequest().url).toBe("http://api.test/projects/night-signal/jobs?status=queued&status=running");
    expect(lastRequest().signal).toBe(signal);
  });

  it("are waited for as long as the API takes when no limit is given, as a page's load does", async () => {
    respond(200, []);
    expect(await listJobs("t1", "night-signal")).toEqual([]);
    expect(lastRequest().url).toBe("http://api.test/projects/night-signal/jobs");
    expect(lastRequest().signal).toBeUndefined();
  });

  it("fail with the limit's reason when it ends a call the API hasn't answered, not with an API's error", async () => {
    const timeout = new DOMException("The operation was aborted due to timeout", "TimeoutError");
    fetchMock.mockRejectedValueOnce(timeout);
    await expect(getJob("t1", 6, AbortSignal.abort(timeout))).rejects.toBe(timeout);
  });
});

describe("errors", () => {
  async function errorOf(call: Promise<unknown>): Promise<ApiError> {
    const error = await call.catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    return error as ApiError;
  }

  it("carry the API's detail message", async () => {
    respond(401, { detail: "Wrong username or password" });
    const error = await errorOf(login("mythra", "wrong"));
    expect([error.status, error.message]).toEqual([401, "Wrong username or password"]);
  });

  it("fall back to the status text for validation errors, whose detail is a list", async () => {
    respond(422, { detail: [{ loc: ["body", "password"], msg: "Field required" }] }, "Unprocessable Content");
    const error = await errorOf(login("mythra", ""));
    expect([error.status, error.message]).toEqual([422, "Unprocessable Content"]);
  });

  it("carry what else the API says: a reference to its log, the kind of a provider's problem, an outdated page", async () => {
    const refused = { detail: [{ loc: ["body", "titel"], msg: "Extra inputs are not permitted" }], ref: "ab12cd", outdated: true };
    respond(422, refused);
    expect((await errorOf(login("mythra", "x"))).info).toEqual({ ref: "ab12cd", outdated: true });
    respond(502, { detail: "Kling is busy", kind: "busy", ref: null });
    const busy = await errorOf(me("t1"));
    expect([busy.message, busy.info]).toEqual(["Kling is busy", { kind: "busy" }]);
  });

  it("fall back to the status text when the body isn't JSON", async () => {
    respond(502, "<html>Bad Gateway</html>", "Bad Gateway");
    const error = await errorOf(me("t1"));
    expect([error.status, error.message]).toEqual([502, "Bad Gateway"]);
  });
});
