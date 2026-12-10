"""The deployment's secret key, which providers' API keys are encrypted with in the database
(server/deployment/keys.py).

It's a file of its own, outside the database, so a copy of the database (a backup, a dump) doesn't give the keys away.
The migrate service makes it on the first start (python -m server.db.upgrade), in its own Docker volume; outside Docker
it's server/data/secret.key. It's never replaced: losing it means the keys have to be entered again, so it's backed up
with the database.
"""

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet


class SecretKeyError(RuntimeError):
    """The secret key file is missing, isn't a key, or is somewhere it mustn't be."""


def ensure_secret_key(path: Path) -> bool:
    """Make the secret key file if there's none; True when it made one. One that exists is checked, never replaced.

    The key is written to a file of its own first, then linked into place, which fails if another process made one in
    the meantime: nobody ever reads a half-written key.
    """
    if path.exists():
        _fernet(path)
        return False
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(Fernet.generate_key())
            file.flush()
            os.fsync(file.fileno())
        os.link(draft, path)
    except FileExistsError:
        _fernet(path)
        return False
    finally:
        draft.unlink(missing_ok=True)
    return True


def read_secret_key(path: Path, media_dir: Path) -> Fernet:
    """The secret key in path, to encrypt and decrypt with. A key inside the media folder is refused: media is served,
    and the orphaned media scan deletes files it doesn't know."""
    if path.resolve().is_relative_to(media_dir.resolve()):
        raise SecretKeyError(f"The secret key file {path} is inside the media folder {media_dir}; keep it outside it")
    if not path.is_file():
        raise SecretKeyError(f"There's no secret key file at {path}; python -m server.db.upgrade makes one")
    return _fernet(path)


def _fernet(path: Path) -> Fernet:
    try:
        return Fernet(path.read_bytes().strip())
    except (ValueError, OSError) as error:
        raise SecretKeyError(f"{path} isn't a secret key Mythra made: {error}") from error
