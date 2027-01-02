# Releases

A release is a version of Mythra that runs without its code: ready-made images of the server and the client, and one `compose.yaml` that runs them. The images are on GitHub's container registry, `ghcr.io/subsidy2032/mythra-server` and `ghcr.io/subsidy2032/mythra-client`, for x86 and ARM machines. The file is `compose.release.yaml` in the code, attached to each release with its version filled in.

## Running one

In a new folder:

```sh
curl -fsSLO https://github.com/Subsidy2032/Mythra/releases/latest/download/compose.yaml
docker compose up -d
docker compose logs api | grep "first user"   # the generated password of the mythra user
```

**Updating.** Run the first two commands again, in the same folder: the new file names the new release's images, and `migrate` brings the database up to date. Going back to an older release isn't supported once a newer one has migrated the database, so back up the `postgres-data`, `media` and `secret` volumes first.

**Settings.** None are needed. Those in `.env.example` can go in a `.env` file next to `compose.yaml`, except the database's, the media folder's and the secret key file's, which the file sets itself. The API and the database aren't published on the host.

**Its data** is in volumes of the `mythra-release` project, whatever folder the file is in, so it's apart from a stack built from the code. Both use port 9743, so set `MYTHRA_CLIENT_PORT` to run them at once.

**A bad signature error** in the browser (`SEC_ERROR_BAD_SIGNATURE` in Firefox) means it knows an older certificate authority (CA) of the same name. Caddy makes a new one whenever the `caddy-data` volume is new, as after `docker compose down -v`. Remove the old one from the browser's certificate authorities ("Mythra release", or "Caddy Local Authority" for 0.1.0) and restart the browser. An install that began with 0.1.0 keeps its CA, and so its name, until the volume is deleted, which leaves the projects alone:

```sh
docker compose rm -sf caddy
docker volume rm mythra-release_caddy-data
docker compose up -d
```

Local models can't run on the images: the server image doesn't have their libraries, which would make it over 10 GB, so build it with `compose.gpu.yaml` instead (see `docs/local-models.md`). The project form lists them disabled, saying they're not installed here (a saved project's own stays an option in its edit form, saying the same, until another is saved). That includes the local text model, which needs Ollama rather than the libraries, since the release has no Ollama. It can run on one of your own that has the model, if `MYTHRA_OLLAMA_URL` in `.env` is an address the containers can reach: the default, `127.0.0.1`, is the container itself. A public demo is built from the code too (`docs/demo.md`).

## Making one

1. Set the version in `server/pyproject.toml` and in `client/` (`npm version 0.2.0 --no-git-tag-version`, which also changes the lock file), and get it onto `main`.
2. Write the release's notes as a draft [on GitHub](https://github.com/Subsidy2032/Mythra/releases/new), with the tag `v0.2.0`. A draft doesn't make the tag.
3. Push the tag, from an up-to-date `main`:

   ```sh
   git tag v0.2.0
   git push origin v0.2.0
   ```

4. Wait for the Release workflow (`.github/workflows/release.yml`) to pass, then publish the draft. Publishing it first works too, since that makes the tag, but the release is then out before its images and its `compose.yaml` are, and the README's download fails until they're there.

The workflow refuses a tag whose version isn't the code's. It runs the same checks as a pull request, builds the images on an x86 and an ARM machine, and starts Mythra from them on each, up to the login page. Only then do the images get the version's tag and `latest`, and the release its `compose.yaml` (on a new draft, if there isn't one). A version with a hyphen (`v0.2.0-rc.1`) is one to try first, and doesn't become `latest`.

**The first time**, the two packages may start out private, and the workflow's last job then fails, saying so. Open each from the [profile's packages](https://github.com/Subsidy2032?tab=packages), choose Package settings, then Change visibility, then Public, and run the failed job again.
