"""Local PDF operations backed by PyMuPDF.

The engine keeps content as PDF objects whenever an operation permits it. In
particular, compression never rasterizes pages, so searchable text and vector
artwork remain intact.
"""

from __future__ import annotations

from contextlib import contextmanager
import difflib
from io import BytesIO
import math
import os
from pathlib import Path
import tempfile
from typing import Callable, Iterator

import fitz
from PIL import Image, ImageOps


Progress = Callable[[int, str], None] | None

OPERATIONS = {
    "pdf_merge": "Merge PDFs",
    "pdf_split": "Split PDF",
    "pdf_extract_pages": "Extract PDF pages",
    "pdf_sort_pages": "Reorder PDF pages",
    "pdf_delete_pages": "Delete PDF pages",
    "pdf_rotate": "Rotate PDF pages",
    "pdf_crop": "Crop PDF pages",
    "pdf_export_images": "Export PDF pages as images",
    "pdf_compress": "Compress PDF",
    "pdf_watermark": "Add PDF watermark",
    "pdf_page_numbers": "Add PDF page numbers",
    "pdf_encrypt": "Encrypt PDF",
    "pdf_decrypt": "Decrypt PDF",
    "pdf_redact": "Redact PDF content",
    "pdf_compare": "Compare PDFs",
    "pdf_repair": "Repair PDF",
    "pdf_to_markdown": "Convert PDF to Markdown",
    "pdf_stamp_image": "Add image or signature to PDF",
}


def _notify(progress: Progress, percent: int, message: str) -> None:
    if progress is not None:
        progress(max(0, min(100, int(percent))), message)


def _prepare_dir(output_dir: str) -> Path:
    if not output_dir:
        raise ValueError("An output folder is required.")
    folder = Path(output_dir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise NotADirectoryError(f"Output folder is not a directory: {folder}")
    return folder.resolve()


def _safe_filename(filename: str) -> str:
    """Accept a leaf filename only; never let options escape the output folder."""
    candidate = Path(filename)
    if candidate.name != filename or "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        raise ValueError("Output names must be a simple file name.")
    return filename


@contextmanager
def _output_slot(output_dir: Path, filename: str) -> Iterator[tuple[Path, Path]]:
    """Reserve a unique final name and atomically publish a completed file."""
    filename = _safe_filename(filename)
    desired = output_dir / filename
    stem, suffix = desired.stem, desired.suffix
    index = 1
    while True:
        candidate = desired if index == 1 else output_dir / f"{stem} ({index}){suffix}"
        try:
            descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            final_path = candidate
            break
        except FileExistsError:
            index += 1

    try:
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".clockwork-", suffix=suffix or ".tmp", dir=output_dir
        )
    except Exception:
        final_path.unlink(missing_ok=True)
        raise
    os.close(descriptor)
    temp_path = Path(temp_name)
    committed = False
    try:
        yield temp_path, final_path
        if not temp_path.is_file():
            raise RuntimeError("The PDF operation did not create its output file.")
        os.replace(temp_path, final_path)
        committed = True
    finally:
        temp_path.unlink(missing_ok=True)
        if not committed:
            final_path.unlink(missing_ok=True)


def _output_name(options: dict, default: str) -> str:
    name = options.get("output_name")
    if name is None:
        return default
    name = str(name).strip()
    if not name:
        raise ValueError("Output name cannot be empty.")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return _safe_filename(name)


def _input_paths(inputs: list[str], *, minimum: int = 1, maximum: int | None = None) -> list[Path]:
    if len(inputs) < minimum or (maximum is not None and len(inputs) > maximum):
        if maximum == minimum:
            expected = f"exactly {minimum}"
        elif maximum is None:
            expected = f"at least {minimum}"
        else:
            expected = f"between {minimum} and {maximum}"
        raise ValueError(f"This operation requires {expected} input file(s).")
    paths = [Path(p).expanduser() for p in inputs]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Input file not found: {path}")
        if path.suffix.lower() != ".pdf":
            raise ValueError(f"Expected a PDF file: {path}")
    return paths


def _open_pdf(path: Path, options: dict) -> fitz.Document:
    try:
        document = fitz.open(path)
    except Exception as exc:
        raise ValueError(f"Could not open PDF '{path.name}': {exc}") from exc
    if document.needs_pass:
        password = options.get("password") or options.get("input_password")
        if not isinstance(password, str) or not password:
            document.close()
            raise ValueError(f"PDF '{path.name}' is password protected; provide its password.")
        if not document.authenticate(password):
            document.close()
            raise ValueError(f"The password for '{path.name}' is incorrect.")
    return document


@contextmanager
def _opened_pdf(path: Path, options: dict) -> Iterator[fitz.Document]:
    """Yield an authenticated document without invoking PyMuPDF __enter__.

    PyMuPDF's Document context manager resets authenticated state on encrypted
    sources, so an explicit close is required after password authentication.
    """
    document = _open_pdf(path, options)
    try:
        yield document
    finally:
        document.close()


def _save_pdf(document: fitz.Document, output_dir: Path, name: str, **kwargs) -> str:
    with _output_slot(output_dir, name) as (temp_path, final_path):
        document.save(str(temp_path), **kwargs)
    return str(final_path.resolve())


def _pages(value, count: int, *, default_all: bool = False, field: str = "pages") -> list[int]:
    if value is None or value == []:
        if default_all:
            if count < 1:
                raise ValueError("The PDF contains no pages.")
            return list(range(count))
        raise ValueError(f"Select one or more {field}.")
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"'{field}' must be a list of 1-based page numbers.")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError(f"'{field}' must contain whole page numbers.")
        if item < 1 or item > count:
            raise ValueError(f"Page {item} is outside the valid range 1-{count}.")
        result.append(item - 1)
    if len(set(result)) != len(result):
        raise ValueError(f"'{field}' cannot contain duplicate page numbers.")
    return result


def _open_destination() -> fitz.Document:
    return fitz.open()


def _copy_pages(destination: fitz.Document, source: fitz.Document, pages: list[int]) -> None:
    for page_number in pages:
        destination.insert_pdf(source, from_page=page_number, to_page=page_number)


def _merge(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _input_paths(inputs, minimum=2)
    output = _open_destination()
    try:
        for index, path in enumerate(paths):
            with _opened_pdf(path, options) as source:
                if source.page_count == 0:
                    raise ValueError(f"PDF '{path.name}' has no pages.")
                output.insert_pdf(source)
            _notify(progress, round((index + 1) * 85 / len(paths)), f"Added {path.name}")
        if output.page_count == 0:
            raise ValueError("The selected PDFs contain no pages.")
        result = _save_pdf(output, output_dir, _output_name(options, "merged.pdf"), garbage=3, deflate=True)
    finally:
        output.close()
    return [result]


def _split(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    mode = options.get("mode", "pages")
    if mode not in {"pages", "chunks"}:
        raise ValueError("Split mode must be 'pages' or 'chunks'.")
    source = _open_pdf(path, options)
    outputs: list[str] = []
    try:
        page_count = source.page_count
        if page_count < 1:
            raise ValueError("The PDF has no pages to split.")
        if mode == "pages":
            chunk_size = 1
        else:
            chunk_size = options.get("pages_per_file")
            if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
                raise ValueError("'pages_per_file' must be a positive whole number for chunk splitting.")
        chunks = [list(range(start, min(start + chunk_size, page_count))) for start in range(0, page_count, chunk_size)]
        for chunk_index, page_indexes in enumerate(chunks, start=1):
            result = _open_destination()
            try:
                _copy_pages(result, source, page_indexes)
                first, last = page_indexes[0] + 1, page_indexes[-1] + 1
                if mode == "pages":
                    name = f"{path.stem}_page_{first:03d}.pdf"
                else:
                    name = f"{path.stem}_pages_{first:03d}-{last:03d}.pdf"
                outputs.append(_save_pdf(result, output_dir, name, garbage=3, deflate=True))
            finally:
                result.close()
            _notify(progress, round(chunk_index * 90 / len(chunks)), f"Saved split {chunk_index} of {len(chunks)}")
    except Exception:
        for output_path in outputs:
            Path(output_path).unlink(missing_ok=True)
        raise
    finally:
        source.close()
    return outputs


def _extract_pages(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    with _opened_pdf(path, options) as source:
        pages = _pages(options.get("pages"), source.page_count)
        result = _open_destination()
        try:
            _copy_pages(result, source, pages)
            nums = "-".join(str(page + 1) for page in pages[:4])
            if len(pages) > 4:
                nums += "_etc"
            name = f"{path.stem}_pages_{nums}.pdf"
            saved = _save_pdf(result, output_dir, name, garbage=3, deflate=True)
        finally:
            result.close()
    _notify(progress, 100, "Extracted selected pages")
    return [saved]


def _sort_pages(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    with _opened_pdf(path, options) as source:
        order = _pages(options.get("order"), source.page_count, field="order")
        if len(order) != source.page_count or sorted(order) != list(range(source.page_count)):
            raise ValueError("Page order must include every page exactly once.")
        result = _open_destination()
        try:
            _copy_pages(result, source, order)
            saved = _save_pdf(result, output_dir, f"{path.stem}_reordered.pdf", garbage=3, deflate=True)
        finally:
            result.close()
    _notify(progress, 100, "Reordered all pages")
    return [saved]


def _delete_pages(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    with _opened_pdf(path, options) as document:
        page_indexes = _pages(options.get("pages"), document.page_count)
        if len(page_indexes) >= document.page_count:
            raise ValueError("At least one page must remain in the PDF.")
        for index, page_index in enumerate(sorted(page_indexes, reverse=True), start=1):
            document.delete_page(page_index)
            _notify(progress, round(index * 80 / len(page_indexes)), f"Deleted selected page {index}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_pages_deleted.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _rotate(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    angle = options.get("angle")
    if isinstance(angle, bool) or not isinstance(angle, int) or angle not in {90, 180, 270}:
        raise ValueError("Rotation angle must be 90, 180, or 270 degrees.")
    with _opened_pdf(path, options) as document:
        page_indexes = _pages(options.get("pages"), document.page_count, default_all=True)
        for index, page_index in enumerate(page_indexes):
            page = document.load_page(page_index)
            page.set_rotation((page.rotation + angle) % 360)
            _notify(progress, round((index + 1) * 85 / len(page_indexes)), f"Rotated page {page_index + 1}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_rotated.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _crop(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    margins = options.get("margins", {})
    if not isinstance(margins, dict):
        raise ValueError("'margins' must be an object with left, top, right, and bottom values in points.")
    values = {}
    for side in ("left", "top", "right", "bottom"):
        value = margins.get(side, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"The {side} crop margin must be a non-negative number of points.")
        values[side] = float(value)
    with _opened_pdf(path, options) as document:
        page_indexes = _pages(options.get("pages"), document.page_count, default_all=True)
        for index, page_index in enumerate(page_indexes):
            page = document.load_page(page_index)
            original = page.cropbox
            crop = fitz.Rect(
                original.x0 + values["left"],
                original.y0 + values["top"],
                original.x1 - values["right"],
                original.y1 - values["bottom"],
            )
            if crop.width <= 1 or crop.height <= 1:
                raise ValueError(f"Crop margins leave no usable content on page {page_index + 1}.")
            page.set_cropbox(crop)
            _notify(progress, round((index + 1) * 85 / len(page_indexes)), f"Cropped page {page_index + 1}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_cropped.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _export_images(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    image_format = str(options.get("format", "png")).lower()
    if image_format == "jpeg":
        image_format = "jpg"
    if image_format not in {"png", "jpg"}:
        raise ValueError("Image export format must be 'png' or 'jpg'.")
    dpi = options.get("dpi", 150)
    if isinstance(dpi, bool) or not isinstance(dpi, (int, float)) or not 36 <= dpi <= 600:
        raise ValueError("Image export resolution must be between 36 and 600 DPI.")
    with _opened_pdf(path, options) as document:
        page_indexes = _pages(options.get("pages"), document.page_count, default_all=True)
        outputs: list[str] = []
        try:
            scale = float(dpi) / 72.0
            for index, page_index in enumerate(page_indexes):
                page = document.load_page(page_index)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                name = f"{path.stem}_page_{page_index + 1:03d}.{image_format}"
                with _output_slot(output_dir, name) as (temp_path, final_path):
                    pixmap.save(str(temp_path))
                outputs.append(str(final_path.resolve()))
                _notify(progress, round((index + 1) * 90 / len(page_indexes)), f"Exported page {page_index + 1}")
        except Exception:
            for output_path in outputs:
                Path(output_path).unlink(missing_ok=True)
            raise
    return outputs


def _compress(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    level = str(options.get("level", "balanced")).lower()
    presets = {
        "high": (None, 94),
        "balanced": (2200, 82),
        "strong": (1400, 66),
    }
    if level not in presets:
        raise ValueError("Compression level must be 'high', 'balanced', or 'strong'.")
    with _opened_pdf(path, options) as document:
        original_size = path.stat().st_size
        max_dimension, quality = presets[level]
        image_references: dict[int, tuple[int, tuple]] = {}
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            for image_info in page.get_images(full=True):
                xref = image_info[0]
                if xref > 0 and xref not in image_references:
                    image_references[xref] = (page_index, image_info)

        recompressed = 0
        skipped = 0
        for image_index, (xref, (page_index, image_info)) in enumerate(image_references.items(), start=1):
            # Replacing soft-mask and image-mask resources can detach transparency
            # or alter stencil artwork. Keep those objects exactly as authored.
            soft_mask = image_info[1] if len(image_info) > 1 else 0
            bits_per_component = image_info[4] if len(image_info) > 4 else 0
            colorspace = image_info[5] if len(image_info) > 5 else ""
            try:
                is_mask = document.xref_get_key(xref, "ImageMask")[1].lower() == "true"
            except Exception:
                is_mask = False
            if soft_mask or is_mask or bits_per_component != 8 or colorspace not in {"DeviceRGB", "DeviceGray", "ICCBased", "RGB", "GRAY"}:
                skipped += 1
                continue
            try:
                extracted = document.extract_image(xref)
                source_data = extracted["image"]
                with Image.open(BytesIO(source_data)) as opened:
                    if "A" in opened.getbands() or (opened.mode == "P" and "transparency" in opened.info):
                        skipped += 1
                        continue
                    image = ImageOps.exif_transpose(opened)
                    if image.width * image.height > 120_000_000:
                        skipped += 1
                        continue
                    if image.mode not in {"L", "RGB"}:
                        image = image.convert("L" if image.mode == "1" else "RGB")
                    if max_dimension and max(image.size) > max_dimension:
                        ratio = max_dimension / max(image.size)
                        target = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
                        image = image.resize(target, Image.Resampling.LANCZOS)
                    encoded = BytesIO()
                    image.save(encoded, format="JPEG", quality=quality, optimize=True, progressive=True)
                    compressed_image = encoded.getvalue()
                # Tiny icons and already-optimized photos are left intact when a
                # lossy replacement would make their embedded stream larger.
                if len(compressed_image) >= len(source_data):
                    skipped += 1
                    continue
                document.load_page(page_index).replace_image(xref, stream=compressed_image)
                recompressed += 1
            except Exception:
                # A PDF may contain JBIG2, JPX, unusual color profiles, or broken
                # image references. Leave those resources untouched and continue.
                skipped += 1
            _notify(progress, round(image_index * 70 / max(1, len(image_references))), f"Processed embedded image {image_index} of {len(image_references)}")

        saved = _save_pdf(
            document,
            output_dir,
            f"{path.stem}_compressed_{level}.pdf",
            garbage=4,
            clean=1,
            deflate=True,
            deflate_images=True,
            deflate_fonts=True,
            encryption=fitz.PDF_ENCRYPT_KEEP,
        )
    result_size = Path(saved).stat().st_size
    if result_size < original_size:
        _notify(progress, 100, f"Recompressed {recompressed} embedded image(s); reduced file by {original_size - result_size:,} bytes ({skipped} image(s) preserved)")
    else:
        _notify(progress, 100, f"Recompressed {recompressed} embedded image(s); size changed by {result_size - original_size:+,} bytes ({skipped} image(s) preserved)")
    return [saved]


def _watermark(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    text = str(options.get("text", "")).strip()
    if not text:
        raise ValueError("Watermark text is required.")
    opacity = options.get("opacity", 0.2)
    font_size = options.get("font_size", 48)
    rotation = options.get("rotation", 45)
    if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or not 0 <= opacity <= 1:
        raise ValueError("Watermark opacity must be from 0 to 1.")
    if isinstance(font_size, bool) or not isinstance(font_size, (int, float)) or not 4 <= font_size <= 144:
        raise ValueError("Watermark font size must be between 4 and 144 points.")
    if isinstance(rotation, bool) or not isinstance(rotation, (int, float)) or not math.isfinite(rotation) or abs(rotation) > 360:
        raise ValueError("Watermark rotation must be a number between -360 and 360 degrees.")
    with _opened_pdf(path, options) as document:
        for index in range(document.page_count):
            page = document.load_page(index)
            rect = page.rect
            fontname = "china-t" if any("\u3400" <= char <= "\u9fff" for char in text) else "helv"
            def measure_line(line: str) -> float:
                return fitz.get_text_length(line, fontname=fontname, fontsize=font_size)
            try:
                max_line_width = max(measure_line(line) for line in text.splitlines() or [text])
            except Exception:
                max_line_width = max((len(line) for line in text.splitlines() or [text]), default=0) * float(font_size) * 0.65
            if max_line_width > rect.width - 24:
                raise ValueError(f"Watermark text is too wide for page {index + 1}; shorten it or reduce the font size.")
            if float(rotation) % 90 == 0:
                box = fitz.Rect(rect.x0 + 12, rect.y0 + rect.height * 0.38, rect.x1 - 12, rect.y0 + rect.height * 0.62)
                remaining = page.insert_textbox(box, text, fontname=fontname, fontsize=font_size, color=(0.45, 0.45, 0.45), fill_opacity=float(opacity), align=1, rotate=int(rotation) % 360, overlay=True)
                if remaining < 0:
                    raise ValueError(f"Watermark text does not fit on page {index + 1}; reduce its font size.")
            else:
                center = fitz.Point(rect.x0 + rect.width / 2, rect.y0 + rect.height / 2)
                text_width = max_line_width
                origin = fitz.Point(center.x - min(text_width, rect.width - 24) / 2, center.y)
                page.insert_text(origin, text, fontname=fontname, fontsize=font_size, color=(0.45, 0.45, 0.45), fill_opacity=float(opacity), morph=(center, fitz.Matrix(float(rotation))), overlay=True)
            _notify(progress, round((index + 1) * 85 / max(1, document.page_count)), f"Watermarked page {index + 1}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_watermarked.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _page_numbers(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    position = options.get("position", "bottom-center")
    if position not in {"bottom-center", "bottom-right", "top-right"}:
        raise ValueError("Page number position must be bottom-center, bottom-right, or top-right.")
    start = options.get("start", 1)
    font_size = options.get("font_size", 10)
    if isinstance(start, bool) or not isinstance(start, int) or start < 0:
        raise ValueError("Page numbering start must be a non-negative whole number.")
    if isinstance(font_size, bool) or not isinstance(font_size, (int, float)) or not 4 <= font_size <= 72:
        raise ValueError("Page number font size must be between 4 and 72 points.")
    with _opened_pdf(path, options) as document:
        for index in range(document.page_count):
            page = document.load_page(index)
            rect = page.rect
            label = str(start + index)
            text_width = fitz.get_text_length(label, fontname="helv", fontsize=font_size)
            if position == "bottom-center":
                point = (rect.x0 + (rect.width - text_width) / 2, rect.y1 - 24)
            elif position == "bottom-right":
                point = (rect.x1 - text_width - 24, rect.y1 - 24)
            else:
                point = (rect.x1 - text_width - 24, rect.y0 + 24 + font_size)
            page.insert_text(point, label, fontname="helv", fontsize=font_size, color=(0, 0, 0), overlay=True)
            _notify(progress, round((index + 1) * 85 / max(1, document.page_count)), f"Numbered page {index + 1}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_numbered.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _encrypt(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    user_password = options.get("user_password")
    owner_password = options.get("owner_password") or user_password
    if not isinstance(user_password, str) or not user_password:
        raise ValueError("A non-empty user password is required to encrypt the PDF.")
    if not isinstance(owner_password, str) or not owner_password:
        raise ValueError("Owner password must be a non-empty string.")
    permissions = options.get("permissions", fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_PRINT)
    if isinstance(permissions, bool) or not isinstance(permissions, int) or permissions < 0:
        raise ValueError("PDF permissions must be a non-negative integer.")
    with _opened_pdf(path, options) as document:
        saved = _save_pdf(document, output_dir, f"{path.stem}_encrypted.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user_password, owner_pw=owner_password, permissions=permissions)
    _notify(progress, 100, "Encrypted PDF with AES-256")
    return [saved]


def _decrypt(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    password = options.get("password")
    if not isinstance(password, str) or not password:
        raise ValueError("Enter the PDF password to decrypt it.")
    with _opened_pdf(path, options) as document:
        # Do not query Document.is_encrypted here: with PyMuPDF, querying it
        # after authenticate() can reset the decryption context for some files.
        saved = _save_pdf(document, output_dir, f"{path.stem}_decrypted.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
    _notify(progress, 100, "Saved a decrypted copy")
    return [saved]


def _redact(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    redactions = options.get("redactions")
    if not isinstance(redactions, list) or not redactions:
        raise ValueError("At least one redaction rectangle is required.")
    with _opened_pdf(path, options) as document:
        grouped: dict[int, list[tuple[fitz.Rect, str | None]]] = {}
        for item in redactions:
            if not isinstance(item, dict):
                raise ValueError("Each redaction must include a page number and rectangle.")
            page_number = item.get("page")
            rect_values = item.get("rect")
            if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1 or page_number > document.page_count:
                raise ValueError(f"Redaction page must be between 1 and {document.page_count}.")
            if not isinstance(rect_values, (list, tuple)) or len(rect_values) != 4:
                raise ValueError("Redaction rectangles must be [x0, y0, x1, y1] in PDF points.")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in rect_values):
                raise ValueError("Redaction rectangle coordinates must be numbers.")
            rect = fitz.Rect(*map(float, rect_values))
            page = document.load_page(page_number - 1)
            rect &= page.rect
            if rect.is_empty or rect.width <= 0 or rect.height <= 0:
                raise ValueError(f"Redaction on page {page_number} does not overlap the page.")
            replacement = item.get("replacement_text")
            if replacement is not None and not isinstance(replacement, str):
                raise ValueError("Redaction replacement text must be a string.")
            grouped.setdefault(page_number - 1, []).append((rect, replacement))
        total = len(grouped)
        for index, (page_number, rects) in enumerate(grouped.items(), start=1):
            page = document.load_page(page_number)
            redaction_rects = [rect for rect, _replacement in rects]
            for annotation in list(page.annots() or []):
                if any(annotation.rect.intersects(rect) for rect in redaction_rects):
                    page.delete_annot(annotation)
            for widget in list(page.widgets() or []):
                if any(widget.rect.intersects(rect) for rect in redaction_rects):
                    page.delete_widget(widget)
            for link in page.get_links():
                link_rect = fitz.Rect(link.get("from", (0, 0, 0, 0)))
                if any(link_rect.intersects(rect) for rect in redaction_rects):
                    page.delete_link(link)
            for rect, replacement in rects:
                page.add_redact_annot(rect, text=replacement or None, fill=(0, 0, 0), cross_out=False)
            # Remove underlying text, touched vector art, and touched image pixels.
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=fitz.PDF_REDACT_TEXT_REMOVE)
            _notify(progress, round(index * 85 / total), f"Applied redactions to page {page_number + 1}")
        saved = _save_pdf(document, output_dir, f"{path.stem}_redacted.pdf", garbage=4, clean=1, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _compare(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _input_paths(inputs, minimum=2, maximum=2)
    texts: list[list[str]] = []
    page_counts = []
    for path in paths:
        with _opened_pdf(path, options) as document:
            texts.append([page.get_text("text").splitlines() for page in document])
            page_counts.append(document.page_count)
    max_pages = max(page_counts, default=0)
    report_lines = [f"PDF comparison: {paths[0].name} vs {paths[1].name}", f"Page counts: {page_counts[0]} vs {page_counts[1]}", ""]
    changed = 0
    for page_index in range(max_pages):
        left = texts[0][page_index] if page_index < len(texts[0]) else []
        right = texts[1][page_index] if page_index < len(texts[1]) else []
        if left == right:
            continue
        changed += 1
        report_lines.extend((f"--- Page {page_index + 1} differs ---", *difflib.unified_diff(left, right, fromfile=paths[0].name, tofile=paths[1].name, lineterm=""), ""))
    if changed == 0:
        report_lines.append("Extractable page text matches.")
    else:
        report_lines.append(f"Text differs on {changed} page(s).")
    name = f"{paths[0].stem}_vs_{paths[1].stem}_comparison.txt"
    with _output_slot(output_dir, name) as (temp_path, final_path):
        temp_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    _notify(progress, 100, "Compared extractable page text")
    return [str(final_path.resolve())]


def _repair(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    # MuPDF repairs cross-reference tables while opening when it can; a rewrite
    # rebuilds the xref structure and discards unreachable objects.
    with _opened_pdf(path, options) as document:
        saved = _save_pdf(document, output_dir, f"{path.stem}_repaired.pdf", garbage=4, clean=1, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    _notify(progress, 100, "Rebuilt the PDF cross-reference data where possible")
    return [saved]


def _stamp_image(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    if not isinstance(inputs, list) or len(inputs) != 2:
        raise ValueError("Select exactly one PDF and one image to stamp it.")
    paths = [Path(value).expanduser() for value in inputs]
    pdf_paths = [path for path in paths if path.suffix.lower() == ".pdf"]
    image_paths = [path for path in paths if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"}]
    if len(pdf_paths) != 1 or len(image_paths) != 1 or pdf_paths[0] == image_paths[0]:
        raise ValueError("Select exactly one PDF and one image to stamp it.")
    pdf_path, image_path = pdf_paths[0], image_paths[0]
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    if not image_path.is_file():
        raise FileNotFoundError(f"Stamp image not found: {image_path}")
    try:
        with Image.open(image_path) as opened_image:
            if getattr(opened_image, "n_frames", 1) > 1:
                raise ValueError("Stamp images must contain one frame; animated and multi-page images are not accepted.")
            stamp = ImageOps.exif_transpose(opened_image).copy()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read stamp image '{image_path.name}': {exc}") from exc
    if stamp.width * stamp.height > 120_000_000:
        raise ValueError("Stamp image is too large to place safely.")
    has_alpha = "A" in stamp.getbands() or (stamp.mode == "P" and "transparency" in stamp.info)
    stamp = stamp.convert("RGBA" if has_alpha else "RGB")
    image_stream = BytesIO()
    stamp.save(image_stream, format="PNG" if has_alpha else "JPEG", quality=95, optimize=True)

    keep_aspect = options.get("keep_aspect", True)
    if not isinstance(keep_aspect, bool):
        raise ValueError("'keep_aspect' must be true or false.")
    coordinates = options.get("rect")
    if coordinates is not None:
        if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 4 or any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in coordinates):
            raise ValueError("Stamp rectangle must be [x0, y0, x1, y1] in PDF points.")
        requested_rect = fitz.Rect(*map(float, coordinates))
        if requested_rect.is_empty or requested_rect.width <= 0 or requested_rect.height <= 0:
            raise ValueError("Stamp rectangle must have positive width and height.")

    with _opened_pdf(pdf_path, options) as document:
        page_indexes = _pages(options.get("pages"), document.page_count, default_all=True)
        for index, page_index in enumerate(page_indexes):
            page = document.load_page(page_index)
            if coordinates is None:
                width = min(160.0, page.rect.width - 48)
                height = min(55.0, page.rect.height - 48)
                if width <= 1 or height <= 1:
                    raise ValueError(f"Page {page_index + 1} is too small for the default image stamp.")
                rect = fitz.Rect(page.rect.x1 - width - 24, page.rect.y1 - height - 24, page.rect.x1 - 24, page.rect.y1 - 24)
            else:
                rect = fitz.Rect(requested_rect)
                if not page.rect.contains(rect):
                    raise ValueError(f"Stamp rectangle must fit inside page {page_index + 1}.")
            page.insert_image(rect, stream=image_stream.getvalue(), keep_proportion=keep_aspect, overlay=True)
            _notify(progress, round((index + 1) * 85 / max(1, len(page_indexes))), f"Stamped page {page_index + 1}")
        saved = _save_pdf(document, output_dir, f"{pdf_path.stem}_stamped.pdf", garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    return [saved]


def _to_markdown(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    (path,) = _input_paths(inputs, maximum=1)
    with _opened_pdf(path, options) as document:
        parts = [f"# {path.stem}\n"]
        for index, page in enumerate(document):
            text = page.get_text("text").strip()
            parts.append(f"## Page {index + 1}\n\n{text or '_No extractable text on this page._'}\n")
            _notify(progress, round((index + 1) * 85 / max(1, document.page_count)), f"Extracted page {index + 1}")
    name = f"{path.stem}.md"
    with _output_slot(output_dir, name) as (temp_path, final_path):
        temp_path.write_text("\n".join(parts), encoding="utf-8")
    return [str(final_path.resolve())]


_DISPATCH = {
    "pdf_merge": _merge,
    "pdf_split": _split,
    "pdf_extract_pages": _extract_pages,
    "pdf_sort_pages": _sort_pages,
    "pdf_delete_pages": _delete_pages,
    "pdf_rotate": _rotate,
    "pdf_crop": _crop,
    "pdf_export_images": _export_images,
    "pdf_compress": _compress,
    "pdf_watermark": _watermark,
    "pdf_page_numbers": _page_numbers,
    "pdf_encrypt": _encrypt,
    "pdf_decrypt": _decrypt,
    "pdf_redact": _redact,
    "pdf_compare": _compare,
    "pdf_repair": _repair,
    "pdf_to_markdown": _to_markdown,
    "pdf_stamp_image": _stamp_image,
}


def run(
    operation: str,
    inputs: list[str],
    output_dir: str,
    options: dict,
    progress: Progress = None,
) -> list[str]:
    """Run a PDF operation and return the absolute paths it created."""
    if operation not in _DISPATCH:
        raise ValueError(f"Unsupported PDF operation: {operation}")
    if not isinstance(inputs, list):
        raise ValueError("Inputs must be a list of file paths.")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ValueError("Options must be an object.")
    folder = _prepare_dir(output_dir)
    _notify(progress, 0, OPERATIONS[operation])
    result = _DISPATCH[operation](inputs, folder, options, progress)
    _notify(progress, 100, "Done")
    return result
