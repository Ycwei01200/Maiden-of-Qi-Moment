"""Operation catalog and lazy dispatch for Clockwork's local engines."""

from __future__ import annotations

import copy
from importlib import import_module
from importlib.util import find_spec
import json
import sys
from typing import Any, Callable


def _option(
    kind: str,
    label: str,
    *,
    default: Any = None,
    choices: list[Any] | None = None,
    choice_labels: dict[Any, str] | None = None,
    minimum: int | float | None = None,
    maximum: int | float | None = None,
    help_text: str | None = None,
    nullable: bool = False,
) -> dict[str, Any]:
    item: dict[str, Any] = {"type": kind, "label": label}
    if default is not None:
        item["default"] = default
    if choices is not None:
        item["choices"] = choices
    if choice_labels is not None:
        item["choice_labels"] = choice_labels
    if minimum is not None:
        item["min"] = minimum
    if maximum is not None:
        item["max"] = maximum
    if help_text:
        item["help"] = help_text
    if nullable:
        item["nullable"] = True
    return item


_PDF_PASSWORD = _option("password", "來源 PDF 密碼", help_text="僅在來源 PDF 有密碼時填寫。")
_PAGES = _option("pages", "頁碼", help_text="使用 1 起算頁碼；留空表示全部頁面。")

CATEGORIES: list[dict[str, Any]] = [
    {"id": "pdf_export", "label": "PDF 轉檔", "roman": "I", "operations": []},
    {"id": "to_pdf", "label": "轉成 PDF", "roman": "II", "operations": []},
    {"id": "pdf_images", "label": "擷取 PDF 圖片", "roman": "III", "operations": []},
    {"id": "compress", "label": "壓縮", "roman": "IV", "operations": []},
    {"id": "merge_split", "label": "合併與分割", "roman": "V", "operations": []},
    {"id": "pages", "label": "頁面整理", "roman": "VI", "operations": []},
    {"id": "ocr", "label": "OCR 文字辨識", "roman": "VII", "operations": []},
    {"id": "annotate", "label": "標記與遮蔽", "roman": "VIII", "operations": []},
    {"id": "protect", "label": "密碼保護", "roman": "IX", "operations": []},
    {"id": "images", "label": "圖片工具", "roman": "X", "operations": []},
    {"id": "advanced", "label": "進階工具", "roman": "XI", "operations": []},
    {"id": "settings", "label": "設定", "roman": "XII", "operations": []},
]


OPERATIONS: dict[str, dict[str, Any]] = {
    "pdf_to_docx": {
        "label": "PDF 轉 Word（可編輯）", "category": "pdf_export", "engine": "office",
        "extensions": [".pdf"], "options": {"ocr_scanned_pages": _option("bool", "辨識掃描頁", default=True), "ocr_language": _option("text", "OCR 語言", default="chi_tra+eng")},
    },
    "pdf_to_pptx": {
        "label": "PDF 轉 PowerPoint（可編輯）", "category": "pdf_export", "engine": "office",
        "extensions": [".pdf"], "options": {"ocr_scanned_pages": _option("bool", "辨識掃描頁", default=True), "ocr_language": _option("text", "OCR 語言", default="chi_tra+eng")},
    },
    "pdf_to_pptx_images": {
        "label": "PDF 轉 PowerPoint（每頁為圖片）", "category": "pdf_export", "engine": "office",
        "extensions": [".pdf"], "options": {},
    },
    "pdf_to_xlsx": {
        "label": "PDF 轉 Excel", "category": "pdf_export", "engine": "office",
        "extensions": [".pdf"], "options": {"ocr_scanned_pages": _option("bool", "辨識掃描頁", default=True), "ocr_language": _option("text", "OCR 語言", default="chi_tra+eng")},
    },
    "pdf_to_markdown": {
        "label": "PDF 轉 Markdown（文字擷取）", "category": "pdf_export", "engine": "pdf",
        "extensions": [".pdf"], "options": {"password": _PDF_PASSWORD},
    },
    "office_to_pdf": {
        "label": "Office 文件轉 PDF", "category": "to_pdf", "engine": "office",
        "extensions": [".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"], "options": {},
    },
    "images_to_pdf": {
        "label": "圖片合併成 PDF", "category": "to_pdf", "engine": "images",
        "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"],
        "options": {"page_size": _option("choice", "頁面大小", default="fit", choices=["fit", "a4", "letter"], choice_labels={"fit": "符合圖片", "a4": "A4", "letter": "Letter"}), "orientation": _option("choice", "方向", default="auto", choices=["auto", "portrait", "landscape"], choice_labels={"auto": "自動", "portrait": "直向", "landscape": "橫向"}), "margin_mm": _option("float", "邊界（mm）", default=0, minimum=0, maximum=100)},
    },
    "pdf_export_images": {
        "label": "PDF 頁面匯出為圖片", "category": "pdf_images", "engine": "pdf",
        "extensions": [".pdf"], "max_inputs": 1, "options": {"format": _option("choice", "圖片格式", default="png", choices=["png", "jpg"]), "dpi": _option("int", "解析度（DPI）", default=150, minimum=36, maximum=600), "pages": _PAGES, "password": _PDF_PASSWORD},
    },
    "pdf_compress": {
        "label": "PDF 壓縮", "category": "compress", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"level": _option("choice", "壓縮程度", default="balanced", choices=["high", "balanced", "strong"], choice_labels={"high": "保留較高畫質", "balanced": "平衡", "strong": "較小檔案"}), "password": _PDF_PASSWORD},
    },
    "image_compress": {
        "label": "圖片壓縮", "category": "compress", "engine": "images", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"],
        "options": {"level": _option("choice", "壓縮程度", default="balanced", choices=["high", "balanced", "strong"], choice_labels={"high": "保留較高畫質", "balanced": "平衡", "strong": "較小檔案"})},
    },
    "office_compress": {
        "label": "Office 文件壓縮", "category": "compress", "engine": "office", "extensions": [".docx", ".xlsx", ".pptx"],
        "options": {"compression_preset": _option("choice", "壓縮預設", default="balanced", choices=["high", "balanced", "strong"], choice_labels={"high": "保留較高畫質", "balanced": "平衡", "strong": "較小檔案"})},
    },
    "pdf_merge": {
        "label": "合併 PDF", "category": "merge_split", "engine": "pdf", "extensions": [".pdf"],
        "min_inputs": 2,
        "options": {"output_name": _option("text", "輸出檔名", default="merged.pdf"), "password": _PDF_PASSWORD},
    },
    "pdf_split": {
        "label": "分割 PDF", "category": "merge_split", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"mode": _option("choice", "分割方式", default="pages", choices=["pages", "chunks"], choice_labels={"pages": "每頁一個檔案", "chunks": "依頁數分組"}), "pages_per_file": _option("int", "每個檔案頁數", default=1, minimum=1), "password": _PDF_PASSWORD},
    },
    "pdf_extract_pages": {
        "label": "擷取 PDF 頁面", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"pages": _PAGES, "password": _PDF_PASSWORD},
    },
    "pdf_sort_pages": {
        "label": "重新排序 PDF 頁面", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"order": _option("pages", "新頁面順序", help_text="以逗號分隔的完整 1 起算頁碼順序，例如 3,1,2。"), "password": _PDF_PASSWORD},
    },
    "pdf_rotate": {
        "label": "旋轉 PDF 頁面", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"angle": _option("choice", "旋轉角度", default=90, choices=[90, 180, 270]), "pages": _PAGES, "password": _PDF_PASSWORD},
    },
    "pdf_crop": {
        "label": "裁切 PDF 頁面", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"margins": _option("margins", "裁切邊界（點）", default={"left": 0, "top": 0, "right": 0, "bottom": 0}, help_text="分別輸入左、上、右、下邊界；單位為 PDF 點。"), "pages": _PAGES, "password": _PDF_PASSWORD},
    },
    "pdf_page_numbers": {
        "label": "加入 PDF 頁碼", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"position": _option("choice", "位置", default="bottom-center", choices=["bottom-center", "bottom-right", "top-right"], choice_labels={"bottom-center": "下方置中", "bottom-right": "右下角", "top-right": "右上角"}), "start": _option("int", "起始頁碼", default=1, minimum=1), "font_size": _option("int", "字級（點）", default=10, minimum=4, maximum=72), "password": _PDF_PASSWORD},
    },
    "ocr_searchable_pdf": {
        "label": "建立可搜尋 PDF", "category": "ocr", "engine": "ocr", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"],
        "options": {"ocr_language": _option("text", "OCR 語言", default="chi_tra+eng")},
    },
    "ocr_text": {
        "label": "OCR 文字擷取", "category": "ocr", "engine": "ocr", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"],
        "options": {"ocr_language": _option("text", "OCR 語言", default="chi_tra+eng")},
    },
    "pdf_watermark": {
        "label": "加入 PDF 浮水印", "category": "annotate", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"text": _option("text", "浮水印文字"), "opacity": _option("float", "不透明度", default=0.25, minimum=0, maximum=1), "font_size": _option("int", "字級（點）", default=36, minimum=4, maximum=144), "rotation": _option("int", "旋轉角度", default=45, minimum=-360, maximum=360, help_text="可使用 -360 至 360 度。"), "password": _PDF_PASSWORD},
    },
    "pdf_redact": {
        "label": "遮蔽 PDF 內容", "category": "annotate", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"redactions": _option("redactions", "遮蔽區域", help_text="請指定頁碼與頁面座標；遮蔽會永久移除該區域內容。"), "password": _PDF_PASSWORD},
    },
    "pdf_encrypt": {
        "label": "為 PDF 加上密碼", "category": "protect", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"user_password": _option("password", "開啟密碼"), "owner_password": _option("password", "管理密碼"), "permissions": _option("int", "權限旗標"), "password": _PDF_PASSWORD},
    },
    "pdf_decrypt": {
        "label": "移除 PDF 密碼", "category": "protect", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"password": _option("password", "目前密碼")},
    },
    "image_resize": {
        "label": "調整圖片尺寸", "category": "images", "engine": "images", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"],
        "options": {"width": _option("int", "寬度（像素）", minimum=1, nullable=True), "height": _option("int", "高度（像素）", minimum=1, nullable=True), "scale": _option("float", "縮放比例", minimum=0.01, maximum=20, nullable=True), "keep_aspect": _option("bool", "保持長寬比", default=True)},
    },
    "image_convert": {
        "label": "轉換圖片格式", "category": "images", "engine": "images", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"],
        "options": {"format": _option("choice", "輸出格式", default="png", choices=["png", "jpg", "webp", "tiff", "bmp"])},
    },
    "pdf_compare": {
        "label": "比較兩份 PDF 文字", "category": "advanced", "engine": "pdf", "extensions": [".pdf"],
        "min_inputs": 2, "max_inputs": 2,
        "options": {"password": _PDF_PASSWORD},
    },
    "pdf_repair": {
        "label": "修復 PDF（最佳嘗試）", "category": "advanced", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"password": _PDF_PASSWORD},
    },
    "pdf_delete_pages": {
        "label": "刪除 PDF 頁面", "category": "pages", "engine": "pdf", "extensions": [".pdf"],
        "max_inputs": 1,
        "options": {"pages": _option("pages", "要刪除的頁碼", help_text="使用 1 起算頁碼；至少要保留一頁。"), "password": _PDF_PASSWORD},
    },
    "pdf_stamp_image": {
        "label": "加入圖片或簽名", "category": "annotate", "engine": "pdf", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"],
        "min_inputs": 2, "max_inputs": 2,
        "options": {"pages": _PAGES, "rect": _option("rect", "位置與大小（PDF 點）", nullable=True, help_text="可留空使用右下角預設位置。")},
    },
}


_ENGINE_MODULES = {"pdf": "clockwork_pdf.engines.pdf", "images": "clockwork_pdf.engines.images", "office": "clockwork_pdf.engines.office", "ocr": "clockwork_pdf.engines.ocr"}


def _populate_categories() -> None:
    by_category = {category["id"]: category for category in CATEGORIES}
    for category in CATEGORIES:
        category["operations"][:] = []
    for operation_id, metadata in OPERATIONS.items():
        category = by_category.get(metadata["category"])
        if category is not None:
            category["operations"].append(operation_id)


_populate_categories()


def operation_capability(operation: str) -> tuple[bool, str]:
    """Return whether the installed engine exposes this operation and why not."""
    metadata = OPERATIONS.get(operation)
    if metadata is None:
        return False, f"未知的操作：{operation}"
    module_name = _ENGINE_MODULES.get(metadata["engine"])
    if module_name is None:
        return False, f"未知的引擎：{metadata['engine']}"
    try:
        engine = import_module(module_name)
    except Exception as exc:  # engines may surface missing optional packages here
        return False, f"無法載入 {metadata['engine']} 引擎：{exc}"
    engine_operations = getattr(engine, "OPERATIONS", {})
    if operation not in engine_operations:
        return False, f"目前引擎沒有提供「{metadata['label']}」。"
    conversion_package = {
        "pdf_to_docx": ("docx", "python-docx"),
        "pdf_to_pptx": ("pptx", "python-pptx"),
        "pdf_to_pptx_images": ("pptx", "python-pptx"),
        "pdf_to_xlsx": ("openpyxl", "openpyxl"),
    }.get(operation)
    if conversion_package:
        module_name, package_name = conversion_package
        try:
            if find_spec(module_name) is None:
                return False, f"需要安裝本機 Python 套件 {package_name}。"
        except (ImportError, ValueError):
            return False, f"需要安裝本機 Python 套件 {package_name}。"
    if metadata["engine"] == "office" and operation == "office_to_pdf":
        if sys.platform != "win32":
            return False, "Office 轉 PDF 需要 Windows 與本機 Microsoft Office。"
        try:
            if find_spec("win32com") is None:
                return False, "需要安裝 pywin32，且電腦需有 Word、Excel 或 PowerPoint。"
        except (ImportError, ValueError):
            return False, "需要安裝 pywin32，且電腦需有 Word、Excel 或 PowerPoint。"
        if not office_com_apps():
            return False, "未偵測到 Word、Excel 或 PowerPoint 的 COM 註冊；請安裝 Microsoft Office。"
    if metadata["engine"] == "ocr":
        checker = getattr(engine, "get_ocr_capabilities", None)
        if callable(checker):
            status = checker()
            if not status.get("available"):
                return False, str(status.get("message") or "缺少本機 Tesseract 語言資料。")
    return True, ""


def office_com_apps() -> list[str]:
    """List Office applications registered for local COM automation."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    applications = (("Word", "Word.Application"), ("Excel", "Excel.Application"), ("PowerPoint", "PowerPoint.Application"))
    available: list[str] = []
    for label, prog_id in applications:
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{prog_id}\\CLSID"):
                available.append(label)
        except OSError:
            continue
    return available


def default_options(operation: str) -> dict[str, Any]:
    """Return a fresh options object containing only declared defaults."""
    metadata = OPERATIONS.get(operation)
    if metadata is None:
        raise ValueError(f"未知的操作：{operation}")
    result: dict[str, Any] = {}
    for key, specification in metadata.get("options", {}).items():
        if "default" in specification:
            result[key] = copy.deepcopy(specification["default"])
    return result


def _parse_page_list(value: Any, field: str) -> Any:
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        try:
            return [int(part.strip()) for part in raw.split(",") if part.strip()]
        except ValueError as exc:
            raise ValueError(f"{field} 請使用逗號分隔的 1 起算整數頁碼。") from exc
    return value


def normalize_options(operation: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply catalog defaults and coerce the few UI-friendly text forms engines do not accept."""
    metadata = OPERATIONS.get(operation)
    if metadata is None:
        raise ValueError(f"未知的操作：{operation}")
    normalized = default_options(operation)
    normalized.update(copy.deepcopy(options or {}))
    for key, specification in metadata.get("options", {}).items():
        if key not in normalized or normalized[key] is None:
            continue
        value = normalized[key]
        kind = specification["type"]
        if kind == "choice":
            choices = specification.get("choices", [])
            if value not in choices and isinstance(value, str):
                try:
                    numeric_value: Any = int(value)
                except ValueError:
                    try:
                        numeric_value = float(value)
                    except ValueError:
                        numeric_value = value
                if numeric_value in choices:
                    value = numeric_value
            if value not in choices:
                raise ValueError(f"{specification['label']} 請選擇有效項目。")
            normalized[key] = value
        elif kind == "pages":
            normalized[key] = _parse_page_list(value, specification["label"])
        elif kind == "margins":
            if isinstance(value, str):
                try:
                    values = [float(part.strip()) for part in value.split(",")]
                except ValueError as exc:
                    raise ValueError("裁切邊界請依序填寫左、上、右、下四個數字。") from exc
                if len(values) != 4:
                    raise ValueError("裁切邊界請依序填寫左、上、右、下四個數字。")
                value = dict(zip(("left", "top", "right", "bottom"), values))
            if not isinstance(value, dict):
                raise ValueError("裁切邊界必須包含 left、top、right、bottom 四個數值。")
            normalized[key] = {side: float(value.get(side, 0)) for side in ("left", "top", "right", "bottom")}
        elif kind == "redactions" and isinstance(value, str):
            try:
                normalized[key] = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("遮蔽區域請使用有效的 JSON 陣列。") from exc
        elif kind == "bool" and isinstance(value, str):
            normalized[key] = value.strip().lower() in {"1", "true", "yes", "是"}
        elif kind == "int" and isinstance(value, str) and value.strip():
            try:
                normalized[key] = int(value)
            except ValueError as exc:
                raise ValueError(f"{specification['label']} 必須是整數。") from exc
        elif kind == "float" and isinstance(value, str) and value.strip():
            try:
                normalized[key] = float(value)
            except ValueError as exc:
                raise ValueError(f"{specification['label']} 必須是數字。") from exc
    if "order" in normalized and operation == "pdf_sort_pages":
        normalized["order"] = _parse_page_list(normalized["order"], "頁面順序")
    return normalized


def execute(
    operation: str,
    inputs: list[str],
    output_dir: str,
    options: dict[str, Any] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> list[str]:
    """Dispatch one operation to its local engine without importing others."""
    metadata = OPERATIONS.get(operation)
    if metadata is None:
        raise ValueError(f"未知的操作：{operation}")
    module_name = _ENGINE_MODULES[metadata["engine"]]
    try:
        engine = import_module(module_name)
    except Exception as exc:
        raise RuntimeError(f"無法載入 {metadata['engine']} 引擎：{exc}") from exc
    supported = getattr(engine, "OPERATIONS", {})
    if operation not in supported:
        raise RuntimeError(f"此版本未實作「{metadata['label']}」，不會執行替代或近似轉換。")
    runner = getattr(engine, "run", None)
    if not callable(runner):
        raise RuntimeError(f"{metadata['engine']} 引擎沒有提供 run()。")
    input_list = list(inputs)
    minimum = int(metadata.get("min_inputs", 1))
    maximum = metadata.get("max_inputs")
    if len(input_list) < minimum or (maximum is not None and len(input_list) > int(maximum)):
        if maximum is not None and int(maximum) == minimum:
            expected = f"剛好 {minimum} 個檔案"
        elif maximum is None:
            expected = f"至少 {minimum} 個檔案"
        else:
            expected = f"{minimum} 至 {int(maximum)} 個檔案"
        raise ValueError(f"此操作需要 {expected}。")
    return runner(operation, input_list, output_dir, normalize_options(operation, options), progress=progress)

