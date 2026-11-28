from __future__ import annotations

from pathlib import Path

import fitz
from pptx import Presentation
from pptx.oxml.ns import qn

from clockwork_pdf.engines import office
from clockwork_pdf.engines.pptx_text import layout_text, office_font_name


def _span(text: str, x0: float, baseline: float, size: float = 11.0, font: str = "ArialMT", width: float | None = None) -> dict:
    width = width if width is not None else len(text) * size * 0.5
    return {
        "text": text, "font": font, "size": size, "flags": 0, "color": 0,
        "origin": (x0, baseline), "bbox": (x0, baseline - size * 0.8, x0 + width, baseline + size * 0.2),
    }


def _line(*spans: dict) -> dict:
    return {
        "spans": list(spans),
        "bbox": (
            min(span["bbox"][0] for span in spans), min(span["bbox"][1] for span in spans),
            max(span["bbox"][2] for span in spans), max(span["bbox"][3] for span in spans),
        ),
    }


def _page(*lines: dict) -> dict:
    return {"blocks": [{"type": 0, "lines": list(lines)}]}


def test_wrapped_lines_become_one_paragraph() -> None:
    data = _page(
        _line(_span("This paragraph is long enough to wrap onto", 90, 120, width=400)),
        _line(_span("a second line in the PDF.", 90, 134, width=150)),
    )
    boxes = layout_text(data)
    assert len(boxes) == 1
    assert len(boxes[0].paragraphs) == 1
    assert len(boxes[0].paragraphs[0].lines) == 2


def test_word_style_bullet_on_its_own_line_is_attached_to_item_text() -> None:
    data = _page(
        _line(_span("•", 90, 185, font="SymbolMT", width=5), _span(" ", 95, 185, width=3)),
        _line(_span("First bullet item ", 108, 185, font="Cambria", width=120)),
        _line(_span("•", 90, 204, font="SymbolMT", width=5), _span(" ", 95, 204, width=3)),
        _line(_span("Second bullet item", 108, 204, font="Cambria", width=120)),
    )
    boxes = layout_text(data)
    assert len(boxes) == 1
    paragraphs = boxes[0].paragraphs
    assert [paragraph.first.marker.char for paragraph in paragraphs] == ["•", "•"]
    assert [paragraph.first.text for paragraph in paragraphs] == ["First bullet item", "Second bullet item"]


def test_short_separate_lines_are_not_joined_into_one_paragraph() -> None:
    data = _page(
        _line(_span("1. First", 90, 120, width=50)),
        _line(_span("2. Second", 90, 136, width=55)),
    )
    paragraphs = layout_text(data)[0].paragraphs
    assert len(paragraphs) == 2


def test_zero_font_size_does_not_crash_layout() -> None:
    data = _page(
        _line(_span("Hidden", 90, 120, size=0.0, width=20)),
        _line(_span("Visible text", 90, 134, width=60)),
    )
    assert layout_text(data)


def test_font_names_are_mapped_to_office_families() -> None:
    assert office_font_name("ABCDEF+ArialMT") == "Arial"
    assert office_font_name("Calibri-Bold") == "Calibri"
    assert office_font_name("MicrosoftJhengHeiRegular") == "Microsoft JhengHei"
    assert office_font_name("MS-Gothic") == "MS Gothic"
    assert office_font_name("TimesNewRomanPSMT") == "Times New Roman"
    assert office_font_name("Wingdings-Regular") == "Wingdings"


def _bullet_pdf(path: Path) -> Path:
    document = fitz.open()
    page = document.new_page(width=720, height=405)
    page.insert_text((60, 60), "Roadmap", fontsize=28, fontname="helv")
    y = 110
    for item in ["First item", "Second item", "Third item"]:
        page.insert_text((60, y), "•", fontsize=20, fontname="helv")
        page.insert_text((85, y), item, fontsize=20, fontname="helv")
        y += 30
    page.insert_text(
        (60, 250),
        "A paragraph that is long enough that it has to wrap onto a second",
        fontsize=16, fontname="helv",
    )
    page.insert_text((60, 270), "line of text in the PDF page.", fontsize=16, fontname="helv")
    document.save(path)
    document.close()
    return path


def test_editable_pptx_groups_text_and_uses_native_bullets(tmp_path: Path) -> None:
    source = _bullet_pdf(tmp_path / "bullets.pdf")
    output = office.run("pdf_to_pptx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    slide = Presentation(output).slides[0]
    boxes = [shape for shape in slide.shapes if shape.has_text_frame]

    texts = [shape.text_frame.text for shape in boxes]
    assert "Roadmap" in texts
    # Title, bullet list and paragraph: three boxes, not one per PDF line.
    assert len(boxes) == 3

    list_box = next(shape for shape in boxes if "First item" in shape.text_frame.text)
    paragraphs = list_box.text_frame.paragraphs
    assert [paragraph.text for paragraph in paragraphs] == ["First item", "Second item", "Third item"]
    for paragraph in paragraphs:
        bullet = paragraph._p.pPr.find(qn("a:buChar"))
        assert bullet is not None and bullet.get("char") == "•"
        assert "•" not in paragraph.text

    wrapped = next(shape for shape in boxes if "paragraph" in shape.text_frame.text)
    assert len(wrapped.text_frame.paragraphs) == 1
    assert "second line of text" in wrapped.text_frame.text
