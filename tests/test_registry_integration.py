from __future__ import annotations

from importlib import import_module
from pathlib import Path

import fitz
from PIL import Image
from docx import Document

from clockwork_pdf.registry import CATEGORIES, OPERATIONS, default_options, execute, normalize_options


def _sample_pdf(path: Path, label: str) -> None:
    document = fitz.open()
    for index in range(3):
        page = document.new_page(width=612, height=792)
        page.insert_text((36, 58), f"{label} page {index + 1}", fontsize=18)
        page.insert_text((36, 82), "Clockwork integration sample", fontsize=10)
    document.save(path)
    document.close()


def test_registry_operations_are_backed_by_real_engine_mappings() -> None:
    module_names = {
        "pdf": "clockwork_pdf.engines.pdf",
        "images": "clockwork_pdf.engines.images",
        "office": "clockwork_pdf.engines.office",
        "ocr": "clockwork_pdf.engines.ocr",
    }
    categories = {item["id"]: item for item in CATEGORIES}
    assert len(OPERATIONS) == 30
    assert len(CATEGORIES) == 12
    for operation_id, metadata in OPERATIONS.items():
        engine = import_module(module_names[metadata["engine"]])
        assert operation_id in engine.OPERATIONS
        assert metadata["category"] in categories
        assert operation_id in categories[metadata["category"]]["operations"]
        assert isinstance(metadata.get("extensions"), list)


def test_declared_defaults_are_copied_and_normalized_for_engine_contract() -> None:
    first = default_options("pdf_crop")
    first["margins"]["left"] = 9
    second = default_options("pdf_crop")
    assert second["margins"] == {"left": 0, "top": 0, "right": 0, "bottom": 0}

    assert normalize_options("pdf_rotate", {"angle": "180"})["angle"] == 180
    assert normalize_options("pdf_sort_pages", {"order": "3, 2, 1"})["order"] == [3, 2, 1]
    assert normalize_options("pdf_crop", {"margins": "1,2,3,4"})["margins"] == {
        "left": 1.0,
        "top": 2.0,
        "right": 3.0,
        "bottom": 4.0,
    }
    assert default_options("pdf_watermark")["rotation"] == 45
    assert default_options("office_compress")["compression_preset"] == "balanced"
    assert default_options("image_compress")["level"] == "balanced"
    assert "width" not in default_options("image_resize")
    assert "scale" not in default_options("image_resize")


def test_all_available_local_operations_run_with_metadata_defaults(tmp_path: Path) -> None:
    source_a = tmp_path / "sample.pdf"
    source_b = tmp_path / "sample_two.pdf"
    _sample_pdf(source_a, "first")
    _sample_pdf(source_b, "second")
    image_path = tmp_path / "stamp.png"
    Image.new("RGBA", (48, 24), (180, 80, 45, 180)).save(image_path)
    docx_path = tmp_path / "sample.docx"
    word = Document()
    word.add_paragraph("Clockwork package compression smoke test")
    word.save(docx_path)

    def run(operation: str, inputs: list[Path], overrides: dict | None = None) -> list[Path]:
        options = default_options(operation)
        options.update(overrides or {})
        output_dir = tmp_path / "outputs" / operation
        paths = execute(operation, [str(item) for item in inputs], str(output_dir), options)
        assert paths, f"{operation} returned no output"
        for result in paths:
            output = Path(result)
            assert output.is_file() and output.stat().st_size > 0, operation
            assert output.resolve() != source_a.resolve() and output.resolve() != source_b.resolve()
        return [Path(result) for result in paths]

    run("pdf_to_docx", [source_a])
    run("pdf_to_pptx", [source_a])
    run("pdf_to_pptx_images", [source_a])
    run("pdf_to_xlsx", [source_a])
    markdown = run("pdf_to_markdown", [source_a])[0]
    assert "## Page 1" in markdown.read_text(encoding="utf-8")

    run("images_to_pdf", [image_path])
    run("pdf_export_images", [source_a])
    run("pdf_compress", [source_a])
    run("image_compress", [image_path])
    run("office_compress", [docx_path])
    merged = run("pdf_merge", [source_a, source_b])[0]
    split = run("pdf_split", [source_a])
    assert len(split) == 3
    assert fitz.open(merged).page_count == 6

    extracted = run("pdf_extract_pages", [source_a], {"pages": [1, 3]})[0]
    assert fitz.open(extracted).page_count == 2
    reordered = run("pdf_sort_pages", [source_a], {"order": [3, 2, 1]})[0]
    assert "page 3" in fitz.open(reordered)[0].get_text()
    run("pdf_rotate", [source_a])
    run("pdf_crop", [source_a])
    run("pdf_page_numbers", [source_a])
    run("pdf_watermark", [source_a], {"text": "DRAFT"})
    run("pdf_redact", [source_a], {"redactions": [{"page": 1, "rect": [25, 25, 220, 66]}]})
    deleted = run("pdf_delete_pages", [source_a], {"pages": [2]})[0]
    assert fitz.open(deleted).page_count == 2
    run("pdf_stamp_image", [source_a, image_path])

    encrypted = run("pdf_encrypt", [source_a], {"user_password": "clockwork-test"})[0]
    decrypted = run("pdf_decrypt", [encrypted], {"password": "clockwork-test"})[0]
    assert fitz.open(decrypted).page_count == 3
    run("pdf_compare", [source_a, source_b])
    run("pdf_repair", [source_a])

    run("image_resize", [image_path], {"width": 32})
    run("image_convert", [image_path])
    run("ocr_searchable_pdf", [source_a])
    text = run("ocr_text", [source_a])[0]
    assert "Clockwork integration sample" in text.read_text(encoding="utf-8")

