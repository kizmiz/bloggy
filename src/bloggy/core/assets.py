"""Asset storage interface. Local disk now; S3/GCS/Azure adapters in M7."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Protocol

from bloggy.core.config import assets_path, ensure_home


class AssetStore(Protocol):
    def put(self, key: str, data: bytes) -> str: ...
    def open(self, key: str) -> BinaryIO: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def location(self, key: str) -> str: ...


class LocalAssetStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or assets_path()

    def _path(self, key: str) -> Path:
        clean = Path(key)
        if clean.is_absolute() or ".." in clean.parts:
            raise ValueError(f"Invalid asset key: {key!r}")
        return self.root / clean

    def put(self, key: str, data: bytes) -> str:
        ensure_home()
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def open(self, key: str) -> BinaryIO:
        return self._path(key).open("rb")

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass

    def location(self, key: str) -> str:
        return str(self._path(key))
