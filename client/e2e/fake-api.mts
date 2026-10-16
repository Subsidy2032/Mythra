// A stand-in for the /auth routes of the Mythra API (server/api/routes/auth.py), so the end-to-end tests
// need no database. It keeps what the client relies on: status codes, detail messages, the 12-character
// minimum, and ending other sessions on a password change. The real routes are tested with pytest.
//
// Tests set its users with POST /__reset {"users": [{username, password, must_change_password}]}.
// Run with: PORT=4010 node e2e/fake-api.mts
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";

type User = { id: number; username: string; password: string; must_change_password: boolean };

let users = new Map<string, User>();
// Session token -> username. Tokens count up, so runs are the same every time.
let sessions = new Map<string, string>();
let tokensIssued = 0;

const publicUser = ({ id, username, must_change_password }: User) => ({ id, username, must_change_password });

async function readJson(request: IncomingMessage): Promise<Record<string, unknown>> {
  let text = "";
  for await (const chunk of request) text += chunk;
  return text ? JSON.parse(text) : {};
}

function send(response: ServerResponse, status: number, body?: unknown): void {
  response.writeHead(status, body === undefined ? {} : { "Content-Type": "application/json" });
  response.end(body === undefined ? undefined : JSON.stringify(body));
}

function userFor(request: IncomingMessage): User | undefined {
  const token = request.headers.authorization?.replace(/^Bearer /, "");
  const username = token ? sessions.get(token) : undefined;
  return username ? users.get(username) : undefined;
}

async function handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
  const route = `${request.method} ${request.url}`;
  if (route === "GET /__health") return send(response, 200, {});
  if (route === "POST /__reset") {
    const body = await readJson(request);
    const given = body.users as Omit<User, "id">[];
    users = new Map(given.map((user, index) => [user.username, { id: index + 1, ...user }]));
    sessions = new Map();
    tokensIssued = 0;
    return send(response, 204);
  }

  if (route === "POST /auth/login") {
    const { username, password } = await readJson(request);
    if (typeof username !== "string" || typeof password !== "string") {
      return send(response, 422, { detail: [{ msg: "Field required" }] });
    }
    const user = users.get(username);
    if (!user || user.password !== password) return send(response, 401, { detail: "Wrong username or password" });
    const token = `token-${++tokensIssued}`;
    sessions.set(token, username);
    return send(response, 200, { token, user: publicUser(user) });
  }

  const user = userFor(request);
  if (!user) return send(response, 401, { detail: "Not logged in, or the session expired" });

  if (route === "GET /auth/me") return send(response, 200, publicUser(user));
  if (route === "POST /auth/password") {
    const body = await readJson(request);
    const current = String(body.current_password);
    const next = String(body.new_password);
    if (current !== user.password) return send(response, 401, { detail: "The current password is wrong" });
    if (next.length < 12) return send(response, 400, { detail: "The new password must be at least 12 characters" });
    if (next === current) {
      return send(response, 400, { detail: "The new password must be different from the current one" });
    }
    user.password = next;
    user.must_change_password = false;
    const token = request.headers.authorization!.replace(/^Bearer /, "");
    for (const [other, username] of sessions) if (username === user.username && other !== token) sessions.delete(other);
    return send(response, 200, publicUser(user));
  }
  if (route === "POST /auth/logout") {
    sessions.delete(request.headers.authorization!.replace(/^Bearer /, ""));
    return send(response, 204);
  }
  return send(response, 404, { detail: `No route ${route}` });
}

createServer((request, response) => {
  handle(request, response).catch((error) => send(response, 500, { detail: String(error) }));
}).listen(Number(process.env.PORT), "127.0.0.1");
