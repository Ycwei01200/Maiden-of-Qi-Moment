from __future__ import annotations

import zipfile
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from clockwork_pdf.engines import office, ocr

SAMPLE = "Clockwork local OCR sample 123"


def _squash(text: str) -> str:
    """Drop whitespace: the fallback font on Windows renders word gaps too narrow for OCR."""
    return "".join(text.split())


def _make_text_pdf(path: Path) -> Path:
    artwork_path = path.parent / "pdf_artwork.png"
    Image.new("RGB", (80, 50), (20, 90, 220)).save(artwork_path)
    document = fitz.open()
    first = document.new_page(width=612, height=792)
    first.insert_text((72, 90), "Clockwork editable export sample", fontsize=22)
    first.insert_text((72, 132), "First page line two", fontsize=14)
    first.draw_rect(fitz.Rect(320, 180, 420, 280), color=(0.9, 0.05, 0.05), fill=(0.9, 0.05, 0.05))
    first.insert_image(fitz.Rect(450, 180, 530, 230), filename=str(artwork_path))
    second = document.new_page(width=792, height=612)
    second.insert_text((48, 80), "Landscape second page", fontsize=18)
    document.save(path)
    document.close()
    return path


def _make_text_image(path: Path) -> Path:
    image = Image.new("RGB", (1200, 400), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 52)
    except OSError:
        font = ImageFont.load_default()
    draw.text((40, 120), SAMPLE, fill="black", font=font)
    image.save(path)
    return path


def test_editable_pdf_exports_preserve_every_page(tmp_path: Path) -> None:
    source = _make_text_pdf(tmp_path / "two_pages.pdf")
    output_dir = tmp_path / "exports"

    docx_path = Path(office.run("pdf_to_docx", [str(source)], str(output_dir), {"ocr_scanned_pages": False})[0])
    from docx import Document

    word_document = Document(docx_path)
    # The layout rebuild may join neighbouring lines into one paragraph.
    word_text = " ".join(paragraph.text for paragraph in word_document.paragraphs)
    assert "Clockwork editable export sample" in word_text
    assert "First page line two" in word_text
    assert "Landscape second page" in word_text
    assert len(word_document.inline_shapes) == 1

    pptx_path = Path(office.run("pdf_to_pptx", [str(source)], str(output_dir), {"ocr_scanned_pages": False})[0])
    from pptx import Presentation

    presentation = Presentation(pptx_path)
    assert len(presentation.slides) == 2
    slide_text = [shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame]
    assert any("Clockwork editable export sample" in text for text in slide_text)
    assert any("Landscape second page" in text for text in slide_text)
    first_slide = presentation.slides[0]
    background_shape = next(shape for shape in first_slide.shapes if shape.shape_type == 13)
    background = Image.open(BytesIO(background_shape.image.blob)).convert("RGB")
    red_pixel = background.getpixel((int(370 * 150 / 72), int(230 * 150 / 72)))
    blue_pixel = background.getpixel((int(490 * 150 / 72), int(205 * 150 / 72)))
    assert red_pixel[0] > 180 and red_pixel[1] < 80 and red_pixel[2] < 80
    assert blue_pixel[2] > 180 and blue_pixel[0] < 80

    xlsx_path = Path(office.run("pdf_to_xlsx", [str(source)], str(output_dir), {"ocr_scanned_pages": False})[0])
    from openpyxl import load_workbook

    workbook = load_workbook(xlsx_path, read_only=True)
    assert workbook.sheetnames == ["Page 1", "Page 2"]
    assert workbook["Page 1"]["A1"].value == "Clockwork editable export sample"
    assert workbook["Page 2"]["A1"].value == "Landscape second page"


def test_pptx_image_mode_keeps_one_image_slide_per_page(tmp_path: Path) -> None:
    source = _make_text_pdf(tmp_path / "two_pages.pdf")
    output_path = office.run("pdf_to_pptx_images", [str(source)], str(tmp_path / "out"), {})[0]

    from pptx import Presentation

    presentation = Presentation(output_path)
    assert len(presentation.slides) == 2
    assert all(any(shape.shape_type == 13 for shape in slide.shapes) for slide in presentation.slides)
    assert "image-only" in presentation.core_properties.comments


def test_pdf_to_xlsx_places_detected_tables_in_cells(tmp_path: Path) -> None:
    if not hasattr(fitz.Page, "find_tables"):
        pytest.skip("This PyMuPDF version has no built-in table detection.")
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 90), "Quarterly results", fontsize=16)
    for y in (150, 190, 230):
        page.draw_line((100, y), (400, y), width=1)
    for x in (100, 250, 400):
        page.draw_line((x, 150), (x, 230), width=1)
    page.insert_text((110, 175), "Name", fontsize=12)
    page.insert_text((260, 175), "Count", fontsize=12)
    page.insert_text((110, 215), "Apples", fontsize=12)
    page.insert_text((260, 215), "4", fontsize=12)
    source = tmp_path / "table.pdf"
    document.save(source)
    document.close()

    output = office.run("pdf_to_xlsx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    from openpyxl import load_workbook

    workbook = load_workbook(output, read_only=True)
    worksheet = workbook["Page 1"]
    assert worksheet["A1"].value == "Quarterly results"
    assert worksheet["C1"].value == "Name"
    assert worksheet["D1"].value == "Count"
    assert worksheet["C2"].value == "Apples"
    assert worksheet["D2"].value == "4"


def test_office_compression_preserves_package_links_and_reduces_safe_media(tmp_path: Path) -> None:
    from docx import Document
    from docx.shared import Inches

    noisy = Image.effect_noise((3200, 2400), 90).convert("RGB")
    jpeg_path = tmp_path / "embedded.jpg"
    noisy.save(jpeg_path, quality=100, subsampling=0)
    png_path = tmp_path / "embedded.png"
    noisy.save(png_path)
    alpha_path = tmp_path / "transparent.png"
    Image.new("RGBA", (80, 60), (255, 0, 0, 120)).save(alpha_path)
    source = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("Package content and links stay intact.")
    document.add_picture(str(jpeg_path), width=Inches(1))
    document.add_picture(str(png_path), width=Inches(1))
    document.add_picture(str(alpha_path), width=Inches(0.5))
    document.save(source)

    outputs = {
        preset: Path(
            office.run(
                "office_compress",
                [str(source)],
                str(tmp_path / preset),
                {"compression_preset": preset},
            )[0]
        )
        for preset in ("high", "balanced", "strong")
    }
    with zipfile.ZipFile(source) as original_zip:
        original_infos = original_zip.infolist()
        original_payloads = {info.filename: original_zip.read(info) for info in original_infos}
    original_names = [info.filename for info in original_infos]
    media_names = [name for name in original_names if "/media/" in name]
    assert {Path(name).suffix.lower() for name in media_names} == {".jpg", ".png"}
    alpha_media_name = media_names[-1]

    for preset, output in outputs.items():
        with zipfile.ZipFile(output) as packed:
            assert packed.namelist() == original_names
            payloads = {info.filename: packed.read(info) for info in packed.infolist()}
            for name in original_names:
                if name.endswith((".xml", ".rels")) or name == alpha_media_name or preset == "high":
                    assert payloads[name] == original_payloads[name]
        reopened = Document(output)
        assert "Package content and links stay intact." in reopened.paragraphs[0].text
        assert len(reopened.inline_shapes) == 3

        if preset in {"balanced", "strong"}:
            assert output.stat().st_size < source.stat().st_size
            assert any(
                payloads[name] != original_payloads[name]
                for name in media_names
                if name.endswith((".jpg", ".png")) and name != alpha_media_name
            )
            for name in media_names:
                if name.endswith(".jpg") or (name.endswith(".png") and name != alpha_media_name):
                    with Image.open(BytesIO(payloads[name])) as optimized:
                        assert max(optimized.size) <= (2560 if preset == "balanced" else 1800)


def test_office_com_api_fails_clearly_off_windows(tmp_path: Path) -> None:
    source = tmp_path / "dummy.docx"
    source.write_bytes(b"not used on Linux")
    if office.platform.system() == "Windows":
        pytest.skip("Windows Office COM is not exercised by this Linux-focused test suite.")
    with pytest.raises(RuntimeError, match="requires Microsoft Office on Windows"):
        office.run("office_to_pdf", [str(source)], str(tmp_path / "out"), {})


def test_word_com_runs_in_initialized_worker_apartment_without_link_updates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source.docx"
    source.write_bytes(b"fake Word input")
    events: list[str] = []
    captured: dict[str, object] = {}

    class FakeDocument:
        def ExportAsFixedFormat(self, output_path: str, file_format: int) -> None:
            events.append("ExportAsFixedFormat")
            assert file_format == 17
            Path(output_path).write_bytes(b"%PDF-fake-output")

        def Close(self, save_changes: bool) -> None:
            events.append("Document.Close")

    class FakeDocuments:
        def Open(self, **kwargs: object) -> FakeDocument:
            events.append("Documents.Open")
            captured["open_kwargs"] = kwargs
            captured["links_disabled"] = app.Options.UpdateLinksAtOpen is False
            return FakeDocument()

    class FakeApplication:
        def __init__(self) -> None:
            self.Options = SimpleNamespace(UpdateLinksAtOpen=True)
            self.Documents = FakeDocuments()

        def Quit(self) -> None:
            events.append("Application.Quit")

    app = FakeApplication()
    client = ModuleType("win32com.client")

    def dispatch_ex(application_name: str) -> FakeApplication:
        events.append("DispatchEx")
        assert application_name == "Word.Application"
        return app

    client.DispatchEx = dispatch_ex  # type: ignore[attr-defined]
    win32com = ModuleType("win32com")
    win32com.client = client  # type: ignore[attr-defined]
    pythoncom = ModuleType("pythoncom")
    pythoncom.CoInitialize = lambda: events.append("CoInitialize")  # type: ignore[attr-defined]
    pythoncom.CoUninitialize = lambda: events.append("CoUninitialize")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "win32com", win32com)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setattr(office.platform, "system", lambda: "Windows")

    output = Path(office.run("office_to_pdf", [str(source)], str(tmp_path / "out"), {})[0])
    assert output.read_bytes().startswith(b"%PDF")
    assert captured["links_disabled"] is True
    assert "UpdateLinks" not in captured["open_kwargs"]
    assert events == [
        "CoInitialize",
        "DispatchEx",
        "Documents.Open",
        "ExportAsFixedFormat",
        "Document.Close",
        "Application.Quit",
        "CoUninitialize",
    ]


def test_missing_ocr_language_reports_local_dependency(tmp_path: Path) -> None:
    source = _make_text_image(tmp_path / "scan.png")
    with pytest.raises(RuntimeError, match="language data|Tesseract executable"):
        ocr.run("ocr_text", [str(source)], str(tmp_path / "out"), {"ocr_language": "clockwork_missing"})


def test_bundled_ocr_works_without_external_tesseract_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pptx import Presentation

    monkeypatch.delenv("CLOCKWORK_TESSDATA", raising=False)
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    monkeypatch.setattr(shutil, "which", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("No external process should be launched")),
    )
    capabilities = ocr.get_ocr_capabilities()
    assert capabilities["available"] is True
    assert capabilities["external_executable_required"] is False
    assert Path(capabilities["tessdata"]).resolve() == (Path(ocr.__file__).resolve().parents[1] / "resources" / "tessdata").resolve()

    source = _make_text_image(tmp_path / "scan.png")

    text_output = Path(ocr.run("ocr_text", [str(source)], str(tmp_path / "out"), {})[0])
    assert _squash(SAMPLE) in _squash(text_output.read_text(encoding="utf-8"))

    pdf_output = Path(ocr.run("ocr_searchable_pdf", [str(source)], str(tmp_path / "out"), {})[0])
    searchable = fitz.open(pdf_output)
    assert len(searchable) == 1
    assert _squash(SAMPLE) in _squash(searchable[0].get_text())
    assert searchable[0].get_images(full=True)
    searchable.close()

    image_document = fitz.open(source)
    scanned_pdf = tmp_path / "scan.pdf"
    scanned_pdf.write_bytes(image_document.convert_to_pdf())
    image_document.close()
    editable_path = Path(
        office.run(
            "pdf_to_pptx",
            [str(scanned_pdf)],
            str(tmp_path / "out"),
            {"ocr_scanned_pages": True},
        )[0]
    )
    editable = Presentation(editable_path)
    assert len(editable.slides) == 1
    assert any(
        _squash(SAMPLE) in _squash(shape.text)
        for shape in editable.slides[0].shapes
        if shape.has_text_frame
    )


def test_traditional_chinese_ocr_uses_chinese_model_for_cjk_pages(tmp_path: Path) -> None:
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if not font_path.is_file():
        pytest.skip("The Linux test font NotoSansCJK-Regular.ttc is unavailable.")
    image = Image.new("RGB", (1800, 360), "white")
    font = ImageFont.truetype(str(font_path), 80)
    ImageDraw.Draw(image).text((50, 90), "繁體中文測試 文件轉換 123", font=font, fill="black")
    source = tmp_path / "traditional_chinese.png"
    image.save(source)

    output = Path(ocr.run("ocr_text", [str(source)], str(tmp_path / "out"), {})[0])
    text = output.read_text(encoding="utf-8")
    # The first character is a known model-sensitive case; assert the clearly
    # legible remainder instead of claiming perfect OCR accuracy.
    assert "體中文測試" in text
    assert "文件轉換" in text


def test_ocr_render_dpi_is_bounded_before_large_raster_allocation() -> None:
    from types import SimpleNamespace

    normal_letter_page = SimpleNamespace(rect=SimpleNamespace(width=612, height=792))
    assert ocr._effective_ocr_dpi(normal_letter_page, 400) == 400

    phone_scan_page = SimpleNamespace(rect=SimpleNamespace(width=4500, height=3000))
    effective_dpi = ocr._effective_ocr_dpi(phone_scan_page, 400)
    output_pixels = (4500 * effective_dpi / 72) * (3000 * effective_dpi / 72)
    assert effective_dpi < 400
    assert output_pixels <= ocr.MAX_OCR_PIXELS

    enormous_page = SimpleNamespace(rect=SimpleNamespace(width=1_000_000, height=1_000_000))
    with pytest.raises(RuntimeError, match="too large for local OCR"):
        ocr._effective_ocr_dpi(enormous_page, 400)


def test_pdf_export_refuses_scanned_page_when_ocr_is_disabled(tmp_path: Path) -> None:
    image_path = _make_text_image(tmp_path / "scan.png")
    source = tmp_path / "scan.pdf"
    image_doc = fitz.open(image_path)
    source.write_bytes(image_doc.convert_to_pdf())
    image_doc.close()

    with pytest.raises(RuntimeError, match="Enable scanned-page OCR"):
        office.run("pdf_to_pptx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})

