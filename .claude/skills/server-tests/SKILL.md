---
name: server-tests
description: Run the server's checks (Ruff, Pyright, pytest) in the throwaway mythra-tests container, in the background, and stop the container when they're done. Use after changing anything under server/, before saying server work is done, or when asked to run the server's tests.
---

# Running the server's tests

The server's tests run in Docker, never in the host's `.venv`: `scripts/server-tests.sh` does the whole process. It starts a `mythra-tests` container from the worker's image (with `compose.dev.yaml`'s read-only mount of `server/`), against the stack's Postgres. It installs the dev tools that `server/pyproject.toml` pins and runs Ruff, Pyright and pytest. At the end, it stops the container in the background.

## How to run it

1. **The whole suite takes some minutes, so run it in the background.** It's split into parts that run at the same time, one for each of the machine's cores (at most 8), each with a database of its own; `MYTHRA_TEST_PARTS=1` runs it in one. Use the Bash tool with `run_in_background: true` and a timeout of at least 600000:

   ```sh
   scripts/server-tests.sh
   ```

   Keep working while it runs. You're told when it finishes: then read its output file. Don't poll it or sleep while waiting.

2. **For a few files or tests, run in the foreground.** Arguments other than the script's own go to pytest, from `server/`:

   ```sh
   scripts/server-tests.sh tests/test_errors.py
   scripts/server-tests.sh -k marked tests/test_video_sound.py
   ```

3. **When iterating, keep the container.** Starting it and installing the tools takes about 20 seconds:

   ```sh
   scripts/server-tests.sh --keep tests/test_errors.py      # fix, rerun with --keep, ...
   scripts/server-tests.sh                                  # the last, full run stops it
   ```

   If you stop early after `--keep`, run `scripts/server-tests.sh --stop`. Don't leave the container running when you're done.

4. `--no-checks` skips Ruff and Pyright, for quick reruns of a failing test. The final run should include them.

## Reading the result

- Of a run in parts, each part that passed is a line, and one with something wrong shows its whole output. A part also fails when it doesn't account for every test it was given.
- The script ends with `== All passed`, or `== FAILED: <which>` and exits 1. The output above that line says why.
- Report failures as they are, with their output. Don't call the work done while any check fails.
- `tests/test_static_checks.py` is always deselected, because the script runs Ruff and Pyright itself. Two tests reported as deselected is expected.
- "Another run of every test is still going" means what it says, or that one was stopped with Ctrl-C and its tests went on in the container: `scripts/server-tests.sh --stop` ends them.
- `Can't reach the test database` means the stack's Postgres isn't up: `docker compose up -d postgres`.

## Things to know

- `server/` is mounted read-only, so tools run without caches (`--no-cache`, `-p no:cacheprovider`). To fix lint, edit the files on the host and rerun. `ruff --fix` inside the container can't write.
- The tests don't need the API or the worker restarted. The running app does: after a server change, `docker compose restart api worker`. The dev setup doesn't reload server code.
- Tests are deterministic: replace randomness, such as seeds or `failures.new_reference`, with `monkeypatch` and assert on it.
