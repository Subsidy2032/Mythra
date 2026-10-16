import "server-only";

// The Mythra API (server/api). Called from the Next server only; the browser never talks to it.
const API_URL = process.env.MYTHRA_API_URL ?? "http://127.0.0.1:8000";

export type User = {
  id: number;
  username: string;
  must_change_password: boolean;
};

export type Login = {
  token: string;
  user: User;
};

/** An error response from the API, with its `detail` message. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(
  path: string,
  { method = "GET", token, body }: { method?: string; token?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    // Validation errors (422) have a list as detail; the others a message.
    const detail = typeof error?.detail === "string" ? error.detail : response.statusText;
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export function login(username: string, password: string): Promise<Login> {
  return request("/auth/login", { method: "POST", body: { username, password } });
}

export function me(token: string): Promise<User> {
  return request("/auth/me", { token });
}

export function changePassword(token: string, currentPassword: string, newPassword: string): Promise<User> {
  return request("/auth/password", {
    method: "POST",
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}
