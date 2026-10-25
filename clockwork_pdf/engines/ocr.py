"""Offline OCR helpers and engine operations.

OCR runs locally through PyMuPDF's embedded Tesseract engine. Language data
ships with Clockwork; callers can select another installed tessdata folder.
"""

from __future__ import annotations

import re
import os
import math
from pathlib import Path
from typing import Any, Callable

from ._common import output_slot


DEFAULT_LANGUAGE = "chi_tra+eng"
MAX_OCR_PIXELS = 30_000_000

_OCR_OPTIONS = [
    {
        "key": "ocr_language",
        "label": "OCR languages",
        "type": "text",
        "default": DEFAULT_LANGUAGE,
        "help": "Local Tesseract language codes joined with +, such as chi_tra+eng.",
    },
]
_IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"]
_SUPPORTED_INPUTS = [".pdf", *_IMAGE_EXTENSIONS]

OPERATIONS = {
    "ocr_searchable_pdf": {
        "label": "Make searchable PDF",
        "extensions": _SUPPORTED_INPUTS,
        "options": _OCR_OPTIONS,
    },
    "ocr_text": {
        "label": "Extract OCR text",
        "extensions": _SUPPORTED_INPUTS,
        "options": _OCR_OPTIONS,
    },
}


def _fitz() -> Any:
    try:
        import fitz
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise RuntimeError("OCR requires the local PyMuPDF package (fitz).") from exc
    return fitz


def _configured_tessdata() -> Path:
    configured = os.environ.get("CLOCKWORK_TESSDATA") or os.environ.get("TESSDATA_PREFIX")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_dir():
            raise RuntimeError(
                f"Configured Tesseract data directory does not exist: {path}. "
                "Set CLOCKWORK_TESSDATA or TESSDATA_PREFIX to the folder containing .traineddata files."
            )
        return path.resolve()

    bundled = Path(__file__).resolve().parents[1] / "resources" / "tessdata"
    if bundled.is_dir():
        return bundled
    raise RuntimeError(
        "OCR language data is missing. Clockwork normally includes chi_tra and eng; "
        "set CLOCKWORK_TESSDATA or TESSDATA_PREFIX to a local tessdata folder."
    )


def _installed_languages(tessdata: Path) -> set[str]:
    return {
        data_file.stem
        for data_file in tessdata.glob("*.traineddata")
        if data_file.is_file() and data_file.stat().st_size > 0
    }


def _effective_ocr_dpi(page: Any, requested_dpi: int, max_pixels: int = MAX_OCR_PIXELS) -> int:
    """Bound MuPDF's OCR raster dimensions before it allocates a pixmap."""
    width = float(page.rect.width)
    height = float(page.rect.height)
    if width <= 0 or height <= 0 or requested_dpi <= 0:
        raise ValueError("OCR page dimensions and DPI must be positive.")
    pixel_area_at_72dpi = (width / 72.0) * (height / 72.0)
    if pixel_area_at_72dpi > max_pixels:
        raise RuntimeError(
            f"PDF page is too large for local OCR (over {max_pixels:,} pixels even at 72 DPI). "
            "Split or resize the source page, then retry."
        )
    maximum_dpi = int(math.floor(72.0 * math.sqrt(max_pixels / (width * height))))
    effective_dpi = min(int(requested_dpi), maximum_dpi)
    if effective_dpi <= 0:
        raise RuntimeError("PDF page is too large to OCR safely at the current render-size limit.")
    return effective_dpi


def get_ocr_capabilities(language: str = DEFAULT_LANGUAGE) -> dict[str, Any]:
    """Return a non-raising local Tesseract status object for UI and setup flows.

    ``CLOCKWORK_TESSDATA`` (or ``TESSDATA_PREFIX``) selects another data folder.
    PyMuPDF supplies the local OCR engine; no Tesseract executable is required.
    """
    try:
        _fitz()
        tessdata = _configured_tessdata()
        installed = _installed_languages(tessdata)
        requested = [part for part in str(language or DEFAULT_LANGUAGE).split("+") if part]
        missing = [part for part in requested if part not in installed]
        return {
            "available": not missing,
            "executable": "PyMuPDF embedded Tesseract engine",
            "tessdata": str(tessdata),
            "installed_languages": sorted(installed),
            "requested_languages": requested,
            "missing_languages": missing,
            "message": "" if not missing else f"Missing Tesseract language data: {', '.join(missing)}",
            "external_executable_required": False,
        }
    except Exception as exc:
        return {
            "available": False,
            "executable": None,
            "tessdata": None,
            "installed_languages": [],
            "requested_languages": [part for part in str(language or DEFAULT_LANGUAGE).split("+") if part],
            "missing_languages": [],
            "message": str(exc),
            "external_executable_required": False,
        }


def ensure_ocr_available(language: str = DEFAULT_LANGUAGE) -> str:
    """Check local OCR support and every requested language before starting."""
    language = str(language or DEFAULT_LANGUAGE).strip()
    if not re.fullmatch(r"[A-Za-z0-9_+-]+", language):
        raise ValueError("OCR language must contain Tesseract language codes joined with '+'.")

    tessdata = _configured_tessdata()
    installed = _installed_languages(tessdata)
    requested = [part for part in language.split("+") if part]
    missing = [part for part in requested if part not in installed]
    if missing:
        missing_text = ", ".join(missing)
        raise RuntimeError(
            f"OCR language data is missing: {missing_text}. Add the matching .traineddata files to "
            "the selected local tessdata folder (the default needs chi_tra and eng), then retry."
        )
    return language


_MIN_CJK_CHARS = 3
_MIN_CJK_RATIO = 0.02  # Latin-page noise measured near 0.2%; bilingual pages stay above this


def _is_chinese_page(text: str) -> bool:
    """Tell real Chinese text from the stray CJK glyphs chi_tra invents on Latin pages."""
    visible = len(re.sub(r"\s", "", text))
    cjk = len(re.findall(r"[㐀-鿿]", text))
    return cjk >= _MIN_CJK_CHARS and cjk >= visible * _MIN_CJK_RATIO


def _get_textpage_ocr(page: Any, language: str = DEFAULT_LANGUAGE, dpi: int = 300) -> Any:
    """Run Tesseract for a single page, reporting dependency failures clearly."""
    language = str(language or DEFAULT_LANGUAGE).strip()
    if not re.fullmatch(r"[A-Za-z0-9_+-]+", language):
        raise ValueError("OCR language must contain Tesseract language codes joined with '+'.")
    tessdata = _configured_tessdata()
    installed = _installed_languages(tessdata)
    requested = [part for part in language.split("+") if part]
    missing = [part for part in requested if part not in installed]
    if missing:
        raise RuntimeError(
            f"OCR language data is missing: {', '.join(missing)}. Add the matching .traineddata files to "
            "the selected local tessdata folder (the default needs chi_tra and eng), then retry."
        )
    try:
        if set(requested) == {"chi_tra", "eng"} and len(requested) == 2:
            # Tesseract's combined classifier can misread a Chinese line as Latin
            # gibberish. Prefer the Traditional Chinese model when it actually
            # recognizes CJK characters; otherwise use the English model for
            # Latin-only pages. Both models are local and included in Clockwork.
            chinese_page = page.get_textpage_ocr(
                language="chi_tra",
                dpi=_effective_ocr_dpi(page, max(int(dpi), 400)),
                full=True,
                tessdata=str(tessdata),
            )
            chinese_text = page.get_text("text", textpage=chinese_page).strip()
            if _is_chinese_page(chinese_text):
                return chinese_page
            return page.get_textpage_ocr(
                language="eng",
                dpi=_effective_ocr_dpi(page, int(dpi)),
                full=True,
                tessdata=str(tessdata),
            )
        return page.get_textpage_ocr(
            language=language,
            dpi=_effective_ocr_dpi(page, int(dpi)),
            full=True,
            tessdata=str(tessdata),
        )
    except Exception as exc:
        raise RuntimeError(
            f"Tesseract could not OCR this page with language data '{language}': {exc}"
        ) from exc


def ocr_page_text(page: Any, language: str = DEFAULT_LANGUAGE, dpi: int = 300) -> str:
    """Return OCR text for one PDF page using local Tesseract."""
    textpage = _get_textpage_ocr(page, language, dpi)
    try:
        return page.get_text("text", textpage=textpage, sort=True).strip()
    except TypeError:  # Older PyMuPDF lacks ``sort`` with an explicit TextPage.
        return page.get_text("text", textpage=textpage).strip()


def run(
    operation: str,
    inputs: list[str],
    output_dir: str,
    options: dict,
    progress: Callable[[int, str], None] | None = None,
) -> list[str]:
    """Run an OCR operation over PDFs and return the created file paths."""
    if operation not in OPERATIONS:
        raise ValueError(f"Unsupported OCR operation: {operation}")
    if not inputs:
        raise ValueError("Choose at least one PDF file.")

    fitz = _fitz()
    options = options or {}
    language = str(options.get("ocr_language", DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE).strip()
    if not re.fullmatch(r"[A-Za-z0-9_+-]+", language):
        raise ValueError("OCR language must contain Tesseract language codes joined with '+'.")
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    output_paths: list[str] = []

    try:
        for file_index, input_name in enumerate(inputs):
            source = Path(input_name)
            if source.suffix.lower() not in _SUPPORTED_INPUTS:
                raise ValueError(f"OCR accepts PDF and common image files only: {source.name}")
            if not source.is_file():
                raise FileNotFoundError(f"Input file does not exist: {source}")
            try:
                document = _open_pdf_or_image(fitz, source)
            except Exception as exc:
                raise RuntimeError(f"Could not open PDF '{source.name}': {exc}") from exc
            if document.needs_pass:
                document.close()
                raise RuntimeError(f"PDF is encrypted and cannot be OCRed without a password: {source.name}")

            output_name = f"{source.stem}_searchable.pdf" if operation == "ocr_searchable_pdf" else f"{source.stem}_ocr.txt"
            try:
                with output_slot(destination, output_name) as (temp_path, final_path):
                    if operation == "ocr_text":
                        chunks: list[str] = []
                        total_pages = max(1, len(document))
                        for page_index, page in enumerate(document):
                            native = page.get_text("text", sort=True).strip()
                            text = native or ocr_page_text(page, language)
                            chunks.append(f"--- Page {page_index + 1} ---\n{text}" if text else f"--- Page {page_index + 1}: no text recognized ---")
                            if progress:
                                done = (file_index + (page_index + 1) / total_pages) / len(inputs)
                                progress(min(99, int(done * 100)), f"Reading page {page_index + 1} of {source.name}")
                        temp_path.write_text("\n\n".join(chunks) + "\n", encoding="utf-8")
                    else:
                        # Add an invisible, searchable OCR layer to pages without native text.
                        # The original page artwork stays intact in the saved PDF.
                        for page_index, page in enumerate(document):
                            if page.get_text("text").strip():
                                if progress:
                                    done = (file_index + (page_index + 1) / max(1, len(document))) / len(inputs)
                                    progress(min(99, int(done * 100)), f"Keeping text on page {page_index + 1} of {source.name}")
                                continue
                            textpage = _get_textpage_ocr(page, language)
                            data = page.get_text("dict", textpage=textpage, sort=True)
                            lines = _text_lines(data)
                            text = "\n".join(value for _, value, _ in lines).strip()
                            if text:
                                _insert_invisible_text(page, lines)
                            elif _page_has_visual_content(page):
                                raise RuntimeError(
                                    f"No text was recognized on page {page_index + 1} of '{source.name}'. "
                                    "The original was not changed; check the scan quality or language data."
                                )
                            if progress:
                                done = (file_index + (page_index + 1) / max(1, len(document))) / len(inputs)
                                progress(min(99, int(done * 100)), f"OCR page {page_index + 1} of {source.name}")
                        document.save(temp_path, garbage=4, deflate=True)
                    if temp_path.stat().st_size == 0:
                        raise RuntimeError(f"OCR did not produce a usable output for '{source.name}'.")
            finally:
                document.close()

            output_paths.append(str(final_path))
            if progress:
                progress(int((file_index + 1) / len(inputs) * 100), f"Finished {source.name}")
    except Exception:
        # A failed batch must not leave a partial set of outputs behind.
        for finished in output_paths:
            Path(finished).unlink(missing_ok=True)
        raise
    return output_paths


def _open_pdf_or_image(fitz: Any, source: Path) -> Any:
    """Open a PDF or convert an image document to an in-memory PDF."""
    if source.suffix.lower() == ".pdf":
        return fitz.open(source)
    image_document = fitz.open(source)
    try:
        pdf_bytes = image_document.convert_to_pdf()
    finally:
        image_document.close()
    return fitz.open("pdf", pdf_bytes)


def _text_lines(data: dict[str, Any]) -> list[tuple[tuple[float, float, float, float], str, float]]:
    result: list[tuple[tuple[float, float, float, float], str, float]] = []
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            value = "".join(span.get("text", "") for span in spans).strip()
            if not value:
                continue
            bbox = tuple(float(v) for v in line.get("bbox", (0, 0, 0, 0)))
            size = max((float(span.get("size", 10)) for span in spans), default=10.0)
            result.append((bbox, value, size))
    return result


def _insert_invisible_text(page: Any, lines: list[tuple[tuple[float, float, float, float], str, float]]) -> None:
    for (x0, y0, x1, y1), text, size in lines:
        # MuPDF's built-in Traditional Chinese font handles CJK without a system font.
        has_cjk = any("\u3400" <= ch <= "\u9fff" for ch in text)
        font = "china-t" if has_cjk else "helv"
        baseline = max(y0 + size, y1 - max(1.0, size * 0.15))
        try:
            page.insert_text(
                (x0, baseline),
                text,
                fontname=font,
                fontsize=max(1.0, min(size, 96.0)),
                render_mode=3,
                overlay=True,
            )
        except Exception as exc:
            raise RuntimeError(f"Could not add searchable OCR text to the PDF: {exc}") from exc


def _page_has_visual_content(page: Any) -> bool:
    try:
        if page.get_images(full=True) or page.get_drawings():
            return True
        return bool(page.get_contents())
    except Exception:
        return True
