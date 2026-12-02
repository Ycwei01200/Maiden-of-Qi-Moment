"""Regression tests for the code-review fixes and engine optimizations."""

from __future__ import annotations

import inspect
import os
from io import BytesIO
from pathlib import Path

import fitz
import pytest
from PIL import Image

from clockwork_pdf import app
from clockwork_pdf.engines import _common, images, ocr, office, pdf


def _text_pdf(path: Path, *lines: str) -> Path:
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    for index, line in enumerate(lines):
        page.insert_text((72, 90 + index * 24), line, fontsize=14)
    document.save(path)
    document.close()
    return path


# ---- review finding 1: '=' text must stay literal in xlsx ---------------------

def test_xlsx_keeps_equals_prefixed_text_literal(tmp_path: Path) -> None:
    source = _text_pdf(tmp_path / "formula.pdf", "=== Summary ===", "=SUM(A1:A2)")
    output = office.run("pdf_to_xlsx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    from openpyxl import load_workbook

    sheet = load_workbook(output)["Page 1"]
    cells = [sheet.cell(row, 1) for row in (1, 2)]
    assert [cell.data_type for cell in cells] == ["s", "s"]
    assert [cell.value for cell in cells] == ["=== Summary ===", "=SUM(A1:A2)"]


# ---- finding 2: owner-only encryption opens without a password -----------------

def _owner_only_pdf(path: Path) -> Path:
    document = fitz.open()
    document.new_page().insert_text((72, 90), "Readable restricted text", fontsize=14)
    document.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="", permissions=0)
    document.close()
    return path


def test_office_export_accepts_owner_only_encrypted_pdf(tmp_path: Path) -> None:
    source = _owner_only_pdf(tmp_path / "restricted.pdf")
    probe = fitz.open(source)
    assert not probe.needs_pass
    probe.close()
    output = office.run("pdf_to_docx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    assert Path(output).stat().st_size > 0


def test_ocr_text_accepts_owner_only_encrypted_pdf(tmp_path: Path) -> None:
    source = _owner_only_pdf(tmp_path / "restricted.pdf")
    output = ocr.run("ocr_text", [str(source)], str(tmp_path / "out"), {})[0]
    assert "Readable restricted text" in Path(output).read_text(encoding="utf-8")


def test_password_protected_pdf_is_still_rejected(tmp_path: Path) -> None:
    document = fitz.open()
    document.new_page().insert_text((72, 90), "secret", fontsize=14)
    locked = tmp_path / "locked.pdf"
    document.save(locked, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    document.close()
    with pytest.raises(RuntimeError, match="encrypted"):
        office.run("pdf_to_docx", [str(locked)], str(tmp_path / "out"), {"ocr_scanned_pages": False})


# ---- finding 3: control characters ---------------------------------------------

def test_clean_text_removes_xml_illegal_characters() -> None:
    assert office._clean_text("a\x0bb\x00c\x1fd￾e") == "abcde"
    assert office._clean_text("tab\tnewline\nok") == "tab\tnewline\nok"
    assert office._clean_text(None) is None


def test_text_records_and_dict_text_are_clean() -> None:
    data = {"blocks": [{"type": 0, "lines": [{"bbox": (0, 0, 10, 10), "spans": [{"text": "x\x0by"}]}]}]}
    assert office._text_line_records(data)[0][1] == "xy"
    assert office._dict_text(data) == "xy"


def test_xlsx_and_docx_accept_text_that_contained_control_characters() -> None:
    from docx import Document
    from openpyxl import Workbook

    cleaned = office._clean_text("bad\x0bvalue")
    Document().add_paragraph(cleaned)
    Workbook().active.cell(row=1, column=1, value=cleaned)
    with pytest.raises(Exception):
        Workbook().active.cell(row=1, column=1, value="bad\x0bvalue")


# ---- finding 4: unembeddable images fall back to a rendered picture ------------

def test_docx_falls_back_to_rendered_picture_when_stream_cannot_embed(tmp_path: Path, monkeypatch) -> None:
    art = tmp_path / "art.png"
    Image.new("RGB", (120, 80), (200, 30, 30)).save(art)
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 60), "Caption", fontsize=14)
    page.insert_image(fitz.Rect(72, 100, 272, 220), filename=str(art))
    source = tmp_path / "img.pdf"
    document.save(source)
    document.close()

    original = office._add_docx_picture
    calls = {"count": 0}

    def flaky(doc, image_bytes, width_emu, emu_type):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("unsupported image stream")
        return original(doc, image_bytes, width_emu, emu_type)

    monkeypatch.setattr(office, "_add_docx_picture", flaky)
    monkeypatch.setattr(office, "_layout_converter", lambda: None)  # exercise the plain extraction path
    output = office.run("pdf_to_docx", [str(source)], str(tmp_path / "out"), {"ocr_scanned_pages": False})[0]
    from docx import Document

    assert len(Document(output).inline_shapes) == 1
    assert calls["count"] == 2


# ---- finding 5: hold_ms ---------------------------------------------------------

@pytest.mark.parametrize(
    ("value", "expected"),
    [(800, 800), (1, 1), (60000, 60000), (0, 800), (-5, 800), (60001, 800), ("abc", 800), (None, 800), (True, 800), (1200.9, 1200), (float("nan"), 800), (float("inf"), 800)],
)
def test_valid_hold_ms(value, expected) -> None:
    assert app._valid_hold_ms(value) == expected


# ---- finding 6: reverting a checkable action must not re-enter toggled ---------

def test_set_checked_silently_does_not_emit_toggled() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication

    qt_app = QApplication.instance() or QApplication([])
    action = QAction("auto")
    action.setCheckable(True)
    seen: list[bool] = []
    action.toggled.connect(seen.append)
    app._set_checked_silently(action, True)
    assert action.isChecked() and seen == []
    assert action.signalsBlocked() is False
    action.setChecked(False)
    assert seen == [False]
    del qt_app


# ---- finding 7: each user-environment value is read independently --------------

def test_tessdata_registry_value_used_when_tesseract_value_missing(monkeypatch, tmp_path: Path) -> None:
    for name in ("CLOCKWORK_TESSERACT", "CLOCKWORK_TESSDATA", "TESSDATA_PREFIX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(app, "_windows", lambda: True)
    monkeypatch.setattr(app, "_user_environment_value", lambda name: str(tmp_path) if name == "CLOCKWORK_TESSDATA" else None)
    try:
        app._apply_local_ocr_settings({})
        assert os.environ["CLOCKWORK_TESSDATA"] == str(tmp_path)
        assert "CLOCKWORK_TESSERACT" not in os.environ
    finally:
        os.environ.pop("CLOCKWORK_TESSDATA", None)  # set by the code under test, not by monkeypatch


def test_user_environment_value_missing_name_returns_none() -> None:
    if os.name != "nt":
        pytest.skip("HKCU\\Environment exists only on Windows.")
    assert app._user_environment_value("CLOCKWORK_DEFINITELY_NOT_SET_12345") is None


# ---- finding 8: MPO phone photos ------------------------------------------------

def _mpo(path: Path) -> Path:
    first = Image.new("RGB", (64, 48), (10, 120, 200))
    second = Image.new("RGB", (32, 24), (200, 120, 10))
    first.save(path, format="MPO", save_all=True, append_images=[second])
    return path


def test_mpo_photo_is_accepted_by_image_tools(tmp_path: Path) -> None:
    source = _mpo(tmp_path / "phone.jpg")
    with Image.open(source) as probe:
        assert probe.format == "MPO" and probe.n_frames == 2
    out = tmp_path / "out"
    assert images.run("image_resize", [str(source)], str(out), {"scale": 0.5})
    assert images.run("image_convert", [str(source)], str(out), {"format": "png"})
    assert images.run("image_compress", [str(source)], str(out), {"level": "balanced"})
    assert images.run("images_to_pdf", [str(source)], str(out), {})


def test_animated_gif_is_still_rejected(tmp_path: Path) -> None:
    gif = tmp_path / "anim.gif"
    frames = [Image.new("RGB", (8, 8), color).convert("P") for color in ((255, 0, 0), (0, 0, 255))]
    frames[0].save(gif, save_all=True, append_images=frames[1:])
    with pytest.raises(ValueError, match="multiple frames"):
        images.run("image_resize", [str(gif)], str(tmp_path / "out"), {"scale": 2})


# ---- finding 9: 90/270 degree watermark ------------------------------------------

@pytest.mark.parametrize("rotation", [90, 270, -90, 0, 180])
def test_watermark_right_angle_rotations_fit(tmp_path: Path, rotation: int) -> None:
    source = _text_pdf(tmp_path / "w.pdf", "body")
    output = pdf.run("pdf_watermark", [str(source)], str(tmp_path / "out"), {"text": "CONFIDENTIAL DRAFT", "font_size": 36, "rotation": rotation})[0]
    with fitz.open(output) as document:
        page = document[0]
        assert "CONFIDENTIAL" in page.get_text().replace("\n", "")
        words = [fitz.Rect(word[:4]) for word in page.get_text("words") if word[4] != "body"]
        union = fitz.Rect(words[0])
        for word in words[1:]:
            union |= word
        # The watermark is centered; before the fix the 90/270 variant hugged the left page edge.
        assert abs((union.x0 + union.x1) / 2 - 306) < 60
        assert abs((union.y0 + union.y1) / 2 - 396) < 100  # horizontal variants sit top-aligned in their box


def test_vertical_watermark_rejects_text_longer_than_page_height(tmp_path: Path) -> None:
    source = _text_pdf(tmp_path / "w.pdf", "body")
    with pytest.raises(ValueError, match="too wide"):
        pdf.run("pdf_watermark", [str(source)], str(tmp_path / "out"), {"text": "X" * 80, "font_size": 24, "rotation": 90})


# ---- finding 10: EXIF orientation must not rotate PDF images ---------------------

def test_compress_keeps_pixel_orientation_of_embedded_jpeg(tmp_path: Path) -> None:
    noise = Image.effect_noise((1600, 800), 90).convert("RGB")
    exif = Image.Exif()
    exif[0x0112] = 6
    jpeg = BytesIO()
    noise.save(jpeg, format="JPEG", quality=100, exif=exif)
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_image(fitz.Rect(20, 20, 560, 300), stream=jpeg.getvalue())
    source = tmp_path / "exif.pdf"
    document.save(source)
    xref = document[0].get_images(full=True)[0][0]
    before = document.extract_image(xref)
    document.close()
    output = pdf.run("pdf_compress", [str(source)], str(tmp_path / "out"), {"level": "high"})[0]
    with fitz.open(output) as compressed:
        after = compressed.extract_image(compressed[0].get_images(full=True)[0][0])
    assert (after["width"], after["height"]) == (before["width"], before["height"])


# ---- finding 11: duplicate rect parsing removed ---------------------------------------

def test_workbench_rect_branch_defined_once() -> None:
    from clockwork_pdf.ui import workbench

    source = inspect.getsource(workbench.Workbench._read_widget_value)
    assert source.count('if key == "rect" and isinstance(widget, QLineEdit):') == 1


# ---- optimizations --------------------------------------------------------------------

def test_engines_share_one_output_implementation() -> None:
    assert pdf._output_slot is _common.output_slot
    assert images._output_slot is _common.output_slot
    assert pdf._notify is _common.notify and images._notify is _common.notify
    assert not hasattr(office, "_unique_path") and not hasattr(ocr, "_unique_path")


def test_output_slot_is_unique_atomic_and_cleans_up(tmp_path: Path) -> None:
    with _common.output_slot(tmp_path, "a.txt") as (temp, final):
        temp.write_text("one")
    with _common.output_slot(tmp_path, "a.txt") as (temp, second):
        temp.write_text("two")
    assert final.read_text() == "one" and second.name == "a (2).txt" and second.read_text() == "two"
    with pytest.raises(RuntimeError, match="boom"):
        with _common.output_slot(tmp_path, "b.txt") as (temp, third):
            temp.write_text("x")
            raise RuntimeError("boom")
    assert not third.exists()
    assert not list(tmp_path.glob(".clockwork-*"))
    with pytest.raises(ValueError):
        with _common.output_slot(tmp_path, "../escape.txt"):
            pass


def test_office_batch_failure_removes_earlier_outputs(tmp_path: Path) -> None:
    good = _text_pdf(tmp_path / "good.pdf", "hello")
    bad = tmp_path / "bad.txt"
    bad.write_text("not a pdf")
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        office.run("pdf_to_docx", [str(good), str(bad)], str(out), {"ocr_scanned_pages": False})
    assert [p for p in out.iterdir()] == []


def test_ocr_batch_failure_removes_earlier_outputs(tmp_path: Path) -> None:
    good = _text_pdf(tmp_path / "good.pdf", "hello")
    bad = tmp_path / "bad.txt"
    bad.write_text("not a pdf")
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        ocr.run("ocr_text", [str(good), str(bad)], str(out), {})
    assert [p for p in out.iterdir()] == []


def test_office_outputs_never_overwrite_existing_files(tmp_path: Path) -> None:
    source = _text_pdf(tmp_path / "same.pdf", "hello")
    out = tmp_path / "out"
    first = office.run("pdf_to_docx", [str(source)], str(out), {"ocr_scanned_pages": False})[0]
    second = office.run("pdf_to_docx", [str(source)], str(out), {"ocr_scanned_pages": False})[0]
    assert first != second and Path(first).is_file() and Path(second).is_file()


def test_images_to_pdf_embeds_upright_jpeg_without_reencoding(tmp_path: Path) -> None:
    source = tmp_path / "photo.jpg"
    Image.effect_noise((200, 150), 60).convert("RGB").save(source, format="JPEG", quality=77)
    output = images.run("images_to_pdf", [str(source)], str(tmp_path / "out"), {})[0]
    with fitz.open(output) as document:
        embedded = document.extract_image(document[0].get_images(full=True)[0][0])
    assert embedded["image"] == source.read_bytes()


def test_images_to_pdf_still_reencodes_rotated_jpeg(tmp_path: Path) -> None:
    source = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.effect_noise((200, 100), 60).convert("RGB").save(source, format="JPEG", exif=exif)
    output = images.run("images_to_pdf", [str(source)], str(tmp_path / "out"), {})[0]
    with fitz.open(output) as document:
        embedded = document.extract_image(document[0].get_images(full=True)[0][0])
    assert (embedded["width"], embedded["height"]) == (100, 200)


def test_delete_pages_removes_selected_pages_in_one_call(tmp_path: Path) -> None:
    document = fitz.open()
    for number in range(1, 7):
        document.new_page().insert_text((72, 90), f"page-{number}", fontsize=14)
    source = tmp_path / "six.pdf"
    document.save(source)
    document.close()
    seen: list[tuple[int, str]] = []
    output = pdf.run("pdf_delete_pages", [str(source)], str(tmp_path / "out"), {"pages": [5, 2, 4]}, lambda p, m: seen.append((p, m)))[0]
    with fitz.open(output) as result:
        assert [page.get_text().strip() for page in result] == ["page-1", "page-3", "page-6"]
    assert seen and seen[-1][0] == 100


def test_office_compress_verifies_recompressed_media_by_hash(tmp_path: Path) -> None:
    from docx import Document
    from docx.shared import Inches

    picture = tmp_path / "big.png"
    Image.effect_noise((2600, 1800), 80).convert("RGB").save(picture)
    document = Document()
    document.add_picture(str(picture), width=Inches(4))
    source = tmp_path / "report.docx"
    document.save(source)
    output = office.run("office_compress", [str(source)], str(tmp_path / "out"), {"compression_preset": "strong"})[0]
    assert Path(output).stat().st_size < source.stat().st_size
    Document(output)  # the repacked package must still open


def test_hotkey_hold_ms_update_needs_no_lock() -> None:
    from clockwork_pdf.platform.hotkey import HoldTabHook

    hook = HoldTabHook(lambda: None, lambda: None, lambda: None, hold_ms=800)
    hook.set_hold_ms(1500)
    assert hook._machine.hold_ms == 1500
    assert not hasattr(hook, "_state_lock")
    with pytest.raises(ValueError):
        hook.set_hold_ms(0)


def test_vertical_watermark_accepts_large_font_and_many_lines(tmp_path: Path) -> None:
    source = _text_pdf(tmp_path / "w.pdf", "body")
    big = pdf.run("pdf_watermark", [str(source)], str(tmp_path / "a"), {"text": "DRAFT", "font_size": 144, "rotation": 90})[0]
    many = pdf.run("pdf_watermark", [str(source)], str(tmp_path / "b"), {"text": "A\nB\nC\nD\nE", "font_size": 36, "rotation": 270})[0]
    for output, expected in ((big, "DRAFT"), (many, "E")):
        with fitz.open(output) as document:
            assert expected in document[0].get_text()


# ---- OCR language routing for chi_tra+eng ------------------------------------------

class _FakePage:
    rect = fitz.Rect(0, 0, 612, 792)

    def __init__(self, chinese_pass_text: str) -> None:
        self.calls: list[tuple[str, int]] = []
        self._chinese_pass_text = chinese_pass_text

    def get_textpage_ocr(self, language, dpi, full, tessdata):
        self.calls.append((language, dpi))
        return language

    def get_text(self, kind, textpage=None):
        return self._chinese_pass_text


def test_is_chinese_page_ignores_stray_cjk_noise_on_latin_text() -> None:
    latin = "Next Generation Networking assignment " * 100 + "這是雜訊字元加上更多"
    assert ocr._is_chinese_page(latin) is False
    assert ocr._is_chinese_page("這是一頁中文文件 with a few English words") is True
    assert ocr._is_chinese_page("English words " * 80 + "中文" * 20) is True  # bilingual page, about 3% CJK
    assert ocr._is_chinese_page("標題") is False  # fewer than the minimum CJK characters
    assert ocr._is_chinese_page("") is False


def test_chi_tra_eng_routes_noisy_latin_page_to_english_model() -> None:
    page = _FakePage("English " * 300 + "雜訊字元")
    assert ocr._get_textpage_ocr(page, "chi_tra+eng") == "eng"
    assert [call[0] for call in page.calls] == ["chi_tra", "eng"]


def test_chi_tra_eng_keeps_chinese_model_for_chinese_page() -> None:
    page = _FakePage("這是一頁中文文件，內容是繁體中文。")
    assert ocr._get_textpage_ocr(page, "chi_tra+eng") == "chi_tra"
    assert [call[0] for call in page.calls] == ["chi_tra"]
