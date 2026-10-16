# Web client

The client (`client/`) is a Next.js app (App Router, TypeScript). For now it has a login page, a page for changing the password, and an empty home page. It talks to the API (`docs/api.md`) from the Next server only: the browser never calls the API, and the session token stays in an httpOnly cookie.

## Running it

With Docker Compose, the `client` service serves Next on plain HTTP inside compose, and the `caddy` service serves it over HTTPS:

```sh
docker compose up -d --build
docker compose logs api | grep "first user"   # the generated password of the mythra user
```

Open https://localhost:9743 (`MYTHRA_CLIENT_PORT` changes the port), log in as `mythra` with that password, and choose a new one. It's only published on localhost; to reach it from other machines, drop the `127.0.0.1:` from the caddy port in `compose.yaml` and set `MYTHRA_CLIENT_HOSTNAME` to the name they use.

From the client folder instead, for development (with the API running on http://127.0.0.1:8000, or `MYTHRA_API_URL` set in the environment or `client/.env.local`):

```sh
npm install
npm run dev     # http://localhost:3000, without Caddy
npm run lint
npm run build
```

## Tests

```sh
npm test            # unit tests (Vitest): src/**/*.test.ts
npm run test:e2e    # end-to-end tests (Playwright): e2e/*.spec.ts
```

- **Unit tests** cover `src/lib` and the Server Actions, with Next's `cookies()` and `redirect()` replaced by the fakes in `src/test/next.ts`, and the API calls mocked.
- **End-to-end tests** build the app, start its standalone server on port 3100, and drive it in Chromium. The app talks to `e2e/fake-api.mts` on port 4010, an in-memory stand-in for the API's `/auth` routes, so no database is needed. Each test sets the fake's users. The real routes are tested with pytest (`server/tests/test_auth.py`); keep the fake's messages and rules in line with them.
- Playwright needs its browser once: `npx playwright install chromium`. A failed run leaves a trace in `test-results/` (`npx playwright show-trace <trace.zip>`) and a report in `playwright-report/`.

## HTTPS

Caddy (`caddy/Caddyfile`) issues the certificate from its own local CA, which is kept in the `caddy-data` volume, for `localhost` (or `MYTHRA_CLIENT_HOSTNAME`) and `127.0.0.1`. Browsers warn until that CA is trusted. Copy its root certificate out and import it into the browser or the system's trust store:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./mythra-root.crt
curl --cacert mythra-root.crt -I https://localhost:9743/   # 307 to /login
```

Deleting the `caddy-data` volume makes a new CA, which has to be trusted again. For a real certificate, replace `tls internal` in the Caddyfile with the certificate and key files.

## Sessions

- `src/proxy.ts` sends requests without a session cookie to `/login`. It doesn't check the session, so it's only a shortcut.
- Pages check the session with the API: `requireUser()` (`src/lib/session.ts`) sends a visitor who isn't logged in to `/login`, and a user with a generated password to `/change-password`. Every new page should call it.
- The login and change-password forms are Server Actions next to their pages (`actions.ts`), so they also work without JavaScript.
