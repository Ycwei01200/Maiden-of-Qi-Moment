"""Local image transforms backed by Pillow and PyMuPDF."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import shutil

import fitz
from PIL import Image, ImageOps

from ._common import Progress, notify as _notify, output_slot as _output_slot, prepare_dir as _prepare_dir


_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"}
_FORMAT_EXTENSIONS = {
    "png": ".png",
    "jpg": ".jpg",
    "jpeg": ".jpg",
    "webp": ".webp",
    "tiff": ".tiff",
    "tif": ".tiff",
    "bmp": ".bmp",
}
_PIL_FORMATS = {
    "png": "PNG",
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "webp": "WEBP",
    "tiff": "TIFF",
    "tif": "TIFF",
    "bmp": "BMP",
}

OPERATIONS = {
    "image_resize": "Resize images",
    "image_convert": "Convert image format",
    "image_compress": "Compress images",
    "images_to_pdf": "Create PDF from images",
}


def _inputs(inputs: list[str], *, minimum: int = 1, maximum: int | None = None, pdf: bool = False) -> list[Path]:
    if len(inputs) < minimum or (maximum is not None and len(inputs) > maximum):
        expected = f"exactly {minimum}" if maximum == minimum else f"at least {minimum}" if maximum is None else f"between {minimum} and {maximum}"
        raise ValueError(f"This operation requires {expected} input file(s).")
    paths = [Path(value).expanduser() for value in inputs]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Input file not found: {path}")
        if pdf:
            continue
        if path.suffix.lower() not in _IMAGE_EXTENSIONS:
            raise ValueError(f"Unsupported image file: {path}")
    return paths


def _format(options: dict, default: str | None = None) -> tuple[str, str]:
    value = str(options.get("format", default or "")).lower().lstrip(".")
    if value not in _PIL_FORMATS:
        raise ValueError("Image format must be PNG, JPG, WEBP, TIFF, or BMP.")
    return _PIL_FORMATS[value], _FORMAT_EXTENSIONS[value]


def _require_single_frame(image: Image.Image, path: Path) -> None:
    if image.format == "MPO":
        # Phone JPEGs carry extra preview/depth frames; the first frame is the photo.
        return
    if getattr(image, "n_frames", 1) > 1:
        raise ValueError(f"'{path.name}' contains multiple frames. This operation accepts one-frame images and will not discard frames.")


def _image_for_format(image: Image.Image, image_format: str) -> Image.Image:
    image = ImageOps.exif_transpose(image)
    if image_format == "JPEG":
        if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        if image.mode not in {"RGB", "L"}:
            return image.convert("RGB")
    elif image.mode == "CMYK" and image_format in {"PNG", "WEBP", "BMP"}:
        return image.convert("RGB")
    elif image_format == "BMP" and image.mode not in {"RGB", "L"}:
        if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        return image.convert("RGB")
    return image


def _save_image(image: Image.Image, path: Path, image_format: str, *, quality: int = 90) -> None:
    image = _image_for_format(image, image_format)
    save_options: dict = {}
    if image_format == "JPEG":
        save_options.update(quality=quality, optimize=True, progressive=True)
    elif image_format == "WEBP":
        save_options.update(quality=quality, method=6)
    elif image_format == "PNG":
        # PNG is lossless, so the strongest compression never costs fidelity.
        save_options.update(optimize=True, compress_level=9)
    elif image_format == "TIFF":
        save_options.update(compression="tiff_deflate")
    icc_profile = image.info.get("icc_profile")
    exif = image.info.get("exif")
    if icc_profile:
        save_options["icc_profile"] = icc_profile
    if exif and image_format in {"JPEG", "TIFF", "WEBP"}:
        save_options["exif"] = exif
    image.save(path, format=image_format, **save_options)


def _image_resize(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _inputs(inputs)
    width, height, scale = options.get("width"), options.get("height"), options.get("scale")
    keep_aspect = options.get("keep_aspect", True)
    if not isinstance(keep_aspect, bool):
        raise ValueError("'keep_aspect' must be true or false.")
    for name, value in (("width", width), ("height", height)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
            raise ValueError(f"'{name}' must be a positive whole number of pixels.")
    if scale is not None and (isinstance(scale, bool) or not isinstance(scale, (int, float)) or scale <= 0 or scale > 20):
        raise ValueError("'scale' must be greater than 0 and no more than 20.")
    if scale is not None and (width is not None or height is not None):
        raise ValueError("Choose either a resize scale or width/height dimensions.")
    if width is None and height is None and scale is None:
        raise ValueError("Provide width, height, or scale for image resizing.")
    outputs: list[str] = []
    try:
        for index, path in enumerate(paths):
            with Image.open(path) as opened:
                _require_single_frame(opened, path)
                image = ImageOps.exif_transpose(opened)
                original_width, original_height = image.size
                if scale is not None:
                    target_width = max(1, round(original_width * float(scale)))
                    target_height = max(1, round(original_height * float(scale)))
                elif width is not None and height is not None and keep_aspect:
                    ratio = min(width / original_width, height / original_height)
                    target_width = max(1, round(original_width * ratio))
                    target_height = max(1, round(original_height * ratio))
                elif width is not None and height is not None:
                    target_width, target_height = width, height
                elif width is not None:
                    target_width = width
                    target_height = max(1, round(original_height * width / original_width)) if keep_aspect else original_height
                else:
                    target_height = height
                    target_width = max(1, round(original_width * height / original_height)) if keep_aspect else original_width
                if target_width > 30_000 or target_height > 30_000 or target_width * target_height > 200_000_000:
                    raise ValueError(f"Requested dimensions for '{path.name}' are too large.")
                resized = image.resize((target_width, target_height), Image.Resampling.LANCZOS)
                image_format = Image.registered_extensions().get(path.suffix.lower())
                if image_format is None:
                    image_format, ext = "PNG", ".png"
                else:
                    ext = path.suffix.lower()
                    if ext == ".jpeg":
                        ext = ".jpg"
                name = f"{path.stem}_resized{ext}"
                with _output_slot(output_dir, name) as (temp_path, final_path):
                    _save_image(resized, temp_path, image_format, quality=95)
                outputs.append(str(final_path.resolve()))
            _notify(progress, round((index + 1) * 90 / len(paths)), f"Resized {path.name}")
    except Exception:
        for output in outputs:
            Path(output).unlink(missing_ok=True)
        raise
    return outputs


def _image_convert(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _inputs(inputs)
    image_format, extension = _format(options)
    quality = options.get("quality", 90)
    if isinstance(quality, bool) or not isinstance(quality, int) or not 1 <= quality <= 100:
        raise ValueError("Image quality must be an integer from 1 to 100.")
    outputs: list[str] = []
    try:
        for index, path in enumerate(paths):
            with Image.open(path) as opened:
                _require_single_frame(opened, path)
                image = ImageOps.exif_transpose(opened)
                name = f"{path.stem}_converted{extension}"
                with _output_slot(output_dir, name) as (temp_path, final_path):
                    _save_image(image, temp_path, image_format, quality=quality)
                outputs.append(str(final_path.resolve()))
            _notify(progress, round((index + 1) * 90 / len(paths)), f"Converted {path.name}")
    except Exception:
        for output in outputs:
            Path(output).unlink(missing_ok=True)
        raise
    return outputs


def _image_compress(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _inputs(inputs)
    level = str(options.get("level", "balanced")).lower()
    if level not in {"high", "balanced", "strong"}:
        raise ValueError("Compression level must be 'high', 'balanced', or 'strong'.")
    default_quality = {"high": 94, "balanced": 82, "strong": 66}[level]
    quality = options.get("quality", default_quality)
    if isinstance(quality, bool) or not isinstance(quality, int) or not 1 <= quality <= 100:
        raise ValueError("Image compression quality must be an integer from 1 to 100.")
    max_dimension = {"high": None, "balanced": 2200, "strong": 1400}[level]
    outputs: list[str] = []
    try:
        for index, path in enumerate(paths):
            with Image.open(path) as opened:
                _require_single_frame(opened, path)
                image = ImageOps.exif_transpose(opened)
                image_format = "JPEG" if opened.format == "MPO" else opened.format
                if image_format not in {"JPEG", "PNG", "WEBP", "TIFF", "BMP"}:
                    raise ValueError(f"Compression is not supported for {image_format or path.suffix} files; no frames were changed.")
                output_image = _image_for_format(image, image_format)
                resized = False
                if max_dimension and max(output_image.size) > max_dimension:
                    resized = True
                    ratio = max_dimension / max(output_image.size)
                    size = (max(1, round(output_image.width * ratio)), max(1, round(output_image.height * ratio)))
                    output_image = output_image.resize(size, Image.Resampling.LANCZOS)
                name = f"{path.stem}_compressed{path.suffix.lower()}"
                with _output_slot(output_dir, name) as (temp_path, final_path):
                    _save_image(output_image, temp_path, image_format, quality=quality)
                    # Re-encoding an already optimized image can make it larger;
                    # at the same pixel size the original is then the better result.
                    kept_original = not resized and temp_path.stat().st_size >= path.stat().st_size
                    if kept_original:
                        shutil.copyfile(path, temp_path)
                outputs.append(str(final_path.resolve()))
            message = f"{path.name} is already as small as this preset can make it; kept the original" if kept_original else f"Compressed {path.name}"
            _notify(progress, round((index + 1) * 90 / len(paths)), message)
    except Exception:
        for output in outputs:
            Path(output).unlink(missing_ok=True)
        raise
    return outputs


def _images_to_pdf(inputs: list[str], output_dir: Path, options: dict, progress: Progress) -> list[str]:
    paths = _inputs(inputs)
    page_size = str(options.get("page_size", "fit")).lower()
    orientation = str(options.get("orientation", "auto")).lower()
    margin_mm = options.get("margin_mm", 0)
    dpi = options.get("dpi", 150)
    if page_size not in {"fit", "a4", "letter"}:
        raise ValueError("Page size must be 'fit', 'a4', or 'letter'.")
    if orientation not in {"auto", "portrait", "landscape"}:
        raise ValueError("Orientation must be 'auto', 'portrait', or 'landscape'.")
    if isinstance(margin_mm, bool) or not isinstance(margin_mm, (int, float)) or margin_mm < 0 or margin_mm > 100:
        raise ValueError("Page margin must be between 0 and 100 mm.")
    if isinstance(dpi, bool) or not isinstance(dpi, (int, float)) or not 36 <= dpi <= 600:
        raise ValueError("Fit page DPI must be between 36 and 600.")
    margin = float(margin_mm) * 72 / 25.4
    document = fitz.open()
    try:
        for index, path in enumerate(paths):
            with Image.open(path) as opened:
                _require_single_frame(opened, path)
                image = ImageOps.exif_transpose(opened).copy()
                image_width, image_height = image.size
                # An upright baseline JPEG goes into the PDF untouched, avoiding a lossy re-encode.
                original_jpeg = (
                    path.read_bytes()
                    if opened.format == "JPEG" and opened.mode in {"RGB", "L"} and opened.getexif().get(0x0112, 1) == 1
                    else None
                )
            if page_size == "a4":
                page_width, page_height = 595.28, 841.89
            elif page_size == "letter":
                page_width, page_height = 612.0, 792.0
            else:
                page_width, page_height = image_width * 72 / float(dpi), image_height * 72 / float(dpi)
            if orientation == "portrait" and page_width > page_height:
                page_width, page_height = page_height, page_width
            elif orientation == "landscape" and page_height > page_width:
                page_width, page_height = page_height, page_width
            content = fitz.Rect(margin, margin, page_width - margin, page_height - margin)
            if content.width <= 1 or content.height <= 1:
                raise ValueError("The selected margin leaves no usable page area.")
            page = document.new_page(width=page_width, height=page_height)
            page.draw_rect(page.rect, color=None, fill=(1, 1, 1), overlay=False)
            if original_jpeg is not None:
                stream = original_jpeg
            else:
                normalized = _image_for_format(image, "PNG" if "A" in image.getbands() else "JPEG")
                image_bytes = BytesIO()
                normalized.save(image_bytes, format="PNG" if "A" in normalized.getbands() else "JPEG", quality=95, optimize=True)
                stream = image_bytes.getvalue()
            page.insert_image(content, stream=stream, keep_proportion=True, overlay=True)
            _notify(progress, round((index + 1) * 85 / len(paths)), f"Added {path.name}")
        name = f"{paths[0].stem}_images.pdf" if len(paths) == 1 else "images.pdf"
        with _output_slot(output_dir, name) as (temp_path, final_path):
            document.save(str(temp_path), garbage=3, deflate=True)
    finally:
        document.close()
    return [str(final_path.resolve())]


_DISPATCH = {
    "image_resize": _image_resize,
    "image_convert": _image_convert,
    "image_compress": _image_compress,
    "images_to_pdf": _images_to_pdf,
}


def run(
    operation: str,
    inputs: list[str],
    output_dir: str,
    options: dict,
    progress: Progress = None,
) -> list[str]:
    """Run an image operation and return absolute paths of created files."""
    if operation not in _DISPATCH:
        raise ValueError(f"Unsupported image operation: {operation}")
    if not isinstance(inputs, list):
        raise ValueError("Inputs must be a list of file paths.")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ValueError("Options must be an object.")
    folder = _prepare_dir(output_dir)
    _notify(progress, 0, OPERATIONS[operation])
    outputs = _DISPATCH[operation](inputs, folder, options, progress)
    _notify(progress, 100, "Done")
    return outputs
