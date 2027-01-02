"""A small client for the copy's API (http://127.0.0.1:8010, never the person's), for probes run from this folder.

    from copy_api import call
    status, answer = call("GET", "/projects")

python3 copy_api.py login <password from the logs> <new password> sets the copy's first password and keeps the token
beside this file, which call() then sends.
"""

import json
import pathlib
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8010"
TOKEN_FILE = pathlib.Path(__file__).with_name("copy-token")


def call(method, path, body=None, raw=False):
    """The status and the answer: parsed JSON, or its bytes with raw."""
    headers = {"Content-Type": "application/json"}
    if TOKEN_FILE.exists():
        headers["Authorization"] = f"Bearer {TOKEN_FILE.read_text().strip()}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, answer = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, answer = error.code, error.read()
    if raw:
        return status, answer
    try:
        return status, json.loads(answer) if answer else None
    except ValueError:
        return status, answer[:500]


def login(first, new):
    """Log in with the copy's first password, set a new one, which every other route waits for, and keep the token."""
    status, answer = call("POST", "/auth/login", {"username": "mythra", "password": first})
    if status != 200:
        sys.exit(f"Login: {status} {answer}")
    TOKEN_FILE.write_text(answer["token"])
    print("New password:", *call("POST", "/auth/password", {"current_password": first, "new_password": new}))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "login":
        sys.exit(__doc__)
    login(*sys.argv[2:])
