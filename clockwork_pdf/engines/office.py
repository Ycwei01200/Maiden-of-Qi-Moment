"""Local Microsoft Office conversion and editable PDF exports.

Microsoft Office conversion uses Office COM on Windows. PDF exports use the
local Python document libraries and are best effort: editable exports retain
text and page sequence, while graphics and precise layout may be omitted.
"""

from __future__ import annotations

import copy
import hashlib
import io
import logging
import os
import platform
import re
import zipfile
from pathlib import Path
from typing import Any, Callable

from ._common import output_slot


OFFICE_EXTENSIONS = [".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"]
OOXML_EXTENSIONS = [".docx", ".xlsx", ".pptx"]
_PDF_EXPORT_OPTIONS = [
    {
        "key": "ocr_scanned_pages",
        "label": "OCR scanned pages",
        "type": "boolean",
        "default": True,
        "help": "Use local Tesseract for pages that contain no extractable text.",
    },
    {
        "key": "ocr_language",
        "label": "OCR languages",
        "type": "text",
        "default": "chi_tra+eng",
        "help": "Local Tesseract language codes joined with +, such as chi_tra+eng.",
    },
]

OPERATIONS = {
    "office_to_pdf": {
        "label": "Office to PDF",
        "extensions": OFFICE_EXTENSIONS,
        "options": [],
    },
    "office_compress": {
        "label": "Repack Office file",
        "extensions": OOXML_EXTENSIONS,
        "options": [
            {
                "key": "compression_preset",
                "label": "Compression quality",
                "type": "choice",
                "default": "balanced",
                "choices": ["high", "balanced", "strong"],
                "help": "Balanced and strong can resize safe JPEG/PNG media. XML, relationships, and transparent images are kept intact.",
            }
        ],
    },
    "pdf_to_docx": {
        "label": "PDF to editable Word document",
        "extensions": [".pdf"],
        "options": _PDF_EXPORT_OPTIONS,
    },
    "pdf_to_pptx": {
        "label": "PDF to editable PowerPoint",
        "extensions": [".pdf"],
        "options": _PDF_EXPORT_OPTIONS,
    },
    "pdf_to_pptx_images": {
        "label": "PDF to image slides (visual fidelity)",
        "extensions": [".pdf"],
        "options": [],
    },
    "pdf_to_xlsx": {
        "label": "PDF to editable Excel workbook",
        "extensions": [".pdf"],
        "options": _PDF_EXPORT_OPTIONS,
    },
}

_PRESET_SETTINGS = {
    "high": {"zip_level": 9, "max_dimension": None, "jpeg_quality": None, "png_colors": None},
    "balanced": {"zip_level": 6, "max_dimension": 2560, "jpeg_quality": 84, "png_colors": 256},
    "strong": {"zip_level": 9, "max_dimension": 1800, "jpeg_quality": 70, "png_colors": 128},
}


def _fitz() -> Any:
    try:
        import fitz
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise RuntimeError("PDF conversion requires the local PyMuPDF package (fitz).") from exc
    return fitz


def _module(name: str, package: str) -> Any:
    try:
        return __import__(name, fromlist=[package])
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise RuntimeError(f"This conversion requires the local {package} package.") from exc


def _notify(progress: Callable[[int, str], None] | None, percent: int, message: str) -> None:
    if progress:
        progress(max(0, min(100, int(percent))), message)


def _validate_inputs(inputs: list[str], output_dir: str) -> tuple[list[Path], Path]:
    if not inputs:
        raise ValueError("Choose at least one input file.")
    sources = [Path(item) for item in inputs]
    for source in sources:
        if not source.is_file():
            raise FileNotFoundError(f"Input file does not exist: {source}")
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    return sources, destination


def run(
    operation: str,
    inputs: list[str],
    output_dir: str,
    options: dict,
    progress: Callable[[int, str], None] | None = None,
) -> list[str]:
    """Run an Office or PDF conversion and return all created file paths."""
    if operation not in OPERATIONS:
        raise ValueError(f"Unsupported Office/PDF operation: {operation}")
    sources, destination = _validate_inputs(inputs, output_dir)
    options = options or {}

    results: list[str] = []
    try:
        for index, source in enumerate(sources):
            _notify(progress, int(index / len(sources) * 100), f"Starting {source.name}")
            results.append(_convert_one(operation, source, destination, options, progress, index, len(sources)))
            _notify(progress, int((index + 1) / len(sources) * 100), f"Finished {source.name}")
    except Exception:
        # A failed batch must not leave a partial set of outputs behind.
        for finished in results:
            Path(finished).unlink(missing_ok=True)
        raise
    return results


def _convert_one(
    operation: str,
    source: Path,
    destination: Path,
    options: dict,
    progress: Callable[[int, str], None] | None,
    index: int,
    count: int,
) -> str:
    suffix = source.suffix.lower()
    if operation == "office_to_pdf":
        if suffix not in OFFICE_EXTENSIONS:
            raise ValueError(f"Office to PDF does not accept {source.suffix or 'this file type'}: {source.name}")
        name = f"{source.stem}.pdf"
    elif operation == "office_compress":
        if suffix not in OOXML_EXTENSIONS:
            raise ValueError("Lossless Office package recompression supports .docx, .xlsx, and .pptx files.")
        name = f"{source.stem}_compressed{suffix}"
    else:
        if suffix != ".pdf":
            raise ValueError(f"{operation} accepts PDF files only: {source.name}")
        extension = {"pdf_to_docx": ".docx", "pdf_to_pptx": ".pptx", "pdf_to_pptx_images": ".pptx", "pdf_to_xlsx": ".xlsx"}[operation]
        name = f"{source.stem}{extension}"

    with output_slot(destination, name) as (temp_path, final_path):
        if operation == "office_to_pdf":
            temp_path.unlink()  # Office COM creates the file itself
            _office_to_pdf(source, temp_path)
        elif operation == "office_compress":
            _compress_office_package(source, temp_path, options.get("compression_preset", "balanced"), progress)
        elif operation == "pdf_to_docx":
            _pdf_to_docx(source, temp_path, options, progress, index, count)
        elif operation == "pdf_to_pptx":
            _pdf_to_pptx_editable(source, temp_path, options, progress, index, count)
        elif operation == "pdf_to_pptx_images":
            _pdf_to_pptx_images(source, temp_path, progress, index, count)
        else:
            _pdf_to_xlsx(source, temp_path, options, progress, index, count)
        if not temp_path.is_file() or temp_path.stat().st_size == 0:
            raise RuntimeError(f"Conversion did not produce a usable output for '{source.name}'.")
    return str(final_path)


def _office_to_pdf(source: Path, output_path: Path) -> None:
    if platform.system() != "Windows":
        raise RuntimeError(
            "Office to PDF requires Microsoft Office on Windows and uses local Office COM automation. "
            "This Linux host cannot run that conversion."
        )
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:  # pragma: no cover - Windows packaging dependent
        raise RuntimeError("Office to PDF requires pywin32 and an installed Microsoft Office application.") from exc

    extension = source.suffix.lower()
    application = None
    document = None
    com_initialized = False
    try:
        pythoncom.CoInitialize()
        com_initialized = True
        if extension in {".doc", ".docx"}:
            application = win32com.client.DispatchEx("Word.Application")
            application.Visible = False
            application.DisplayAlerts = 0
            application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            application.Options.UpdateLinksAtOpen = False
            document = application.Documents.Open(
                FileName=str(source.resolve()),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
                OpenAndRepair=True,
                NoEncodingDialog=True,
            )
            # wdExportFormatPDF = 17
            document.ExportAsFixedFormat(str(output_path), 17)
        elif extension in {".xls", ".xlsx"}:
            application = win32com.client.DispatchEx("Excel.Application")
            application.Visible = False
            application.DisplayAlerts = False
            application.AskToUpdateLinks = False
            application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            document = application.Workbooks.Open(
                Filename=str(source.resolve()),
                UpdateLinks=0,
                ReadOnly=True,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
            )
            # xlTypePDF = 0
            document.ExportAsFixedFormat(0, str(output_path))
        elif extension in {".ppt", ".pptx"}:
            application = win32com.client.DispatchEx("PowerPoint.Application")
            application.DisplayAlerts = 1
            application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            document = application.Presentations.Open(str(source.resolve()), ReadOnly=True, WithWindow=False)
            # ppSaveAsPDF = 32
            document.SaveAs(str(output_path), 32)
        else:  # pragma: no cover - caller validates extension
            raise ValueError(f"Unsupported Office file type: {extension}")
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Microsoft Office could not convert '{source.name}' to PDF. Check that the matching Office "
            f"application is installed and can open the file. Details: {exc}"
        ) from exc
    finally:
        if document is not None:
            try:
                if extension in {".ppt", ".pptx"}:
                    document.Close()
                elif extension in {".doc", ".docx"}:
                    document.Close(False)
                else:
                    document.Close(SaveChanges=False)
            except Exception:
                pass
        if application is not None:
            try:
                application.Quit()
            except Exception:
                pass
        if com_initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _compress_office_package(source: Path, output_path: Path, preset: str, progress: Callable[[int, str], None] | None) -> None:
    if preset not in _PRESET_SETTINGS:
        raise ValueError(f"Unknown compression preset '{preset}'. Choose high, balanced, or strong.")
    if not zipfile.is_zipfile(source):
        raise RuntimeError(
            f"'{source.name}' is not a valid OOXML package. Legacy .doc/.xls/.ppt files are not ZIP containers."
        )

    settings = _PRESET_SETTINGS[preset]
    compression_level = settings["zip_level"]
    temp_path = output_path.with_name(output_path.name + ".tmp")
    temp_path.unlink(missing_ok=True)
    replacements: dict[str, bytes] = {}  # member name -> sha256 of the recompressed payload
    try:
        with zipfile.ZipFile(source, "r") as original:
            bad_member = original.testzip()
            if bad_member is not None:
                raise RuntimeError(f"Office package contains a damaged ZIP member: {bad_member}")
            names_before = original.namelist()
            required_member = {
                ".docx": "word/document.xml",
                ".xlsx": "xl/workbook.xml",
                ".pptx": "ppt/presentation.xml",
            }[source.suffix.lower()]
            if "[Content_Types].xml" not in names_before or required_member not in names_before:
                raise RuntimeError(f"'{source.name}' is a ZIP file but not a valid {source.suffix[1:].upper()} package.")
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=compression_level) as packed:
                packed.comment = original.comment
                for member_index, info in enumerate(original.infolist()):
                    info.compress_type = zipfile.ZIP_DEFLATED
                    payload = original.read(info)
                    if settings["max_dimension"] and _is_office_media(info.filename):
                        optimized = _recompress_office_media(info.filename, payload, settings)
                        if optimized is not None and len(optimized) < len(payload):
                            payload = optimized
                            replacements[info.filename] = hashlib.sha256(optimized).digest()
                    packed.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=compression_level)
                    if progress:
                        percent = int((member_index + 1) / max(1, len(names_before)) * 99)
                        progress(percent, f"Repacking {info.filename}")
        # Validate package content after rewriting so a failed archive is never returned.
        with zipfile.ZipFile(source, "r") as original, zipfile.ZipFile(temp_path, "r") as packed:
            if original.namelist() != packed.namelist():
                raise RuntimeError("Repacked Office package changed its member list.")
            for old_info, new_info in zip(original.infolist(), packed.infolist()):
                written = packed.read(new_info)
                if old_info.filename in replacements:
                    unchanged = hashlib.sha256(written).digest() == replacements[old_info.filename]
                else:
                    unchanged = written == original.read(old_info)
                if old_info.filename != new_info.filename or not unchanged:
                    raise RuntimeError(f"Repacked Office package changed contents in '{old_info.filename}'.")
        os.replace(temp_path, output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)
        raise


def _is_office_media(member_name: str) -> bool:
    lowered = member_name.lower()
    return "/media/" in lowered and lowered.endswith((".jpg", ".jpeg", ".png"))


def _recompress_office_media(member_name: str, payload: bytes, settings: dict[str, Any]) -> bytes | None:
    """Return a smaller, same-format image candidate or None when unsafe/unhelpful."""
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise RuntimeError("Balanced and strong Office compression require the local Pillow package.") from exc

    expected_format = "PNG" if member_name.lower().endswith(".png") else "JPEG"
    try:
        with Image.open(io.BytesIO(payload)) as opened:
            if opened.format != expected_format:
                return None
            if opened.mode in {"RGBA", "LA"} or opened.info.get("transparency") is not None:
                return None
            if opened.mode not in {"RGB", "L", "P"}:
                return None
            image = ImageOps.exif_transpose(opened)
            max_dimension = int(settings["max_dimension"])
            if max(image.size) > max_dimension:
                image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            icc_profile = opened.info.get("icc_profile")
            output = io.BytesIO()
            if expected_format == "JPEG":
                image = image.convert("RGB")
                save_options: dict[str, Any] = {
                    "format": "JPEG",
                    "quality": int(settings["jpeg_quality"]),
                    "optimize": True,
                    "progressive": True,
                    "subsampling": 2,
                }
                if icc_profile:
                    save_options["icc_profile"] = icc_profile
                image.save(output, **save_options)
            else:
                image = image.convert("RGB").quantize(
                    colors=int(settings["png_colors"]),
                    method=Image.Quantize.MEDIANCUT,
                    dither=Image.Dither.NONE,
                )
                save_options = {"format": "PNG", "optimize": True, "compress_level": 9}
                if icc_profile:
                    save_options["icc_profile"] = icc_profile
                image.save(output, **save_options)
            return output.getvalue()
    except Exception:
        # Unrecognized or unusual Office media stays byte-for-byte intact.
        return None


def _open_pdf(source: Path) -> Any:
    fitz = _fitz()
    try:
        document = fitz.open(source)
    except Exception as exc:
        raise RuntimeError(f"Could not open PDF '{source.name}': {exc}") from exc
    # needs_pass is false for owner-only restrictions, which open without a password.
    if document.needs_pass:
        document.close()
        raise RuntimeError(f"PDF is encrypted and cannot be exported without a password: {source.name}")
    if len(document) == 0:
        document.close()
        raise RuntimeError(f"PDF contains no pages: {source.name}")
    return document


def _extract_page(page: Any, options: dict, page_number: int) -> tuple[dict[str, Any], str]:
    data = page.get_text("dict", sort=True)
    text = _dict_text(data)
    if text:
        return data, text
    if not options.get("ocr_scanned_pages", True):
        if _page_has_visual_content(page):
            raise RuntimeError(
                f"Page {page_number} has no extractable text. Enable scanned-page OCR or choose the "
                "image-slide option to preserve its appearance."
            )
        return data, ""

    from . import ocr

    language = options.get("ocr_language", ocr.DEFAULT_LANGUAGE)
    textpage = ocr._get_textpage_ocr(page, language)
    data = page.get_text("dict", textpage=textpage, sort=True)
    # The OCR text is not part of the source PDF. Keep this marker for callers
    # that build a visual background and must not try to redact these spans.
    data["_clockwork_ocr_source"] = True
    text = _dict_text(data)
    if not text and _page_has_visual_content(page):
        raise RuntimeError(
            f"No text was recognized on page {page_number}. Check the scan quality and OCR languages, "
            "or choose the image-slide option to preserve its appearance."
        )
    return data, text


_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _clean_text(value: Any) -> Any:
    """Drop characters that python-docx and openpyxl refuse to write."""
    return _XML_ILLEGAL.sub("", value) if isinstance(value, str) else value


def _dict_text(data: dict[str, Any]) -> str:
    blocks: list[str] = []
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        value = _clean_text("\n".join(
            "".join(span.get("text", "") for span in line.get("spans", []))
            for line in block.get("lines", [])
        )).strip()
        if value:
            blocks.append(value)
    return "\n\n".join(blocks).strip()


def _text_line_records(data: dict[str, Any]) -> list[tuple[tuple[float, float, float, float], str, list[dict[str, Any]]]]:
    records: list[tuple[tuple[float, float, float, float], str, list[dict[str, Any]]]] = []
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = [span for span in line.get("spans", []) if span.get("text", "")]
            text = _clean_text("".join(span.get("text", "") for span in spans)).strip()
            if text:
                bbox = tuple(float(item) for item in line.get("bbox", (0, 0, 0, 0)))
                records.append((bbox, text, spans))
    return records


def _page_has_visual_content(page: Any) -> bool:
    try:
        return bool(page.get_images(full=True) or page.get_drawings() or page.get_contents())
    except Exception:
        return True


def _layout_converter() -> Any:
    """Return pdf2docx's Converter, or None when the package is not installed."""
    try:
        from pdf2docx import Converter
    except ImportError:
        return None
    return Converter


def _needs_ocr(document_pdf: Any) -> bool:
    # Only pictures or outlined shapes can hold text that OCR would recover.
    # A bare content stream is present on nearly every page, blank ones included,
    # so it must not push a text document off the layout converter.
    def scanned(page: Any) -> bool:
        if page.get_text("text").strip():
            return False
        try:
            return bool(page.get_images(full=True) or page.get_drawings())
        except Exception:  # noqa: BLE001 - an unreadable page is safest on the OCR path
            return True

    return any(scanned(page) for page in document_pdf)


def _pdf_to_docx(source: Path, output_path: Path, options: dict, progress: Callable[[int, str], None] | None, file_index: int, file_count: int) -> None:
    # Text PDFs go through pdf2docx, which rebuilds paragraphs, tables, shading
    # and images as real Word structures. Scanned pages have no text for it to
    # rebuild, so any document with one keeps the OCR-based line extraction.
    converter = _layout_converter()
    if converter is not None:
        document_pdf = _open_pdf(source)
        try:
            scanned = _needs_ocr(document_pdf)
        finally:
            document_pdf.close()
        if not scanned:
            _notify(progress, int(file_index / file_count * 100), f"Rebuilding Word layout for {source.name}")
            try:
                _pdf_to_docx_layout(converter, source, output_path, progress, file_index, file_count)
            except Exception as exc:  # noqa: BLE001 - any layout failure falls back to plain extraction
                _notify(progress, int(file_index / file_count * 100), f"Layout rebuild failed ({exc}); using plain text extraction")
            else:
                _notify(progress, int((file_index + 1) / file_count * 100), f"Finished {source.name}")
                return
    _pdf_to_docx_lines(source, output_path, options, progress, file_index, file_count)


class _LayoutProgress(logging.Handler):
    """Turn pdf2docx's per-page log lines into progress updates.

    pdf2docx has no progress callback; it logs "[3/4] Parsing pages" and
    "[4/4] Creating pages", each followed by one "(i/n) Page p" line per page.
    Parsing is the slow half, so it gets the first 80% of this file's share.
    """

    def __init__(self, progress: Callable[[int, str], None] | None, name: str, file_index: int, file_count: int) -> None:
        super().__init__(logging.INFO)
        self.progress, self.name, self.file_index, self.file_count = progress, name, file_index, file_count
        self.phase = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = str(record.msg)
            if "[3/4]" in message:
                self.phase = "parse"
            elif "[4/4]" in message:
                self.phase = "create"
            elif self.phase and message.startswith("(%d/%d)") and len(record.args or ()) >= 2:
                done, total = int(record.args[0]), max(1, int(record.args[1]))
                start, span = (0.0, 0.8) if self.phase == "parse" else (0.8, 0.2)
                share = start + span * done / total
                verb = "Analyzing" if self.phase == "parse" else "Writing"
                _notify(self.progress, int((self.file_index + share) / self.file_count * 100), f"{verb} page {done} of {total} in {self.name}")
        except Exception:  # noqa: BLE001, S110 - progress must never break the conversion
            pass


def _pdf_to_docx_layout(
    converter_type: Any, source: Path, output_path: Path,
    progress: Callable[[int, str], None] | None = None, file_index: int = 0, file_count: int = 1,
) -> None:
    root = logging.getLogger()
    handler = _LayoutProgress(progress, source.name, file_index, file_count)
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(min(previous_level or logging.WARNING, logging.INFO))
    converter = converter_type(str(source))
    try:
        # Borderless "stream" table detection wraps shaded call-out boxes and
        # the text between them into one table, which moved whole sections
        # (headings included) out of reading order. Bordered tables are still
        # detected; the call-out colours are put back by _polish_layout_docx.
        converter.convert(str(output_path), multi_processing=False, parse_stream_table=False)
    finally:
        converter.close()
        root.removeHandler(handler)
        root.setLevel(previous_level)
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("pdf2docx produced no output")
    staged = output_path.with_name(output_path.name + ".polish")
    try:
        _polish_layout_docx(source, output_path, staged)
        os.replace(staged, output_path)
    except Exception:  # the unpolished document is still correct, only plainer
        logging.getLogger(__name__).warning("Could not polish %s", output_path.name, exc_info=True)
        staged.unlink(missing_ok=True)


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _w(tag: str) -> str:
    return _W_NS + tag


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _shaded_boxes(source: Path) -> list[tuple[str, str, int]]:
    """Coloured call-out boxes in reading order: (text inside, fill hex, line count).

    Only boxes tall enough to hold a line of text count; thin rules and table cell
    backgrounds are skipped (cells keep the colour pdf2docx already gives them).
    """
    boxes: list[tuple[str, str, int]] = []
    with _open_pdf(source) as document_pdf:
        for page in document_pdf:
            rects = []
            for drawing in page.get_drawings():
                fill, rect = drawing.get("fill"), drawing.get("rect")
                if not fill or rect is None or min(fill) > 0.985 or rect.height < 12 or rect.width < 120:
                    continue
                rects.append((rect, fill))
            # Keep the outer box when a PDF paints a box and then each of its lines.
            outer = [
                (rect, fill) for rect, fill in rects
                if not any(other != rect and other.contains(rect) and other_fill == fill for other, other_fill in rects)
            ]
            for rect, fill in sorted(outer, key=lambda item: (item[0].y0, item[0].x0)):
                lines = [line for line in page.get_text("text", clip=rect).splitlines() if line.strip()]
                text = _normalized(" ".join(lines))
                if text:
                    colour = "".join(f"{round(channel * 255):02X}" for channel in fill[:3])
                    boxes.append((text, colour, len(lines)))
    return boxes


def _tidy_layout_tables(body: Any) -> None:
    """Make pdf2docx tables open the same in Word as in the PDF.

    pdf2docx writes fractional border sizes, '#'-prefixed colours and the
    start/end border names, which Word partly ignores (missing cell lines), and
    exact row heights that clip the last line of a cell.
    """
    side_names = {"start": "left", "end": "right"}
    border_order = ["top", "left", "bottom", "right", "insideH", "insideV"]
    for table in body.iter(_w("tbl")):
        for height in table.iter(_w("trHeight")):
            if height.get(_w("hRule")) == "exact":
                height.set(_w("hRule"), "atLeast")
        for indent in table.iter(_w("tblInd")):
            indent.set(_w("w"), str(round(float(indent.get(_w("w"), "0")))))
        for margins in table.iter(_w("tcMar")):
            for side in list(margins):
                local = side.tag.removeprefix(_W_NS)
                side.tag = _w(side_names.get(local, local))
        rows = table.findall(_w("tr"))
        # pdf2docx often drops the closing line under the last row of a table.
        for borders in rows[-1].iter(_w("tcBorders")) if rows else ():
            top = borders.find(_w("top"))
            if top is not None and borders.find(_w("bottom")) is None:
                closing = copy.deepcopy(top)
                closing.tag = _w("bottom")
                borders.append(closing)
        for borders in table.iter(_w("tcBorders")):
            sides = list(borders)
            for side in sides:
                local = side.tag.removeprefix(_W_NS)
                side.tag = _w(side_names.get(local, local))
                size = side.get(_w("sz"))
                if size is not None:
                    side.set(_w("sz"), str(max(2, round(float(size)))))
                colour = side.get(_w("color"))
                if colour:
                    side.set(_w("color"), colour.lstrip("#"))
                borders.remove(side)
            rank = {name: index for index, name in enumerate(border_order)}
            for side in sorted(sides, key=lambda item: rank.get(item.tag.removeprefix(_W_NS), len(rank))):
                borders.append(side)
        for shade in table.iter(_w("shd")):
            for name, default in (("val", "clear"), ("color", "auto")):
                if shade.get(_w(name)) is None:
                    shade.set(_w(name), default)
            fill = shade.get(_w("fill"))
            if fill:
                shade.set(_w("fill"), fill.lstrip("#"))


def _shade_paragraph(paragraph: Any, colour: str, multi_line: bool) -> None:
    properties = paragraph.find(_w("pPr"))
    if properties is None:
        properties = paragraph.makeelement(_w("pPr"), {})
        paragraph.insert(0, properties)
    for old in properties.findall(_w("pBdr")) + properties.findall(_w("shd")):
        properties.remove(old)
    # Same-colour side borders give the shading some padding. Top and bottom
    # borders are left out: their extra height pushed text onto new pages.
    border = properties.makeelement(_w("pBdr"), {})
    for side, space in (("left", "4"), ("right", "4")):
        border.append(border.makeelement(_w(side), {_w("val"): "single", _w("sz"): "4", _w("space"): space, _w("color"): colour}))
    shade = properties.makeelement(_w("shd"), {_w("val"): "clear", _w("color"): "auto", _w("fill"): colour})
    anchor = properties.find(_w("spacing"))
    if anchor is None:
        properties.append(border)
        properties.append(shade)
    else:
        anchor.addprevious(border)
        anchor.addprevious(shade)
    indent = properties.find(_w("ind"))
    if indent is not None:
        for side in ("left", "right"):
            indent.set(_w(side), "100")
        indent.set(_w("firstLine"), "0")
    # A box's text sits off-centre on the page, so pdf2docx guesses "centred".
    justify = properties.find(_w("jc"))
    if justify is not None and justify.get(_w("val")) == "center":
        justify.set(_w("val"), "both" if multi_line else "left")


def _polish_layout_docx(source: Path, docx_path: Path, output_path: Path) -> None:
    document = _module("docx", "python-docx").Document(str(docx_path))
    body = document.element.body
    _tidy_layout_tables(body)
    # Cell backgrounds are already in the tables; matching them here would only
    # use up the look-ahead window below.
    cell_texts = {
        _normalized("".join(node.text or "" for node in cell.iter(_w("t"))))
        for cell in body.iter(_w("tc"))
    }
    boxes = [box for box in _shaded_boxes(source) if box[0] not in cell_texts]
    current = 0
    for paragraph in body.iterchildren(_w("p")):
        text = _normalized("".join(node.text or "" for node in paragraph.iter(_w("t"))))
        if len(text) < 4:
            continue
        # Look only a few boxes ahead so a sentence repeated later in the
        # document is not shaded by a box it does not belong to.
        for index in range(current, min(current + 8, len(boxes))):
            box_text, colour, line_count = boxes[index]
            if text in box_text:
                _shade_paragraph(paragraph, colour, line_count > 1 or len(text) > 90)
                current = index
                break
    document.save(str(output_path))


def _pdf_to_docx_lines(source: Path, output_path: Path, options: dict, progress: Callable[[int, str], None] | None, file_index: int, file_count: int) -> None:
    Document = _module("docx", "Document").Document
    docx_shared = _module("docx.shared", "python-docx")
    Inches = docx_shared.Inches
    Emu = docx_shared.Emu
    document_pdf = _open_pdf(source)
    try:
        doc = Document()
        first_page = document_pdf[0].rect
        section = doc.sections[0]
        section.page_width = Inches(max(1, first_page.width / 72))
        section.page_height = Inches(max(1, first_page.height / 72))
        section.left_margin = Inches(0.55)
        section.right_margin = Inches(0.55)
        section.top_margin = Inches(0.55)
        section.bottom_margin = Inches(0.55)
        doc.core_properties.comments = (
            "Editable text extraction, page order retained. Embedded images are included inline when possible; "
            "exact layout and vector diagrams may shift. Scanned pages use local Tesseract OCR when enabled."
        )

        for page_index, page in enumerate(document_pdf):
            data, text = _extract_page(page, options, page_index + 1)
            if page_index:
                doc.add_page_break()
            if not text and _page_has_visual_content(page):
                raise RuntimeError(f"Page {page_index + 1} of '{source.name}' has visual content but no editable text.")
            available_width = int(section.page_width - section.left_margin - section.right_margin)
            if data.get("_clockwork_ocr_source"):
                # OCR text does not exist in the source PDF. Retain the original scan
                # as a visual snapshot, followed by the editable OCR transcription.
                image_bytes = _render_non_text_background(page, data)
                _add_docx_picture(doc, image_bytes, available_width, Emu)
                for row in text.splitlines():
                    doc.add_paragraph(row)
            else:
                blocks = sorted(data.get("blocks", []), key=lambda item: (item.get("bbox", [0, 0])[1], item.get("bbox", [0, 0])[0]))
                for block in blocks:
                    if block.get("type", 0) == 1:
                        x0, y0, x1, y1 = block.get("bbox", (0, 0, 0, 0))
                        width_emu = min(available_width, max(int((x1 - x0) * 12700), int(Inches(0.1))))
                        payload = block.get("image", b"")
                        embedded = False
                        if payload:
                            try:
                                _add_docx_picture(doc, payload, width_emu, Emu)
                                embedded = True
                            except RuntimeError:
                                pass  # raw streams such as JPEG2000 or JBIG2 cannot be embedded
                        if not embedded:
                            fitz = _fitz()
                            rendered = page.get_pixmap(clip=fitz.Rect(block["bbox"]), dpi=150, alpha=False).tobytes("png")
                            _add_docx_picture(doc, rendered, width_emu, Emu)
                    elif block.get("type", 0) == 0:
                        for line in block.get("lines", []):
                            line_text = _clean_text("".join(span.get("text", "") for span in line.get("spans", [])))
                            if line_text.strip():
                                doc.add_paragraph(line_text)
            _notify(progress, int((file_index + (page_index + 1) / len(document_pdf)) / file_count * 100), f"Extracting page {page_index + 1} of {source.name}")
        doc.save(output_path)
    finally:
        document_pdf.close()


def _add_docx_picture(document: Any, image_bytes: bytes, width_emu: int, emu_type: Any) -> None:
    try:
        document.add_paragraph().add_run().add_picture(io.BytesIO(image_bytes), width=emu_type(width_emu))
    except Exception as exc:
        raise RuntimeError(f"Could not embed an image extracted from the PDF: {exc}") from exc


def _slide_size(presentation: Any, page: Any) -> None:
    scale = 13.333 * 914400 / max(page.rect.width, page.rect.height)
    presentation.slide_width = int(page.rect.width * scale)
    presentation.slide_height = int(page.rect.height * scale)


def _slide_transform(slide_width: int, slide_height: int, page: Any) -> tuple[float, float, float]:
    scale = min(slide_width / page.rect.width, slide_height / page.rect.height)
    offset_x = (slide_width - page.rect.width * scale) / 2
    offset_y = (slide_height - page.rect.height * scale) / 2
    return scale, offset_x, offset_y


def _render_non_text_background(page: Any, data: dict[str, Any]) -> bytes:
    """Render page artwork while leaving native text for editable PPT shapes."""
    fitz = _fitz()
    original_document = page.parent
    background_document = fitz.open()
    try:
        background_document.insert_pdf(original_document, from_page=page.number, to_page=page.number)
        background_page = background_document[0]
        if not data.get("_clockwork_ocr_source"):
            # Redactions remove only source text. The source images and vector
            # drawings stay in place, so diagrams remain visible behind text.
            for block in data.get("blocks", []):
                if block.get("type", 0) != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span.get("text", "").strip():
                            background_page.add_redact_annot(
                                fitz.Rect(span.get("bbox", (0, 0, 0, 0))),
                                fill=False,
                                cross_out=False,
                            )
            if background_page.first_annot:
                background_page.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_NONE,
                    graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                    text=fitz.PDF_REDACT_TEXT_REMOVE,
                )
        pixmap = background_page.get_pixmap(dpi=150, alpha=False)
        return pixmap.tobytes("png")
    except Exception as exc:
        raise RuntimeError(f"Could not preserve the non-text artwork on PDF page {page.number + 1}: {exc}") from exc
    finally:
        background_document.close()


def _pdf_to_pptx_editable(source: Path, output_path: Path, options: dict, progress: Callable[[int, str], None] | None, file_index: int, file_count: int) -> None:
    pptx = _module("pptx", "python-pptx")
    from . import pptx_text

    document_pdf = _open_pdf(source)
    try:
        presentation = pptx.Presentation()
        _slide_size(presentation, document_pdf[0])
        blank_layout = presentation.slide_layouts[6]
        presentation.core_properties.comments = (
            "One slide per PDF page. Artwork stays in a rendered background; text is editable and overlaid approximately. "
            "Scanned pages keep their image with OCR text overlaid, which may need adjustment."
        )

        for page_index, page in enumerate(document_pdf):
            data, text = _extract_page(page, options, page_index + 1)
            if not text and _page_has_visual_content(page):
                raise RuntimeError(
                    f"Page {page_index + 1} of '{source.name}' contains artwork but no editable text. "
                    "Use the explicit image-slide option to preserve its appearance."
                )
            slide = presentation.slides.add_slide(blank_layout)
            scale, offset_x, offset_y = _slide_transform(presentation.slide_width, presentation.slide_height, page)
            background = io.BytesIO(_render_non_text_background(page, data))
            slide.shapes.add_picture(
                background,
                int(offset_x),
                int(offset_y),
                width=int(page.rect.width * scale),
                height=int(page.rect.height * scale),
            )
            # Lines are regrouped into paragraphs and text boxes, with list
            # markers turned into real PowerPoint bullets.
            pptx_text.add_text_boxes(
                slide, data, page.rect.width, page.rect.height, scale, offset_x, offset_y,
                pptx_text.page_rules(page),
            )
            if progress:
                progress(int((file_index + (page_index + 1) / len(document_pdf)) / file_count * 100), f"Building editable slide {page_index + 1} of {source.name}")
        presentation.save(output_path)
    finally:
        document_pdf.close()


def _pdf_to_pptx_images(source: Path, output_path: Path, progress: Callable[[int, str], None] | None, file_index: int, file_count: int) -> None:
    pptx = _module("pptx", "python-pptx")
    document_pdf = _open_pdf(source)
    try:
        presentation = pptx.Presentation()
        _slide_size(presentation, document_pdf[0])
        blank_layout = presentation.slide_layouts[6]
        presentation.core_properties.comments = (
            "Visual fidelity mode: every slide is a rendered image of one PDF page. Slide content is image-only, not editable text."
        )
        slide_width = presentation.slide_width
        slide_height = presentation.slide_height
        for page_index, page in enumerate(document_pdf):
            slide = presentation.slides.add_slide(blank_layout)
            scale, offset_x, offset_y = _slide_transform(slide_width, slide_height, page)
            pixmap = page.get_pixmap(dpi=150, alpha=False)
            image = io.BytesIO(pixmap.tobytes("png"))
            slide.shapes.add_picture(
                image,
                int(offset_x),
                int(offset_y),
                width=int(page.rect.width * scale),
                height=int(page.rect.height * scale),
            )
            if progress:
                progress(int((file_index + (page_index + 1) / len(document_pdf)) / file_count * 100), f"Rendering slide {page_index + 1} of {source.name}")
        presentation.save(output_path)
    finally:
        document_pdf.close()


def _pdf_to_xlsx(source: Path, output_path: Path, options: dict, progress: Callable[[int, str], None] | None, file_index: int, file_count: int) -> None:
    openpyxl = _module("openpyxl", "openpyxl")
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    document_pdf = _open_pdf(source)
    try:
        workbook = openpyxl.Workbook()
        workbook.remove(workbook.active)
        workbook.properties.description = (
            "Editable text extraction from PDF, with one worksheet per source page and detected tables mapped "
            "to cells where possible. Graphics and precise layout may not be preserved."
        )
        for page_index, page in enumerate(document_pdf):
            data, text = _extract_page(page, options, page_index + 1)
            sheet = workbook.create_sheet(f"Page {page_index + 1}")
            tables = _find_page_tables(page)
            line_records = _text_line_records(data)
            lines = [
                (bbox, value)
                for bbox, value, _ in line_records
                if not any(_center_in_rect(bbox, table_bbox) for table_bbox, _ in tables)
            ]
            if not tables:
                lines = [(bbox, value) for bbox, value, _ in line_records]
            if not lines and _page_has_visual_content(page):
                if not tables:
                    raise RuntimeError(f"Page {page_index + 1} of '{source.name}' has visual content but no editable text.")
            for row_index, (_, line) in enumerate(lines, start=1):
                cell = sheet.cell(row=row_index, column=1, value=line)
                _force_text(cell)
                cell.alignment = Alignment(wrap_text=False, vertical="top")
                cell.font = Font(name="Arial", size=11)
            start_column = 3
            for table_bbox, rows in tables:
                max_columns = max((len(row) for row in rows), default=0)
                for row_index, row in enumerate(rows, start=1):
                    for column_index, value in enumerate(row, start=start_column):
                        cell = sheet.cell(row=row_index, column=column_index, value=_clean_text(value))
                        _force_text(cell)
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                        if row_index == 1:
                            cell.font = Font(name="Arial", size=11, bold=True)
                start_column += max_columns + 2
            sheet.column_dimensions[get_column_letter(1)].width = 100
            for column_index in range(3, max(start_column, 4)):
                sheet.column_dimensions[get_column_letter(column_index)].width = 22
            sheet.freeze_panes = "A1"
            if progress:
                progress(int((file_index + (page_index + 1) / len(document_pdf)) / file_count * 100), f"Extracting worksheet {page_index + 1} of {source.name}")
        workbook.save(output_path)
    finally:
        document_pdf.close()


def _force_text(cell: Any) -> None:
    """Keep extracted PDF text literal; openpyxl would store '=...' as a formula."""
    if isinstance(cell.value, str):
        cell.data_type = "s"


def _find_page_tables(page: Any) -> list[tuple[tuple[float, float, float, float], list[list[str | None]]]]:
    if not hasattr(page, "find_tables") or not page.get_drawings():
        return []
    try:
        finder = page.find_tables(strategy="lines")
        found: list[tuple[tuple[float, float, float, float], list[list[str | None]]]] = []
        for table in finder.tables:
            rows = table.extract()
            if rows and any(any(value and str(value).strip() for value in row) for row in rows):
                found.append((tuple(float(value) for value in table.bbox), rows))
        return found
    except Exception:
        # Table recognition is a best-effort enhancement; text extraction below
        # still exports all available page text when the layout is ambiguous.
        return []


def _center_in_rect(bbox: tuple[float, float, float, float], rect: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = bbox
    tx0, ty0, tx1, ty1 = rect
    return tx0 <= (x0 + x1) / 2 <= tx1 and ty0 <= (y0 + y1) / 2 <= ty1
