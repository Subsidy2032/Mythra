"""Media files (images, audio, video) on disk, addressed by relative keys stored with their takes."""

import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath
from typing import Any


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

    def delete_folder(self, key: str) -> int:
        """Delete a folder of media files (such as a project's or a scene's), returning how many files it held."""
        if not PurePosixPath(key).parts:
            raise ValueError("Refusing to delete the whole media folder")
        path = self.path(key)
        if not path.is_dir():
            return 0
        files = sum(1 for item in path.rglob("*") if item.is_file())
        shutil.rmtree(path)
        return files

    def folder_bytes(self, key: str) -> int:
        """How many bytes the files in a folder of media files (such as a project's) take, 0 for no folder."""
        path = self.path(key)
        if not path.is_dir():
            return 0
        return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())

    def keys(self) -> list[str]:
        """Keys of every media file, skipping hidden files such as .gitkeep."""
        if not self.root.is_dir():
            return []
        keys = []
        for path in self.root.rglob("*"):
            relative = path.relative_to(self.root)
            if path.is_file() and not any(part.startswith(".") for part in relative.parts):
                keys.append(relative.as_posix())
        return sorted(keys)

    def remove_empty_folders(self) -> None:
        """Remove folders left empty under the root, deepest first; the root itself stays."""
        folders = [path for path in self.root.rglob("*") if path.is_dir()]
        for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_hash(content: dict[str, Any]) -> str:
    """The SHA-256 a take of JSON content is known by, the same however its keys are ordered."""
    return content_hash(json.dumps(content, sort_keys=True).encode())
