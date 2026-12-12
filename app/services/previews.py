from __future__ import annotations

import io
import json
import secrets

from PIL import Image, ImageDraw, ImageOps
from starlette.concurrency import run_in_threadpool

from app.services.storage import FileStorage

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - optional fallback in minimal environments
    fitz = None


def _render_pdf_thumbnail_png(pdf_bytes: bytes) -> bytes | None:
    if fitz is None or not pdf_bytes:
        return None
    try:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            if len(doc) == 0:
                return None
            page = doc[0]
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            page_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception:
        return None

    width, height = 640, 400
    # Crop from top-center so the document title & opening content are clearly visible.
    fitted = ImageOps.fit(page_img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.0))
    draw = ImageDraw.Draw(fitted)
    draw.rectangle([(0, 0), (width, 6)], fill="#84CC16")
    buf = io.BytesIO()
    fitted.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _render_pdf_preview_pages_png(pdf_bytes: bytes, *, preview_count: int) -> list[bytes] | None:
    if fitz is None or not pdf_bytes:
        return None
    rendered: list[bytes] = []
    try:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            total = len(doc)
            if total == 0:
                return None
            for idx in range(min(preview_count, total)):
                page = doc[idx]
                pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                base = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("RGBA")

                # Composite subtle semi-transparent watermark overlay
                overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
                odraw = ImageDraw.Draw(overlay)
                w, h = base.size
                band_y1 = int(h * 0.44)
                band_y2 = int(h * 0.54)
                odraw.rectangle([(0, band_y1), (w, band_y2)], fill=(11, 27, 61, 28))
                odraw.text(
                    (max(24, w // 2 - 110), (band_y1 + band_y2) // 2 - 6),
                    f"NOTOLOOP PREVIEW • PAGE {idx + 1} OF {total}",
                    fill=(11, 27, 61, 145),
                )
                watermarked = Image.alpha_composite(base, overlay).convert("RGB")
                buf = io.BytesIO()
                watermarked.save(buf, format="PNG", optimize=True)
                rendered.append(buf.getvalue())
    except Exception:
        return None
    return rendered or None


def _render_thumbnail_png(
    *,
    title: str,
    course_code: str | None,
    doc_type: str,
    page_count: int | None,
) -> bytes:
    width, height = 640, 400
    img = Image.new("RGB", (width, height), "#003366")
    draw = ImageDraw.Draw(img)

    # Top lime accent bar and clean white content card
    draw.rectangle([(0, 0), (width, 14)], fill="#84CC16")
    draw.rounded_rectangle([(32, 36), (width - 32, height - 36)], radius=18, fill="#FFFFFF")
    draw.rounded_rectangle([(56, 62), (210, 96)], radius=10, fill="#ECFCCB")
    draw.text((70, 72), (doc_type or "NOTES").upper()[:18], fill="#3F6212")

    if course_code:
        draw.text((226, 72), course_code.upper()[:20], fill="#003366")

    # Title lines (wrapped simply)
    words = title.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= 34:
            current = candidate
        else:
            lines.append(current)
            current = word
        if len(lines) >= 3:
            break
    if current and len(lines) < 3:
        lines.append(current)

    y = 128
    for line in lines:
        draw.text((56, y), line, fill="#0F172A")
        y += 30

    pages_label = f"{page_count} Pages • PDF" if page_count else "PDF Study Resource"
    draw.line([(56, height - 102), (width - 56, height - 102)], fill="#E2E8F0", width=2)
    draw.text((56, height - 80), pages_label, fill="#475569")
    draw.text((width - 170, height - 80), "NotoLoop", fill="#003366")

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _render_preview_page_png(
    *,
    title: str,
    course_code: str | None,
    page_number: int,
    total_pages: int | None,
) -> bytes:
    width, height = 720, 960
    img = Image.new("RGB", (width, height), "#F8FAFC")
    draw = ImageDraw.Draw(img)

    draw.rectangle([(24, 24), (width - 24, height - 24)], fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw.rectangle([(24, 24), (width - 24, 84)], fill="#003366")
    header = f"{course_code + ' • ' if course_code else ''}{title[:42]}"
    draw.text((48, 46), header, fill="#FFFFFF")

    # Simulated structured note layout lines
    y = 124
    for block in range(8):
        bar_w = 520 if block % 3 != 0 else 360
        draw.rounded_rectangle([(56, y), (56 + bar_w, y + 16)], radius=6, fill="#E2E8F0")
        draw.rounded_rectangle([(56, y + 26), (56 + bar_w - 80, y + 38)], radius=5, fill="#F1F5F9")
        y += 88

    # Diagonal-style repeated watermark band
    draw.rectangle([(60, 420), (width - 60, 500)], fill="#F1F5F9", outline="#84CC16", width=2)
    draw.text((190, 452), "NOTOLOOP PREVIEW • VERIFIED SAMPLE", fill="#64748B")

    footer = f"Preview Page {page_number}" + (f" of {total_pages}" if total_pages else "")
    draw.text((48, height - 56), footer, fill="#475569")

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


async def generate_resource_previews(
    storage: FileStorage,
    *,
    owner_id: int,
    title: str,
    course_code: str | None,
    doc_type: str,
    page_count: int | None,
    pdf_bytes: bytes | None = None,
    preview_count: int = 2,
) -> tuple[str, list[str]]:
    """Generate and store PNG cover thumbnail and watermarked preview pages for a resource."""
    thumb_bytes = (
        await run_in_threadpool(_render_pdf_thumbnail_png, pdf_bytes)
        if pdf_bytes
        else None
    )
    if thumb_bytes is None:
        thumb_bytes = await run_in_threadpool(
            _render_thumbnail_png,
            title=title,
            course_code=course_code,
            doc_type=doc_type,
            page_count=page_count,
        )
    thumb_key = f"resource_thumbnail/{owner_id}_{secrets.token_hex(16)}.png"
    await storage.put(thumb_key, thumb_bytes)

    rendered_pages = (
        await run_in_threadpool(
            _render_pdf_preview_pages_png, pdf_bytes, preview_count=preview_count
        )
        if pdf_bytes
        else None
    )
    preview_keys: list[str] = []
    if rendered_pages:
        for page_bytes in rendered_pages:
            preview_key = f"resource_preview/{owner_id}_{secrets.token_hex(16)}.png"
            await storage.put(preview_key, page_bytes)
            preview_keys.append(preview_key)
    else:
        pages_to_render = min(preview_count, page_count or preview_count)
        for page_num in range(1, max(1, pages_to_render) + 1):
            page_bytes = await run_in_threadpool(
                _render_preview_page_png,
                title=title,
                course_code=course_code,
                page_number=page_num,
                total_pages=page_count,
            )
            preview_key = f"resource_preview/{owner_id}_{secrets.token_hex(16)}.png"
            await storage.put(preview_key, page_bytes)
            preview_keys.append(preview_key)

    return thumb_key, preview_keys


def encode_preview_pages(keys: list[str]) -> str | None:
    return json.dumps(keys) if keys else None
