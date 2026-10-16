"""Media files (images, audio, video) on disk, addressed by relative keys stored with their takes."""

import hashlib
from pathlib import Path, PurePosixPath


class MediaStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path(self, key: str) -> Path:
        relative = PurePosixPath(key)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid media key {key!r}")
        return self.root / relative

    def write(self, key: str, data: bytes) -> str:
        """Write a file and return the SHA-256 of its content."""
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return content_hash(data)

    def read(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
