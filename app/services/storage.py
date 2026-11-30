import io
import logging
import re
import warnings
from pathlib import Path, PurePosixPath
from typing import Protocol
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class FileStorage(Protocol):
    """Store relative keys in the DB; the backend determines paths and URLs."""

    async def put(self, key: str, content: bytes) -> None: ...
    async def delete(self, key: str) -> None: ...
    def url(self, key: str | None) -> str | None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def path(self, key: str) -> Path:
        if (
            not key
            or "\\" in key
            or ":" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise ValueError("Invalid storage key")
        path = self.root.joinpath(*PurePosixPath(key).parts).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Storage key must stay inside the storage directory")
        return path

    async def put(self, key: str, content: bytes) -> None:
        path = self.path(key)

        def write():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                try:
                    target.write(content)
                except BaseException:
                    target.close()
                    path.unlink(missing_ok=True)
                    raise

        await run_in_threadpool(write)

    async def delete(self, key: str) -> None:
        await run_in_threadpool(self.path(key).unlink, missing_ok=True)

    def url(self, key: str | None) -> str | None:
        if not key or key.split("/", 1)[0] not in {"profile_photo", "logo", "store_banner"}:
            return None
        try:
            self.path(key)
        except ValueError:
            return None
        return f"/storage/{quote(key, safe='/')}"


def image_extension(content: bytes) -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                extension = FORMATS.get(image.format)
                if extension is None:
                    raise HTTPException(422, "Choose a JPG, PNG, or WebP image.")
                if image.width * image.height > 20_000_000:
                    raise HTTPException(422, "Choose an image up to 20 million pixels.")
                image.verify()
            with Image.open(io.BytesIO(content)) as image:
                image.load()
        return extension
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise HTTPException(
            422, "The uploaded file is not a valid JPG, PNG, or WebP image."
        ) from None


async def store_image(storage, upload, folder, *, max_bytes, label, owner_id=None):
    content = await upload.read(max_bytes + 1)
    if not content:
        raise HTTPException(422, "Choose a non-empty image file.")
    if len(content) > max_bytes:
        limit = max_bytes / (1024 * 1024)
        raise HTTPException(413, f"{label} must be {limit:g} MB or smaller.")
    extension = await run_in_threadpool(image_extension, content)
    prefix = f"{owner_id}_" if owner_id is not None else ""
    key = f"{folder}/{prefix}{uuid4().hex}.{extension}"
    await storage.put(key, content)
    return key


async def delete_image(storage, key, folder, *, owner_id=None):
    # Delete only generated keys in the expected folder (and account, if supplied).
    prefix = f"{owner_id}_" if owner_id is not None else ""
    pattern = rf"{re.escape(folder + '/' + prefix)}[0-9a-f]{{32}}\.(jpg|png|webp)"
    if not key or not re.fullmatch(pattern, key):
        return
    try:
        await storage.delete(key)
    except Exception:
        logger.exception("Could not clean up a stored image")
