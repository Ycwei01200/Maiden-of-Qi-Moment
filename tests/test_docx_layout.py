from __future__ import annotations

from pathlib import Path

import fitz
from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from clockwork_pdf.engines import office


def _text_pdf(path: Path) -> Path:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 90), "Layout rebuilt by pdf2docx", fontsize=14)
    document.save(path)
    document.close()
    return path


def test_text_pdf_uses_layout_converter(tmp_path: Path, monkeypatch) -> None:
    used = []
    real = office._pdf_to_docx_layout
    monkeypatch.setattr(office, "_pdf_to_docx_layout", lambda *args: (used.append(True), real(*args)))
    output = office.run("pdf_to_docx", [str(_text_pdf(tmp_path / "a.pdf"))], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    assert used
    assert any("Layout rebuilt by pdf2docx" in p.text for p in Document(output).paragraphs)


def test_blank_page_does_not_count_as_scanned(tmp_path: Path) -> None:
    document = fitz.open()
    document.new_page().insert_text((72, 90), "Before the blank page", fontsize=14)
    document.new_page()
    with document:
        assert not office._needs_ocr(document)


def test_layout_failure_falls_back_to_plain_extraction(tmp_path: Path, monkeypatch) -> None:
    def broken(*_args):
        raise ValueError("boom")

    monkeypatch.setattr(office, "_pdf_to_docx_layout", broken)
    messages = []
    output = office.run(
        "pdf_to_docx", [str(_text_pdf(tmp_path / "a.pdf"))], str(tmp_path / "out"),
        {"ocr_scanned_pages": False}, lambda _pct, msg: messages.append(msg),
    )[0]
    assert "Layout rebuilt by pdf2docx" in [p.text for p in Document(output).paragraphs]
    assert any("Layout rebuild failed" in m for m in messages)


def test_scanned_page_skips_layout_converter(tmp_path: Path, monkeypatch) -> None:
    scan = tmp_path / "scan.png"
    Image.new("RGB", (200, 120), (240, 240, 240)).save(scan)
    document = fitz.open()
    document.new_page().insert_text((72, 90), "Text page", fontsize=14)
    document.new_page().insert_image(fitz.Rect(72, 72, 272, 192), filename=str(scan))
    source = tmp_path / "mixed.pdf"
    document.save(source)
    document.close()

    def must_not_run(*_args):
        raise AssertionError("pdf2docx must not handle documents with scanned pages")

    monkeypatch.setattr(office, "_pdf_to_docx_layout", must_not_run)
    with fitz.open(source) as probe:
        assert office._needs_ocr(probe)
    # With OCR off the plain path reports the scanned page instead of silently dropping it.
    try:
        office.run("pdf_to_docx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})
    except RuntimeError as exc:
        assert "no extractable text" in str(exc) or "no editable text" in str(exc)
    else:
        raise AssertionError("expected the scanned page to be reported")


def test_layout_conversion_reports_each_page(tmp_path: Path) -> None:
    messages = []
    office.run(
        "pdf_to_docx", [str(_text_pdf(tmp_path / "a.pdf"))], str(tmp_path / "out"),
        {"ocr_scanned_pages": False}, lambda _pct, msg: messages.append(msg),
    )
    assert any(m.startswith("Analyzing page 1 of 1") for m in messages)
    assert any(m.startswith("Writing page 1 of 1") for m in messages)


def test_shaded_boxes_do_not_pull_headings_out_of_order(tmp_path: Path) -> None:
    document = fitz.open()
    page = document.new_page()
    y = 80
    for index in range(1, 4):
        page.insert_text((72, y), f"Heading {index}", fontsize=16)
        page.draw_rect(fitz.Rect(70, y + 30, 540, y + 64), color=None, fill=(0.9, 0.93, 0.97))
        page.insert_text((76, y + 50), f"Shaded note number {index} sits under its heading.", fontsize=11)
        y += 110
    source = tmp_path / "boxes.pdf"
    document.save(source)
    document.close()
    output = office.run("pdf_to_docx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    # Body paragraphs only: text pulled into a table would be missing here.
    flow = " | ".join(p.text for p in Document(output).paragraphs)
    marks = [flow.find(text) for i in range(1, 4) for text in (f"Heading {i}", f"Shaded note number {i}")]
    assert -1 not in marks and marks == sorted(marks)

    # The box colour is put back on the note paragraphs, not on the headings.
    shading = {
        p.text.strip(): p._p.find(qn("w:pPr")).find(qn("w:shd"))
        for p in Document(output).paragraphs if p.text.strip()
    }
    notes = [shade for text, shade in shading.items() if text.startswith("Shaded note")]
    assert len(notes) == 3 and all(shade is not None and shade.get(qn("w:fill")) == office._shaded_boxes(source)[0][1] for shade in notes)
    assert all(shade is None for text, shade in shading.items() if text.startswith("Heading"))


def test_bordered_table_is_tidied_for_word(tmp_path: Path) -> None:
    document = fitz.open()
    page = document.new_page()
    for row in range(3):
        for col in range(2):
            rect = fitz.Rect(72 + col * 200, 100 + row * 30, 272 + col * 200, 130 + row * 30)
            page.draw_rect(rect, color=(0, 0, 0), width=0.75)
            page.insert_text((rect.x0 + 6, rect.y0 + 19), f"Cell {row}-{col}", fontsize=11)
    source = tmp_path / "table.pdf"
    document.save(source)
    document.close()
    output = office.run("pdf_to_docx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    table = Document(output).tables[0]._tbl
    assert all(h.get(qn("w:hRule")) != "exact" for h in table.iter(qn("w:trHeight")))
    for side in table.iter(qn("w:tcBorders")):
        names = [child.tag.split("}")[1] for child in side]
        assert "start" not in names and "end" not in names
        for child in side:
            assert child.get(qn("w:sz")).isdigit()
            assert not child.get(qn("w:color"), "").startswith("#")
    last_row = table.findall(qn("w:tr"))[-1]
    assert all(b.find(qn("w:bottom")) is not None for b in last_row.iter(qn("w:tcBorders")))
