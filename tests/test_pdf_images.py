from __future__ import annotations

import random
from pathlib import Path

import fitz
import pytest
from PIL import Image, ImageDraw

from clockwork_pdf.engines import images, pdf


def make_pdf(path: Path, labels: list[str], *, width: float = 240, height: float = 320) -> Path:
    document = fitz.open()
    for label in labels:
        page = document.new_page(width=width, height=height)
        page.insert_text((24, 50), label, fontsize=14)
        page.draw_rect(fitz.Rect(20, 80, width - 20, height - 20), color=(0.1, 0.2, 0.3), width=2)
    document.save(path)
    document.close()
    return path


def text_by_page(path: str | Path, password: str | None = None) -> list[str]:
    document = fitz.open(path)
    if document.needs_pass:
        assert password and document.authenticate(password)
    result = [page.get_text() for page in document]
    document.close()
    return result


def test_pdf_merge_split_extract_and_sort_preserve_all_pages(tmp_path: Path) -> None:
    first = make_pdf(tmp_path / "first.pdf", ["ALPHA", "BRAVO"])
    second = make_pdf(tmp_path / "second.pdf", ["CHARLIE"])
    original_sizes = (first.stat().st_size, second.stat().st_size)
    out = tmp_path / "out"

    merged = pdf.run("pdf_merge", [str(first), str(second)], str(out), {})[0]
    assert ["ALPHA" in text for text in text_by_page(merged)] == [True, False, False]
    assert ["BRAVO" in text for text in text_by_page(merged)] == [False, True, False]
    assert "CHARLIE" in text_by_page(merged)[2]

    split = pdf.run("pdf_split", [merged], str(out), {"mode": "chunks", "pages_per_file": 2})
    assert [len(text_by_page(file)) for file in split] == [2, 1]
    extracted = pdf.run("pdf_extract_pages", [merged], str(out), {"pages": [3, 1]})[0]
    assert ["CHARLIE" in text for text in text_by_page(extracted)] == [True, False]
    sorted_pdf = pdf.run("pdf_sort_pages", [merged], str(out), {"order": [3, 2, 1]})[0]
    assert [text.splitlines()[0] for text in text_by_page(sorted_pdf)] == ["CHARLIE", "BRAVO", "ALPHA"]

    second_merged = pdf.run("pdf_merge", [str(first), str(second)], str(out), {})[0]
    assert Path(second_merged).name == "merged (2).pdf"
    assert (first.stat().st_size, second.stat().st_size) == original_sizes


def test_pdf_rotate_crop_watermark_and_page_numbers(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", ["PAGE ONE", "PAGE TWO"])
    out = tmp_path / "out"
    rotated = pdf.run("pdf_rotate", [str(source)], str(out), {"angle": 90, "pages": [1]})[0]
    with fitz.open(rotated) as document:
        assert document[0].rotation == 90
        assert document[1].rotation == 0

    cropped = pdf.run("pdf_crop", [str(source)], str(out), {"margins": {"left": 20, "top": 20, "right": 20, "bottom": 20}})[0]
    with fitz.open(source) as original, fitz.open(cropped) as result:
        assert result[0].rect.width == pytest.approx(original[0].rect.width - 40)
        assert result[0].rect.height == pytest.approx(original[0].rect.height - 40)
        assert "PAGE ONE" in result[0].get_text()

    watermarked = pdf.run("pdf_watermark", [str(source)], str(out), {"text": "CONFIDENTIAL 中文", "font_size": 12, "opacity": 0.3, "rotation": 45})[0]
    with fitz.open(watermarked) as document:
        assert document.page_count == 2
    assert "CONFIDENTIAL 中文" in text_by_page(watermarked)[0]
    numbered = pdf.run("pdf_page_numbers", [str(source)], str(out), {"position": "bottom-center", "start": 7})[0]
    numbered_text = text_by_page(numbered)
    assert "7" in numbered_text[0]
    assert "8" in numbered_text[1]


def test_pdf_delete_selected_pages_and_stamp_signature_image(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", ["FIRST", "KEEP THIS", "THIRD"])
    signature = tmp_path / "signature.png"
    sign = Image.new("RGBA", (180, 60), (255, 255, 255, 0))
    ImageDraw.Draw(sign).line((10, 45, 50, 12, 95, 45, 165, 10), fill=(10, 40, 170, 255), width=4)
    sign.save(signature)
    out = tmp_path / "out"

    deleted = pdf.run("pdf_delete_pages", [str(source)], str(out), {"pages": [1, 3]})[0]
    assert len(text_by_page(deleted)) == 1
    assert "KEEP THIS" in text_by_page(deleted)[0]
    with pytest.raises(ValueError, match="At least one page must remain"):
        pdf.run("pdf_delete_pages", [str(source)], str(out), {"pages": [1, 2, 3]})

    stamped = pdf.run("pdf_stamp_image", [str(signature), str(source)], str(out), {"pages": [2], "rect": [30, 180, 180, 235]})[0]
    with fitz.open(stamped) as document:
        assert document.page_count == 3
        assert document[0].get_images(full=True) == []
        assert len(document[1].get_images(full=True)) == 1
        assert document[2].get_images(full=True) == []
    assert "KEEP THIS" in text_by_page(source)[1]


def test_pdf_export_images_compress_preserves_searchable_text_and_vectors(tmp_path: Path) -> None:
    # Deterministic noisy artwork produces a sizeable JPEG stream whose reduced
    # dimensions and quality make the strong preset's effect measurable.
    randomizer = random.Random(19)
    width, height = 2400, 1800
    raw = randomizer.randbytes(width * height * 3)
    raster = Image.frombytes("RGB", (width, height), raw)
    source_jpg = tmp_path / "photo.jpg"
    raster.save(source_jpg, quality=98)

    source = tmp_path / "photo.pdf"
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_image(page.rect, filename=str(source_jpg))
    page.insert_text((45, 60), "SEARCHABLE MARKER", fontsize=18)
    page.draw_rect(fitz.Rect(40, 90, 160, 150), color=(1, 0, 0), width=3)
    document.save(source)
    document.close()
    original_size = source.stat().st_size

    out = tmp_path / "out"
    exported = pdf.run("pdf_export_images", [str(source)], str(out), {"format": "png", "dpi": 72})
    assert len(exported) == 1
    with Image.open(exported[0]) as exported_image:
        assert exported_image.size == (612, 792)

    compressed = pdf.run("pdf_compress", [str(source)], str(out), {"level": "strong"})[0]
    assert Path(compressed).stat().st_size < original_size * 0.8
    with fitz.open(compressed) as result:
        assert "SEARCHABLE MARKER" in result[0].get_text()
        assert result[0].search_for("SEARCHABLE MARKER")
        assert len(result[0].get_drawings()) >= 1
    assert source.stat().st_size == original_size


def test_pdf_encrypt_decrypt_redact_compare_markdown_and_repair(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "source.pdf", ["ACCOUNT 12345", "Public page"])
    different = make_pdf(tmp_path / "different.pdf", ["ACCOUNT 67890", "Public page"])
    out = tmp_path / "out"

    encrypted = pdf.run("pdf_encrypt", [str(source)], str(out), {"user_password": "secret", "owner_password": "owner"})[0]
    with fitz.open(encrypted) as protected:
        assert protected.needs_pass
        assert protected.authenticate("secret")
    with pytest.raises(ValueError, match="password protected"):
        pdf.run("pdf_repair", [encrypted], str(out), {})
    decrypted = pdf.run("pdf_decrypt", [encrypted], str(out), {"password": "secret"})[0]
    assert "ACCOUNT 12345" in text_by_page(decrypted)[0]

    annotated = tmp_path / "annotated.pdf"
    with fitz.open(source) as document:
        page = document[0]
        page.add_text_annot((112, 44), "annotation secret")
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(110, 40, 150, 55), "uri": "https://example.invalid/secret"})
        document.save(annotated)
    redacted = pdf.run("pdf_redact", [str(annotated)], str(out), {"redactions": [{"page": 1, "rect": [20, 32, 130, 60]}]})[0]
    with fitz.open(redacted) as result:
        assert "12345" not in result[0].get_text()
        assert len(result[0].get_drawings()) >= 1
        assert list(result[0].annots() or []) == []
        assert result[0].get_links() == []

    comparison = pdf.run("pdf_compare", [str(source), str(different)], str(out), {})[0]
    comparison_text = Path(comparison).read_text(encoding="utf-8")
    assert "ACCOUNT 12345" in comparison_text
    assert "ACCOUNT 67890" in comparison_text
    markdown = pdf.run("pdf_to_markdown", [str(source)], str(out), {})[0]
    assert "## Page 1" in Path(markdown).read_text(encoding="utf-8")
    repaired = pdf.run("pdf_repair", [str(source)], str(out), {})[0]
    assert text_by_page(repaired) == text_by_page(source)


def test_image_resize_convert_compress_and_pdf_roundtrip(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    image = Image.new("RGBA", (400, 200), (255, 0, 0, 255))
    ImageDraw.Draw(image).rectangle((0, 0, 90, 199), fill=(0, 0, 255, 128))
    image.save(source)
    out = tmp_path / "out"

    resized = images.run("image_resize", [str(source)], str(out), {"width": 100, "height": 100, "keep_aspect": True})[0]
    with Image.open(resized) as result:
        assert result.size == (100, 50)
        assert result.mode == "RGBA"

    converted = images.run("image_convert", [str(source)], str(out), {"format": "jpg", "quality": 90})[0]
    with Image.open(converted) as result:
        assert result.format == "JPEG"
        assert result.mode == "RGB"

    compressed = images.run("image_compress", [str(source)], str(out), {"level": "strong"})[0]
    with Image.open(compressed) as result:
        assert result.size == (400, 200)
        assert result.mode == "RGBA"

    pdf_path = images.run("images_to_pdf", [str(source), converted], str(out), {"page_size": "a4", "orientation": "portrait", "margin_mm": 10})[0]
    with fitz.open(pdf_path) as document:
        assert document.page_count == 2
        assert document[0].rect.width == pytest.approx(595.28, abs=0.1)
        assert len(document[0].get_images(full=True)) == 1


def test_multiframe_images_are_rejected_without_dropping_frames(tmp_path: Path) -> None:
    animated = tmp_path / "animated.gif"
    first = Image.new("RGB", (20, 20), "red")
    second = Image.new("RGB", (20, 20), "blue")
    first.save(animated, save_all=True, append_images=[second], duration=100, loop=0)
    out = tmp_path / "out"
    for operation, options in (
        ("image_resize", {"width": 10}),
        ("image_convert", {"format": "png"}),
        ("image_compress", {"level": "strong"}),
        ("images_to_pdf", {}),
    ):
        with pytest.raises(ValueError, match="multiple frames"):
            images.run(operation, [str(animated)], str(out), options)


def test_compression_never_returns_a_larger_file(tmp_path: Path) -> None:
    # A tiny, already optimal PNG and a text-only PDF cannot be made smaller.
    png = tmp_path / "flat.png"
    Image.new("RGB", (64, 64), "white").save(png, optimize=True, compress_level=9)
    for level in ("high", "balanced", "strong"):
        output = Path(images.run("image_compress", [str(png)], str(tmp_path / f"img_{level}"), {"level": level})[0])
        assert output.stat().st_size <= png.stat().st_size

    source = tmp_path / "text.pdf"
    document = fitz.open()
    document.new_page().insert_text((72, 72), "Only text", fontsize=12)
    document.save(source, garbage=4, deflate=True)
    document.close()
    for level in ("high", "balanced", "strong"):
        output = Path(pdf.run("pdf_compress", [str(source)], str(tmp_path / f"pdf_{level}"), {"level": level})[0])
        assert output.stat().st_size <= source.stat().st_size
        assert fitz.open(output).page_count == 1
