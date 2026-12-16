"""Asset storage interface: local disk by default, S3 when configured."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO, Protocol

from bloggy.core.config import assets_path, ensure_home, load_config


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


def parse_s3_bucket(value: str) -> tuple[str, str]:
    """Parse `bucket`, `s3://bucket` or `s3://bucket/prefix` into (bucket, prefix)."""
    raw = (value or "").strip()
    if raw.startswith("s3://"):
        raw = raw[5:]
    raw = raw.strip("/")
    if not raw:
        raise ValueError("Bucket name cannot be empty")
    bucket, _, prefix = raw.partition("/")
    return bucket, prefix.strip("/")


class S3AssetStore:
    """Asset store backed by an S3 bucket (or S3-compatible endpoint)."""

    def __init__(
        self,
        bucket: str,
        *,
        prefix: str = "",
        region: str | None = None,
        client: Any = None,
    ) -> None:
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.region = region
        self._client = client

    def _s3(self) -> Any:
        if self._client is None:
            try:
                import boto3
            except ImportError as exc:
                raise RuntimeError(
                    "S3 storage needs boto3. Install it with: uv pip install 'bloggy[aws]'"
                ) from exc
            self._client = boto3.client("s3", region_name=self.region)
        return self._client

    def _key(self, key: str) -> str:
        clean = key.lstrip("/")
        if ".." in Path(clean).parts:
            raise ValueError(f"Invalid asset key: {key!r}")
        return f"{self.prefix}/{clean}" if self.prefix else clean

    def put(self, key: str, data: bytes) -> str:
        object_key = self._key(key)
        self._s3().put_object(Bucket=self.bucket, Key=object_key, Body=data)
        return self.location(key)

    def open(self, key: str) -> BinaryIO:
        body = self._s3().get_object(Bucket=self.bucket, Key=self._key(key))["Body"]
        return body

    def exists(self, key: str) -> bool:
        try:
            self._s3().head_object(Bucket=self.bucket, Key=self._key(key))
            return True
        except Exception as exc:  # noqa: BLE001 - botocore ClientError without hard dependency
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def delete(self, key: str) -> None:
        self._s3().delete_object(Bucket=self.bucket, Key=self._key(key))

    def location(self, key: str) -> str:
        return f"s3://{self.bucket}/{self._key(key)}"


def get_asset_store(config: Any = None) -> LocalAssetStore | S3AssetStore:
    """Pick the asset store from config: S3 when asset_bucket is set, else local disk."""
    cfg = config if config is not None else load_config()
    bucket = getattr(cfg, "asset_bucket", None)
    if bucket:
        name, prefix = parse_s3_bucket(bucket)
        return S3AssetStore(name, prefix=prefix, region=getattr(cfg, "asset_region", None))
    return LocalAssetStore()
