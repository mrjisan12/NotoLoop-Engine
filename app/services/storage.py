import io
import logging
import re
import warnings
from pathlib import Path, PurePosixPath
from typing import Protocol
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class FileStorage(Protocol):
    """Store relative keys in the DB; the backend determines paths and URLs."""

    async def put(self, key: str, content: bytes) -> None: ...
    async def get(self, key: str) -> bytes | None: ...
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

    async def get(self, key: str) -> bytes | None:
        path = self.path(key)

        def read():
            if not path.is_file():
                return None
            return path.read_bytes()

        return await run_in_threadpool(read)

    async def delete(self, key: str) -> None:
        await run_in_threadpool(self.path(key).unlink, missing_ok=True)

    def url(self, key: str | None) -> str | None:
        allowed_folders = {
            "profile_photo",
            "logo",
            "store_banner",
            "resource_thumbnail",
            "resource_preview",
            "withdrawal_proof",
            "promo_popup",
            "blog_cover",
        }
        if not key or key.split("/", 1)[0] not in allowed_folders:
            return None
        try:
            self.path(key)
        except ValueError:
            return None
        return f"/storage/{quote(key, safe='/')}"


def _validate_and_normalize_image(content: bytes) -> tuple[str, bytes]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                img_format = image.format
                extension = FORMATS.get(img_format)
                if extension is None:
                    raise HTTPException(422, "Choose a JPG, PNG, or WebP image.")
                needs_resize = (image.width * image.height) > 20_000_000
                image.verify()
            with Image.open(io.BytesIO(content)) as image:
                image.load()
                if needs_resize:
                    normalized = ImageOps.exif_transpose(image)
                    normalized.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
                    if img_format == "JPEG" and normalized.mode not in {"RGB", "L"}:
                        normalized = normalized.convert("RGB")
                    out = io.BytesIO()
                    save_kwargs = {"quality": 88, "optimize": True} if img_format in {"JPEG", "WEBP"} else {"optimize": True}
                    normalized.save(out, format=img_format, **save_kwargs)
                    return extension, out.getvalue()
        return extension, content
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


def image_extension(content: bytes) -> str:
    extension, _ = _validate_and_normalize_image(content)
    return extension


async def store_image(storage, upload, folder, *, max_bytes, label, owner_id=None):
    content = await upload.read(max_bytes + 1)
    if not content:
        raise HTTPException(422, "Choose a non-empty image file.")
    if len(content) > max_bytes:
        limit = max_bytes / (1024 * 1024)
        raise HTTPException(413, f"{label} must be {limit:g} MB or smaller.")
    extension, normalized_content = await run_in_threadpool(
        _validate_and_normalize_image, content
    )
    prefix = f"{owner_id}_" if owner_id is not None else ""
    key = f"{folder}/{prefix}{uuid4().hex}.{extension}"
    await storage.put(key, normalized_content)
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


def inspect_pdf_bytes(content: bytes) -> int:
    header_slice = content[:1024].lstrip(b"\xef\xbb\xbf\r\n\t ")
    if not header_slice.startswith(b"%PDF-"):
        raise HTTPException(422, "Upload a valid PDF file.")
    page_matches = re.findall(rb"/Type\s*/Page(?![a-zA-Z0-9])", content)
    return max(1, len(page_matches)) if page_matches else 1


def sanitize_pdf_filename(filename: str | None, fallback: str = "resource.pdf") -> str:
    raw_name = Path(filename or fallback).name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", raw_name).strip(" ._")
    if not cleaned:
        cleaned = fallback
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:160]


async def store_resource_pdf(
    storage: FileStorage,
    upload,
    *,
    max_bytes: int,
    owner_id: int,
) -> tuple[str, str, int, int]:
    content = await upload.read(max_bytes + 1)
    if not content:
        raise HTTPException(422, "Choose a non-empty PDF file.")
    if len(content) > max_bytes:
        limit = max_bytes / (1024 * 1024)
        raise HTTPException(413, f"PDF file must be {limit:g} MB or smaller.")
    filename = getattr(upload, "filename", None) or "resource.pdf"
    content_type = (getattr(upload, "content_type", None) or "").lower()
    if content_type and content_type not in {
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
    }:
        raise HTTPException(422, "Only PDF files are supported for note uploads.")
    if filename and "." in filename and not filename.lower().endswith(".pdf"):
        raise HTTPException(422, "Uploaded document must have a .pdf file extension.")
    detected_pages = await run_in_threadpool(inspect_pdf_bytes, content)
    key = f"resource_pdf/{owner_id}_{uuid4().hex}.pdf"
    await storage.put(key, content)
    return key, sanitize_pdf_filename(filename), len(content), detected_pages


async def delete_resource_pdf(
    storage: FileStorage, key: str | None, *, owner_id: int | None = None
) -> None:
    prefix = f"{owner_id}_" if owner_id is not None else ""
    pattern = rf"{re.escape('resource_pdf/' + prefix)}[0-9a-f]{{32}}\.pdf"
    if not key or not re.fullmatch(pattern, key):
        return
    try:
        await storage.delete(key)
    except Exception:
        logger.exception("Could not clean up a stored PDF")
