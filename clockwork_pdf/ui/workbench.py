"""Local document processing workbench for Clockwork PDF.

The registry and platform integration modules are intentionally imported only
when the window is opened or an action is taken. This keeps the UI importable
while the rest of the desktop application is still initializing.
"""

from __future__ import annotations

import importlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMargins, QRect, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices, QDragEnterEvent, QDropEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


CATEGORY_FALLBACK: list[dict[str, Any]] = [
    {"id": "pdf_export", "label": "PDF 轉檔", "roman": "I"},
    {"id": "to_pdf", "label": "轉成 PDF", "roman": "II"},
    {"id": "pdf_images", "label": "PDF 匯出圖片", "roman": "III"},
    {"id": "compress", "label": "壓縮", "roman": "IV"},
    {"id": "merge_split", "label": "合併與分割", "roman": "V"},
    {"id": "pages", "label": "頁面整理", "roman": "VI"},
    {"id": "ocr", "label": "OCR 文字辨識", "roman": "VII"},
    {"id": "annotate", "label": "標記與遮蔽", "roman": "VIII"},
    {"id": "protect", "label": "密碼保護", "roman": "IX"},
    {"id": "images", "label": "圖片工具", "roman": "X"},
    {"id": "advanced", "label": "進階工具", "roman": "XI"},
    {"id": "settings", "label": "設定", "roman": "XII"},
]

# These are also a useful fallback when the registry is still being imported.
# The registry's metadata, when present, is merged over these definitions.
FALLBACK_OPERATIONS: dict[str, dict[str, Any]] = {
    "office_to_pdf": {"label": "Office files to PDF", "category": "to_pdf", "extensions": [".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"]},
    "images_to_pdf": {"label": "Images to PDF", "category": "to_pdf", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], "options": {"page_size": {"type": "choice", "label": "頁面大小", "default": "fit", "choices": ["fit", "a4", "letter"]}, "orientation": {"type": "choice", "label": "方向", "default": "auto", "choices": ["auto", "portrait", "landscape"]}, "margin_mm": {"type": "float", "label": "邊界（mm）", "default": 0, "min": 0, "max": 50}}},
    "pdf_to_docx": {"label": "PDF 轉 Word", "category": "pdf_export", "extensions": [".pdf"]},
    "pdf_to_markdown": {"label": "PDF 轉 Markdown", "category": "pdf_export", "extensions": [".pdf"]},
    "pdf_to_pptx": {"label": "PDF to PowerPoint (editable)", "category": "pdf_export", "extensions": [".pdf"]},
    "pdf_to_pptx_images": {"label": "PDF to PowerPoint (image-only)", "category": "pdf_export", "extensions": [".pdf"]},
    "pdf_to_xlsx": {"label": "PDF to Excel", "category": "pdf_export", "extensions": [".pdf"]},
    "pdf_export_images": {"label": "Export PDF pages as images", "category": "pdf_images", "extensions": [".pdf"], "options": {"format": {"type": "choice", "label": "圖片格式", "default": "png", "choices": ["png", "jpg"]}, "dpi": {"type": "int", "label": "解析度（DPI）", "default": 150, "min": 36, "max": 600}, "pages": {"type": "pages", "label": "頁碼", "default": "", "help": "留空表示處理所有頁面。"}}},
    "pdf_compress": {"label": "Compress PDF", "category": "compress", "extensions": [".pdf"], "options": {"level": {"type": "choice", "label": "壓縮預設", "default": "balanced", "choices": [{"label": "High quality", "value": "high"}, {"label": "Balanced", "value": "balanced"}, {"label": "Smallest file", "value": "strong"}]}}},
    "office_compress": {"label": "Compress Office file", "category": "compress", "extensions": [".docx", ".xlsx", ".pptx"], "options": {"compression_preset": {"type": "choice", "label": "壓縮預設", "default": "balanced", "choices": ["high", "balanced", "strong"]}}},
    "image_compress": {"label": "壓縮圖片", "category": "compress", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], "options": {"level": {"type": "choice", "label": "壓縮程度", "default": "balanced", "choices": ["high", "balanced", "strong"]}}},
    "pdf_merge": {"label": "Merge PDFs", "category": "merge_split", "extensions": [".pdf"], "options": {"output_name": {"type": "text", "label": "Output name", "default": "", "help": "Optional. The engine will choose a unique name when left blank."}}},
    "pdf_split": {"label": "Split PDF", "category": "merge_split", "extensions": [".pdf"], "options": {"mode": {"type": "choice", "label": "分割方式", "default": "pages", "choices": [{"label": "One file per page", "value": "pages"}, {"label": "Groups of pages", "value": "chunks"}]}, "pages_per_file": {"type": "int", "label": "每個檔案頁數", "default": 1, "min": 1, "max": 10000}}},
    "pdf_extract_pages": {"label": "擷取 PDF 頁面", "category": "merge_split", "extensions": [".pdf"], "options": {"pages": {"type": "pages", "label": "擷取頁碼", "default": "", "required": True, "help": "例如：1, 3-5, 8。"}}},
    "pdf_delete_pages": {"label": "刪除 PDF 頁面", "category": "pages", "extensions": [".pdf"], "options": {"pages": {"type": "pages", "label": "要刪除的頁碼", "default": "", "required": True, "help": "例如：1, 3-5。"}}},
    "pdf_stamp_image": {"label": "加入圖片或簽名", "category": "annotate", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], "min_inputs": 2, "max_inputs": 2, "options": {"pages": {"type": "pages", "label": "頁碼", "default": "", "help": "留空表示所有頁面。"}, "rect": {"type": "rect", "label": "位置與大小（PDF 點）", "default": None, "help": "留空使用右下角預設位置。"}}},
    "pdf_sort_pages": {"label": "Reorder pages", "category": "pages", "extensions": [".pdf"], "options": {"order": {"type": "pages", "label": "新頁面順序", "default": "", "required": True, "help": "Enter every page number in its new order, for example: 3, 1, 2."}}},
    "pdf_rotate": {"label": "Rotate pages", "category": "pages", "extensions": [".pdf"], "options": {"angle": {"type": "choice", "label": "旋轉角度", "default": 90, "choices": [90, 180, 270]}, "pages": {"type": "pages", "label": "頁碼", "default": "", "help": "Leave empty to rotate every page."}}},
    "pdf_crop": {"label": "Crop page margins", "category": "pages", "extensions": [".pdf"], "options": {"margins": {"type": "margins", "label": "裁切邊界（點）", "default": {"left": 24, "top": 24, "right": 24, "bottom": 24}, "min": 0, "max": 1000}, "pages": {"type": "pages", "label": "頁碼", "default": "", "help": "Leave empty to crop every page."}}},
    "ocr_searchable_pdf": {"label": "建立可搜尋 PDF", "category": "ocr", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"], "options": {"ocr_scanned_pages": {"type": "bool", "label": "辨識掃描頁", "default": True}, "ocr_language": {"type": "text", "label": "OCR 語言", "default": "chi_tra+eng", "help": "Tesseract 語言代碼，例如 eng 或 chi_tra+eng。"}}},
    "ocr_text": {"label": "OCR 文字擷取", "category": "ocr", "extensions": [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"], "options": {"ocr_scanned_pages": {"type": "bool", "label": "辨識掃描頁", "default": True}, "ocr_language": {"type": "text", "label": "OCR 語言", "default": "chi_tra+eng"}}},
    "pdf_watermark": {"label": "Add text watermark", "category": "annotate", "extensions": [".pdf"], "options": {"text": {"type": "text", "label": "浮水印文字", "default": "DRAFT", "required": True}, "opacity": {"type": "float", "label": "Opacity", "default": 0.25, "min": 0.05, "max": 1.0, "step": 0.05}, "font_size": {"type": "int", "label": "字級（點）", "default": 42, "min": 6, "max": 240}, "rotation": {"type": "int", "label": "Rotation (degrees)", "default": 45, "min": -360, "max": 360}}},
    "pdf_page_numbers": {"label": "Add page numbers", "category": "annotate", "extensions": [".pdf"], "options": {"position": {"type": "choice", "label": "Position", "default": "bottom-center", "choices": ["bottom-center", "bottom-right", "top-right"]}, "start": {"type": "int", "label": "起始頁碼", "default": 1, "min": 1, "max": 100000}, "font_size": {"type": "int", "label": "字級（點）", "default": 10, "min": 6, "max": 72}}},
    "pdf_redact": {"label": "Redact rectangles", "category": "annotate", "extensions": [".pdf"], "options": {"redactions": {"type": "redactions", "label": "Redaction rectangles", "default": [], "required": True, "help": "Enter page number and rectangle coordinates in PDF points (x0, y0, x1, y1)."}}},
    "pdf_encrypt": {"label": "Encrypt PDF", "category": "protect", "extensions": [".pdf"], "options": {"user_password": {"type": "password", "label": "開啟密碼", "default": "", "required": True}, "owner_password": {"type": "password", "label": "管理密碼", "default": ""}, "permissions": {"type": "int", "label": "Permissions value", "default": 0, "min": 0, "max": 2147483647}}},
    "pdf_decrypt": {"label": "Remove PDF password", "category": "protect", "extensions": [".pdf"], "options": {"password": {"type": "password", "label": "目前密碼", "default": "", "required": True}}},
    "image_resize": {"label": "Resize images", "category": "images", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], "options": {"width": {"type": "int", "label": "寬度（像素）", "default": 1600, "min": 1, "max": 100000}, "height": {"type": "int", "label": "高度（像素）", "default": 1200, "min": 1, "max": 100000}, "scale": {"type": "float", "label": "Scale", "default": 1.0, "min": 0.01, "max": 20}, "keep_aspect": {"type": "bool", "label": "保持長寬比", "default": True}}},
    "image_convert": {"label": "Convert image format", "category": "images", "extensions": [".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], "options": {"format": {"type": "choice", "label": "輸出格式", "default": "png", "choices": ["png", "jpg", "webp", "tiff", "bmp"]}}},
    "pdf_compare": {"label": "Compare two PDFs", "category": "advanced", "extensions": [".pdf"], "min_inputs": 2, "max_inputs": 2},
    "pdf_repair": {"label": "Repair PDF", "category": "advanced", "extensions": [".pdf"], "min_inputs": 1, "max_inputs": 1},
}


OPERATION_LABELS = {
    "pdf_to_docx": "PDF 轉 Word（可編輯）",
    "pdf_to_pptx": "PDF 轉 PowerPoint（可編輯）",
    "pdf_to_pptx_images": "PDF 轉 PowerPoint（每頁為圖片）",
    "pdf_to_xlsx": "PDF 轉 Excel",
    "pdf_to_markdown": "PDF 轉 Markdown（文字擷取）",
    "office_to_pdf": "Office 文件轉 PDF",
    "images_to_pdf": "圖片合併成 PDF",
    "pdf_export_images": "PDF 頁面匯出為圖片",
    "pdf_compress": "PDF 壓縮",
    "image_compress": "圖片壓縮",
    "office_compress": "Office 文件壓縮",
    "pdf_merge": "合併 PDF",
    "pdf_split": "分割 PDF",
    "pdf_extract_pages": "擷取 PDF 頁面",
    "pdf_sort_pages": "重新排序 PDF 頁面",
    "pdf_rotate": "旋轉 PDF 頁面",
    "pdf_crop": "裁切 PDF 頁面",
    "pdf_page_numbers": "加入 PDF 頁碼",
    "pdf_delete_pages": "刪除 PDF 頁面",
    "ocr_searchable_pdf": "建立可搜尋 PDF",
    "ocr_text": "OCR 文字擷取",
    "pdf_watermark": "加入 PDF 浮水印",
    "pdf_redact": "永久遮蔽 PDF 內容",
    "pdf_stamp_image": "加入圖片或簽名圖",
    "pdf_encrypt": "為 PDF 加上密碼",
    "pdf_decrypt": "移除 PDF 密碼",
    "image_resize": "調整圖片尺寸",
    "image_convert": "轉換圖片格式",
    "pdf_compare": "比較兩份 PDF 文字",
    "pdf_repair": "嘗試修復 PDF",
}

OPTION_LABELS = {
    "ocr_scanned_pages": "辨識掃描頁",
    "ocr_language": "OCR 語言",
    "format": "輸出格式",
    "dpi": "解析度（DPI）",
    "pages": "頁碼",
    "password": "來源 PDF 密碼",
    "level": "壓縮程度",
    "compression_preset": "壓縮預設",
    "quality": "品質",
    "output_name": "輸出檔名",
    "mode": "分割方式",
    "pages_per_file": "每個檔案頁數",
    "order": "新頁面順序",
    "angle": "旋轉角度",
    "margins": "裁切邊界（點）",
    "position": "位置",
    "start": "起始頁碼",
    "text": "文字內容",
    "opacity": "不透明度",
    "font_size": "字級（點）",
    "rotation": "旋轉角度",
    "redactions": "遮蔽區域",
    "user_password": "開啟密碼",
    "owner_password": "管理密碼",
    "permissions": "允許的操作",
    "width": "寬度（像素）",
    "height": "高度（像素）",
    "scale": "縮放比例",
    "keep_aspect": "保持長寬比",
    "page_size": "頁面大小",
    "orientation": "方向",
    "margin_mm": "邊界（mm）",
    "rect": "位置與大小（PDF 點）",
}

OPTION_HELP = {
    "ocr_language": "Tesseract 語言代碼，可輸入 eng 或 chi_tra+eng。",
    "pages": "使用從 1 開始的頁碼，例如 1, 3-5；留空表示所有頁面（若此操作需要指定頁面，則不可留空）。",
    "order": "請列出每一頁的新順序，使用從 1 開始的頁碼，例如 3, 1, 2。",
    "margins": "分別輸入左、上、右、下邊界；單位為 PDF 點。",
    "output_name": "留空時由引擎建立不重複的輸出檔名。",
    "password": "來源 PDF 有密碼時填寫。密碼會在本機使用。",
    "redactions": "輸入頁碼與頁面座標；套用後會永久移除該區域內容。",
    "permissions": "未勾選的動作會在加密後的 PDF 中受到限制。",
    "rect": "留空使用右下角預設位置；或輸入 x0、y0、x1、y1，單位為 PDF 點。",
}


CATEGORY_OPERATIONS: dict[str, list[str]] = {
    "pdf_export": ["pdf_to_docx", "pdf_to_pptx", "pdf_to_pptx_images", "pdf_to_xlsx"],
    "to_pdf": ["office_to_pdf", "images_to_pdf"],
    "pdf_images": ["pdf_export_images"],
    "compress": ["pdf_compress", "office_compress", "image_compress"],
    "merge_split": ["pdf_merge", "pdf_split", "pdf_extract_pages"],
    "pages": ["pdf_sort_pages", "pdf_rotate", "pdf_crop", "pdf_delete_pages"],
    "ocr": ["ocr_searchable_pdf", "ocr_text"],
    "annotate": ["pdf_watermark", "pdf_page_numbers", "pdf_redact", "pdf_stamp_image"],
    "protect": ["pdf_encrypt", "pdf_decrypt"],
    "images": ["image_resize", "image_convert"],
    "advanced": ["pdf_compare", "pdf_repair"],
}


class _DropListWidget(QListWidget):
    """Reorderable input list that also accepts files dragged from the desktop."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        paths = [url.toLocalFile() for url in urls if url.isLocalFile() and url.toLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class _JobThread(QThread):
    progress_update = Signal(int, str)
    succeeded = Signal(list)
    failed = Signal(str)

    def __init__(self, execute_callable: Any, operation: str, inputs: list[str], output_dir: str, options: dict[str, Any]) -> None:
        super().__init__()
        self._execute = execute_callable
        self._operation = operation
        self._inputs = inputs
        self._output_dir = output_dir
        self._options = options

    def run(self) -> None:
        try:
            def progress(percent: int = 0, message: str = "") -> None:
                try:
                    number = max(0, min(100, int(percent)))
                except (TypeError, ValueError):
                    number = 0
                self.progress_update.emit(number, str(message or "處理中…"))

            result = self._execute(self._operation, self._inputs, self._output_dir, self._options, progress)
            self.succeeded.emit([str(path) for path in (result or [])])
        except Exception as exc:  # surfaced in the page so the user can act on it
            self.failed.emit(f"{type(exc).__name__}: {exc}")


def _project_module(suffix: str):
    root = (__package__ or "clockwork_pdf.ui").rsplit(".ui", 1)[0]
    return importlib.import_module(f"{root}.{suffix}")


def _load_branding_artwork() -> tuple[QIcon, QPixmap]:
    try:
        branding = _project_module("branding")
        return branding.get_app_icon(), branding.get_app_pixmap(58)
    except (ImportError, AttributeError, FileNotFoundError, RuntimeError):
        # Keep source previews usable if packaged artwork has not been staged.
        return QIcon(), QPixmap()


def _normalize_options(raw_options: Any) -> dict[str, dict[str, Any]]:
    if not raw_options:
        return {}
    if isinstance(raw_options, dict):
        items = raw_options.items()
    elif isinstance(raw_options, list):
        items = ((item.get("key", item.get("name", "")), item) for item in raw_options if isinstance(item, dict))
    else:
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for key, spec in items:
        if not key:
            continue
        if isinstance(spec, str):
            spec = {"type": spec}
        elif not isinstance(spec, dict):
            spec = {}
        normalized[str(key)] = dict(spec)
    return normalized


def _parse_pages(text: str) -> list[int]:
    value = text.strip()
    if not value:
        return []
    result: list[int] = []
    for token in value.split(","):
        token = token.strip()
        if not token:
            continue
        match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", token)
        if match:
            first, last = int(match.group(1)), int(match.group(2))
            if first < 1 or last < 1 or last < first:
                raise ValueError(f"Invalid page range: {token}")
            result.extend(range(first, last + 1))
        else:
            if not token.isdigit() or int(token) < 1:
                raise ValueError(f"Invalid page number: {token}")
            result.append(int(token))
    # Keep user order, but remove repeated page numbers.
    return list(dict.fromkeys(result))


def _pretty_size(size: int | None) -> str:
    if size is None:
        return "Size unavailable"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _file_size(path: str) -> int | None:
    try:
        return Path(path).stat().st_size
    except OSError:
        return None


def _panel() -> QFrame:
    frame = QFrame()
    frame.setProperty("panel", "true")
    return frame


def _hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet("background: #332d27; border: 0;")
    return line


class Workbench(QMainWindow):
    """Full local processing page. Closing the window hides it for tray use."""

    hold_threshold_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Clockwork PDF — 工作台")
        # Keep the real content floor small enough for laptop screens and let
        # the scrollable work areas absorb tighter available geometry.
        self.setMinimumSize(560, 320)
        self.resize(1160, 700)
        self.setAcceptDrops(True)
        self._open_generation = 0
        self._has_been_positioned = False
        self._invocation_screen = None
        self._watched_screen_ids: set[int] = set()
        self._window_screen_connected = False
        self._active_category = "pdf_export"
        self._categories = [dict(item) for item in CATEGORY_FALLBACK]
        self._operations: dict[str, dict[str, Any]] = dict(FALLBACK_OPERATIONS)
        self._registry_module: Any | None = None
        self._registry_ready = False
        self._worker: _JobThread | None = None
        self._field_widgets: dict[str, QWidget] = {}
        self._history: list[dict[str, Any]] = []
        self._last_output_dir = ""
        self._last_output_paths: list[str] = []
        self._current_schema: dict[str, dict[str, Any]] = {}
        self._last_job_state = "idle"
        self._app_icon, self._brand_pixmap = _load_branding_artwork()
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)
        self._config = self._load_config()
        self._history = self._load_history()

        self._build_shell()
        self._refresh_registry()
        self._select_category("pdf_export", refresh=False)
        self._populate_history()
        self._sync_run_button()

    # ---- lazy integrations -------------------------------------------------

    def _get_registry(self):
        if self._registry_module is not None:
            return self._registry_module
        module = _project_module("registry")
        self._registry_module = module
        return module

    def _get_platform(self):
        return _project_module("platform.integration")

    def _refresh_registry(self) -> bool:
        try:
            module = self._get_registry()
            categories = getattr(module, "CATEGORIES", None)
            operations = getattr(module, "OPERATIONS", None)
            if isinstance(categories, list) and categories:
                normalized = [dict(item) for item in categories if isinstance(item, dict) and item.get("id") != "settings"]
                settings_item = next((item for item in CATEGORY_FALLBACK if item["id"] == "settings"), None)
                if settings_item and not any(item.get("id") == "settings" for item in normalized):
                    normalized.append(dict(settings_item))
                self._categories = normalized or [dict(item) for item in CATEGORY_FALLBACK]
            if isinstance(operations, dict):
                self._operations = {**FALLBACK_OPERATIONS, **{str(key): dict(value) for key, value in operations.items() if isinstance(value, dict)}}
            self._registry_ready = callable(getattr(module, "execute", None))
        except (ImportError, ModuleNotFoundError, AttributeError):
            self._registry_ready = False
        if hasattr(self, "category_layout"):
            self._populate_categories()
            self._populate_operations()
        return self._registry_ready

    def _load_config(self) -> dict[str, Any]:
        try:
            config = self._get_platform().load_config()
            if isinstance(config, dict):
                return dict(config)
        except Exception:
            pass
        settings = QApplication.instance()
        if settings is not None:
            from PySide6.QtCore import QSettings

            stored = QSettings("Clockwork", "Clockwork PDF")
            return {"autostart": stored.value("autostart", True, type=bool), "hold_ms": stored.value("hold_ms", 800, type=int)}
        return {"autostart": True, "hold_ms": 800}

    def _save_config(self, **updates: Any) -> None:
        self._config.update(updates)
        try:
            platform = self._get_platform()
            config = platform.load_config()
            if not isinstance(config, dict):
                config = {}
            config.update(self._config)
            config.update(updates)
            platform.save_config(config)
            self._config = config
            return
        except Exception:
            from PySide6.QtCore import QSettings

            stored = QSettings("Clockwork", "Clockwork PDF")
            for key, value in {**self._config, **updates}.items():
                stored.setValue(key, value)

    def _load_history(self) -> list[dict[str, Any]]:
        try:
            history = self._get_platform().load_history()
            if isinstance(history, list):
                return [dict(row) for row in history if isinstance(row, dict)]
        except Exception:
            pass
        from PySide6.QtCore import QSettings

        stored = QSettings("Clockwork", "Clockwork PDF")
        history = stored.value("history", [])
        if isinstance(history, list):
            return [dict(row) for row in history if isinstance(row, dict)]
        return []

    def _save_history(self) -> None:
        self._history = self._history[:10]
        try:
            self._get_platform().save_history(self._history)
            return
        except Exception:
            from PySide6.QtCore import QSettings

            QSettings("Clockwork", "Clockwork PDF").setValue("history", self._history)

    # ---- widget construction ----------------------------------------------

    def _build_shell(self) -> None:
        root = QWidget()
        root.setObjectName("workbenchRoot")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 21, 15, 14)
        side_layout.setSpacing(7)

        brand_row = QHBoxLayout()
        brand_mark = QLabel()
        brand_mark.setObjectName("brandCharacter")
        brand_mark.setFixedSize(58, 58)
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if self._brand_pixmap.isNull():
            brand_mark.setText("XII")
            brand_mark.setObjectName("brandRoman")
        else:
            brand_mark.setPixmap(self._brand_pixmap)
            brand_mark.setToolTip("Clockwork PDF")
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        brand_name = QLabel("CLOCKWORK")
        brand_name.setObjectName("brandName")
        brand_name.setStyleSheet("font-size: 11pt; font-weight: 700; letter-spacing: 0.5px;")
        brand_caption = QLabel("本機文件工具")
        brand_caption.setObjectName("brandCaption")
        brand_text.addWidget(brand_name)
        brand_text.addWidget(brand_caption)
        brand_row.addWidget(brand_mark, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addSpacing(9)
        brand_row.addLayout(brand_text, 1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(18)
        section_label = QLabel("工作台")
        section_label.setObjectName("sectionEyebrow")
        section_label.setContentsMargins(6, 0, 0, 2)
        side_layout.addWidget(section_label)

        category_scroller = QScrollArea()
        category_scroller.setObjectName("categoryScroller")
        category_scroller.setWidgetResizable(True)
        category_scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        category_scroller.setFrameShape(QFrame.Shape.NoFrame)
        category_scroller.setMinimumHeight(0)
        category_content = QWidget()
        category_content.setObjectName("categoryScrollContent")
        self.category_layout = QVBoxLayout()
        self.category_layout.setContentsMargins(0, 0, 0, 0)
        self.category_layout.setSpacing(3)
        category_content.setLayout(self.category_layout)
        category_scroller.setWidget(category_content)
        self.category_scroller = category_scroller
        side_layout.addWidget(category_scroller, 1)
        side_divider = _hline()
        side_layout.addWidget(side_divider)
        local_label = QLabel("檔案只在這部裝置處理")
        local_label.setObjectName("subtleText")
        local_label.setWordWrap(True)
        local_label.setContentsMargins(4, 5, 0, 0)
        side_layout.addWidget(local_label)

        main_area = QWidget()
        main_area.setObjectName("mainArea")
        main_layout = QVBoxLayout(main_area)
        main_layout.setContentsMargins(27, 17, 26, 10)
        main_layout.setSpacing(10)
        header = QWidget()
        header.setObjectName("topBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 8)
        header_layout.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.page_title = QLabel("PDF 轉檔")
        self.page_title.setObjectName("pageTitle")
        self.page_subtitle = QLabel("將 PDF 轉成可繼續編輯的文件。")
        self.page_subtitle.setObjectName("pageSubtitle")
        title_col.addWidget(self.page_title)
        title_col.addWidget(self.page_subtitle)
        header_layout.addLayout(title_col, 1)
        local_badge = QLabel("●  僅限本機")
        local_badge.setStyleSheet("color: #c3985f; background: #2a211a; border: 1px solid #59412c; border-radius: 10px; padding: 7px 10px; font-size: 8pt; font-weight: 700; letter-spacing: 1px;")
        header_layout.addWidget(local_badge, 0, Qt.AlignmentFlag.AlignTop)
        main_layout.addWidget(header)

        self.stack = QStackedWidget()
        self.operations_page = QWidget()
        self.settings_page = QWidget()
        self._build_operations_page()
        self._build_settings_page()
        self.stack.addWidget(self.operations_page)
        self.stack.addWidget(self.settings_page)
        main_layout.addWidget(self.stack, 1)

        status_bar = self.statusBar()
        status_bar.setSizeGripEnabled(False)
        status_bar.showMessage("所有檔案都在本機處理，來源檔案會保留。")

        root_layout.addWidget(sidebar)
        root_layout.addWidget(main_area, 1)
        self.setCentralWidget(root)

    def _build_operations_page(self) -> None:
        page_layout = QHBoxLayout(self.operations_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(15)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)
        self.operations_splitter = splitter
        splitter.addWidget(self._build_work_area())
        splitter.addWidget(self._build_output_area())
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([760, 340])
        page_layout.addWidget(splitter)

    def _build_work_area(self) -> QWidget:
        area = QWidget()
        outer = QVBoxLayout(area)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(11)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(1, 1, 7, 3)
        layout.setSpacing(12)

        self.input_panel = _panel()
        input_layout = QVBoxLayout(self.input_panel)
        input_layout.setContentsMargins(16, 13, 16, 14)
        input_layout.setSpacing(9)
        top = QHBoxLayout()
        top_labels = QVBoxLayout()
        title = QLabel("來源檔案")
        title.setObjectName("sectionTitle")
        self.input_count = QLabel("0 個檔案")
        self.input_count.setObjectName("subtleText")
        top_labels.addWidget(title)
        top_labels.addWidget(self.input_count)
        top.addLayout(top_labels, 1)
        self.add_files_button = QPushButton("＋  加入檔案")
        self.add_files_button.clicked.connect(self._choose_files)
        top.addWidget(self.add_files_button)
        self.remove_files_button = QPushButton("移除")
        self.remove_files_button.setObjectName("quietButton")
        self.remove_files_button.clicked.connect(self._remove_selected)
        top.addWidget(self.remove_files_button)
        input_layout.addLayout(top)
        self.input_list = _DropListWidget()
        self.input_list.setMinimumHeight(128)
        self.input_list.setMaximumHeight(210)
        self.input_list.files_dropped.connect(self._add_files)
        self.input_list.model().rowsMoved.connect(self._files_changed)
        self.input_list.model().rowsInserted.connect(self._files_changed)
        self.input_list.model().rowsRemoved.connect(self._files_changed)
        input_layout.addWidget(self.input_list)
        footer = QHBoxLayout()
        footer_hint = QLabel("拖放檔案至此 · 拖曳列項目以調整順序")
        footer_hint.setObjectName("subtleText")
        footer.addWidget(footer_hint, 1)
        self.move_up_button = QPushButton("↑")
        self.move_up_button.setFixedWidth(34)
        self.move_up_button.setToolTip("將選取的檔案上移")
        self.move_up_button.clicked.connect(lambda: self._move_selected(-1))
        self.move_down_button = QPushButton("↓")
        self.move_down_button.setFixedWidth(34)
        self.move_down_button.setToolTip("將選取的檔案下移")
        self.move_down_button.clicked.connect(lambda: self._move_selected(1))
        footer.addWidget(self.move_up_button)
        footer.addWidget(self.move_down_button)
        input_layout.addLayout(footer)
        layout.addWidget(self.input_panel)

        self.operation_panel = _panel()
        operation_layout = QVBoxLayout(self.operation_panel)
        operation_layout.setContentsMargins(16, 13, 16, 15)
        operation_layout.setSpacing(10)
        operation_head = QHBoxLayout()
        operation_title = QLabel("處理方式")
        operation_title.setObjectName("sectionTitle")
        operation_head.addWidget(operation_title, 1)
        self.operation_count = QLabel("")
        self.operation_count.setObjectName("subtleText")
        operation_head.addWidget(self.operation_count)
        operation_layout.addLayout(operation_head)
        self.operation_combo = QComboBox()
        self.operation_combo.setMinimumHeight(40)
        self.operation_combo.currentIndexChanged.connect(self._operation_changed)
        operation_layout.addWidget(self.operation_combo)
        self.operation_description = QLabel("")
        self.operation_description.setObjectName("mutedText")
        self.operation_description.setWordWrap(True)
        operation_layout.addWidget(self.operation_description)
        operation_layout.addWidget(_hline())
        options_label = QLabel("選項")
        options_label.setObjectName("sectionEyebrow")
        operation_layout.addWidget(options_label)
        self.options_scroll = QScrollArea()
        self.options_scroll.setWidgetResizable(True)
        self.options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.options_scroll.setMinimumHeight(115)
        self.options_scroll.setMaximumHeight(315)
        self.options_body = QWidget()
        self.options_layout = QFormLayout(self.options_body)
        self.options_layout.setContentsMargins(0, 1, 4, 1)
        self.options_layout.setHorizontalSpacing(16)
        self.options_layout.setVerticalSpacing(10)
        self.options_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.options_scroll.setWidget(self.options_body)
        operation_layout.addWidget(self.options_scroll)
        layout.addWidget(self.operation_panel)
        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        return area

    def _build_output_area(self) -> QWidget:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)

        destination = _panel()
        dest_layout = QVBoxLayout(destination)
        dest_layout.setContentsMargins(15, 14, 15, 15)
        dest_layout.setSpacing(9)
        dest_title = QLabel("輸出資料夾")
        dest_title.setObjectName("sectionTitle")
        dest_layout.addWidget(dest_title)
        dest_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit(str(Path.home() / "Clockwork Output"))
        self.output_dir_edit.setPlaceholderText("選擇處理結果的儲存位置")
        self.output_dir_edit.setCursorPosition(0)
        self.output_dir_edit.setToolTip(self.output_dir_edit.text())
        self.output_dir_edit.textChanged.connect(self._output_dir_changed)
        dest_row.addWidget(self.output_dir_edit, 1)
        browse = QPushButton("瀏覽")
        browse.clicked.connect(self._choose_output_dir)
        dest_row.addWidget(browse)
        dest_layout.addLayout(dest_row)
        dest_note = QLabel("新檔案會儲存在此處，來源檔案會保留原位。")
        dest_note.setObjectName("subtleText")
        dest_note.setWordWrap(True)
        dest_layout.addWidget(dest_note)
        self.start_button = QPushButton("開始處理   ›")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setMinimumHeight(44)
        self.start_button.clicked.connect(self._start_operation)
        dest_layout.addSpacing(3)
        dest_layout.addWidget(self.start_button)
        layout.addWidget(destination)

        progress_panel = _panel()
        progress_layout = QVBoxLayout(progress_panel)
        progress_layout.setContentsMargins(15, 13, 15, 14)
        progress_layout.setSpacing(8)
        progress_head = QHBoxLayout()
        progress_title = QLabel("處理進度")
        progress_title.setObjectName("sectionTitle")
        progress_head.addWidget(progress_title, 1)
        self.progress_percent = QLabel("待命")
        self.progress_percent.setObjectName("sectionEyebrow")
        progress_head.addWidget(self.progress_percent)
        progress_layout.addLayout(progress_head)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        progress_layout.addWidget(self.progress_bar)
        self.progress_message = QLabel("選擇處理方式並加入來源檔案。")
        self.progress_message.setObjectName("statusText")
        self.progress_message.setWordWrap(True)
        progress_layout.addWidget(self.progress_message)
        self.result_summary = QLabel("尚無處理結果")
        self.result_summary.setObjectName("sizeSummary")
        self.result_summary.setWordWrap(True)
        progress_layout.addWidget(self.result_summary)
        self.error_banner = QLabel("")
        self.error_banner.setObjectName("errorText")
        self.error_banner.setWordWrap(True)
        self.error_banner.hide()
        progress_layout.addWidget(self.error_banner)
        self.results_list = QListWidget()
        self.results_list.setMinimumHeight(100)
        self.results_list.setMaximumHeight(172)
        self.results_list.itemDoubleClicked.connect(self._open_result_item)
        progress_layout.addWidget(self.results_list)
        result_buttons = QHBoxLayout()
        self.open_output_button = QPushButton("開啟檔案")
        self.open_output_button.setEnabled(False)
        self.open_output_button.clicked.connect(self._open_selected_result)
        result_buttons.addWidget(self.open_output_button)
        self.open_folder_button = QPushButton("開啟資料夾")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self._open_output_folder)
        result_buttons.addWidget(self.open_folder_button)
        progress_layout.addLayout(result_buttons)
        layout.addWidget(progress_panel)

        history_panel = _panel()
        history_layout = QVBoxLayout(history_panel)
        history_layout.setContentsMargins(15, 12, 15, 12)
        history_layout.setSpacing(8)
        history_head = QHBoxLayout()
        history_title = QLabel("最近處理")
        history_title.setObjectName("sectionTitle")
        history_head.addWidget(history_title, 1)
        history_hint = QLabel("本機記錄")
        history_hint.setObjectName("subtleText")
        history_head.addWidget(history_hint)
        history_layout.addLayout(history_head)
        self.history_list = QListWidget()
        self.history_list.setMinimumHeight(95)
        self.history_list.setMaximumHeight(150)
        self.history_list.itemDoubleClicked.connect(self._open_history_item)
        history_layout.addWidget(self.history_list)
        history_note = QLabel("按兩下已完成的項目即可開啟結果。")
        history_note.setObjectName("subtleText")
        history_layout.addWidget(history_note)
        layout.addWidget(history_panel, 1)
        area.setWidget(content)
        return area

    def _build_settings_page(self) -> None:
        outer = QVBoxLayout(self.settings_page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(1, 1, 8, 3)
        layout.setSpacing(13)

        startup_panel = _panel()
        startup_layout = QVBoxLayout(startup_panel)
        startup_layout.setContentsMargins(19, 17, 19, 18)
        startup_layout.setSpacing(13)
        eyebrow = QLabel("登入啟動")
        eyebrow.setObjectName("sectionEyebrow")
        startup_layout.addWidget(eyebrow)
        title = QLabel("登入 Windows 時啟動 Clockwork")
        title.setObjectName("sectionTitle")
        startup_layout.addWidget(title)
        desc = QLabel("Clockwork 會留在系統匣，直到您叫出時鐘選單。Windows 登入啟動由本機系統整合管理。")
        desc.setObjectName("mutedText")
        desc.setWordWrap(True)
        startup_layout.addWidget(desc)
        self.autostart_checkbox = QCheckBox("登入 Windows 後自動啟動")
        startup_layout.addWidget(self.autostart_checkbox)
        self.autostart_status = QLabel("")
        self.autostart_status.setObjectName("subtleText")
        self.autostart_status.setWordWrap(True)
        startup_layout.addWidget(self.autostart_status)
        self.autostart_checkbox.toggled.connect(self._toggle_autostart)
        layout.addWidget(startup_panel)

        hold_panel = _panel()
        hold_layout = QVBoxLayout(hold_panel)
        hold_layout.setContentsMargins(19, 17, 19, 18)
        hold_layout.setSpacing(13)
        eyebrow = QLabel("時鐘快捷鍵")
        eyebrow.setObjectName("sectionEyebrow")
        hold_layout.addWidget(eyebrow)
        title = QLabel("Tab 按住時間")
        title.setObjectName("sectionTitle")
        hold_layout.addWidget(title)
        desc = QLabel("短按 Tab 可輸入定位字元；按住達到此時間會開啟時鐘。Shift+Tab 與其他組合鍵維持原有功能。")
        desc.setObjectName("mutedText")
        desc.setWordWrap(True)
        hold_layout.addWidget(desc)
        hold_row = QHBoxLayout()
        hold_row.addWidget(QLabel("按住多久後開啟"), 0)
        self.hold_ms_spin = QSpinBox()
        self.hold_ms_spin.setRange(500, 1500)
        self.hold_ms_spin.setSingleStep(50)
        self.hold_ms_spin.setSuffix(" ms")
        self.hold_ms_spin.setValue(int(self._config.get("hold_ms", 800) or 800))
        hold_row.addWidget(self.hold_ms_spin)
        hold_row.addStretch(1)
        self.hold_ms_spin.valueChanged.connect(self._hold_threshold_changed)
        hold_layout.addLayout(hold_row)
        self.hold_status = QLabel("套用至全域 Tab 按住快捷鍵。")
        self.hold_status.setObjectName("subtleText")
        hold_layout.addWidget(self.hold_status)
        layout.addWidget(hold_panel)

        local_panel = _panel()
        local_layout = QVBoxLayout(local_panel)
        local_layout.setContentsMargins(19, 17, 19, 18)
        local_layout.setSpacing(8)
        eyebrow = QLabel("隱私")
        eyebrow.setObjectName("sectionEyebrow")
        local_layout.addWidget(eyebrow)
        title = QLabel("檔案只在這部裝置處理")
        title.setObjectName("sectionTitle")
        local_layout.addWidget(title)
        desc = QLabel("Clockwork 不會上傳來源檔案。文件由已安裝的本機引擎與選用的本機 OCR 工具處理。")
        desc.setObjectName("mutedText")
        desc.setWordWrap(True)
        local_layout.addWidget(desc)
        layout.addWidget(local_panel)
        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self._sync_settings_controls()

    # ---- categories and operation options ---------------------------------

    def _populate_categories(self) -> None:
        if not hasattr(self, "category_layout"):
            return
        while self.category_layout.count():
            item = self.category_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.category_buttons: dict[str, QPushButton] = {}
        for category in self._categories:
            category_id = str(category.get("id", ""))
            if not category_id:
                continue
            label = str(category.get("label", category_id.replace("_", " ").title()))
            roman = str(category.get("roman", "•"))
            button = QPushButton(f"{roman:<4}  {label}")
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, key=category_id: self._select_category(key))
            self.category_layout.addWidget(button)
            self.category_buttons[category_id] = button
        current = self.category_buttons.get(self._active_category)
        if current:
            current.setChecked(True)

    def _category_for(self, category_id: str) -> dict[str, Any]:
        return next((item for item in self._categories if item.get("id") == category_id), {"id": category_id, "label": category_id.replace("_", " ").title(), "roman": ""})

    def _category_operations(self, category_id: str) -> list[str]:
        category = self._category_for(category_id)
        operation_ids = category.get("operations")
        if isinstance(operation_ids, list):
            ids = [str(value) for value in operation_ids if isinstance(value, str)]
        else:
            ids = [key for key, spec in self._operations.items() if spec.get("category") == category_id]
        if not ids:
            ids = list(CATEGORY_OPERATIONS.get(category_id, []))
        return [op_id for op_id in ids if op_id in self._operations]

    def _select_category(self, category_id: str, refresh: bool = True) -> None:
        if refresh:
            self._refresh_registry()
        if not any(item.get("id") == category_id for item in self._categories):
            category_id = "settings" if category_id == "settings" else self._categories[0].get("id", "pdf_export")
        self._active_category = category_id
        for key, button in self.category_buttons.items():
            button.setChecked(key == category_id)
        category = self._category_for(category_id)
        label = str(category.get("label", "Clockwork"))
        self.page_title.setText(label)
        self.page_subtitle.setText("設定登入啟動方式與快捷鍵行為。" if category_id == "settings" else self._category_subtitle(category_id))
        if category_id == "settings":
            self.stack.setCurrentWidget(self.settings_page)
            self._sync_settings_controls()
        else:
            self.stack.setCurrentWidget(self.operations_page)
            self._populate_operations()
        self._sync_run_button()

    def _category_subtitle(self, category_id: str) -> str:
        return {
            "pdf_export": "將 PDF 轉成可編輯的 Office 文件。",
            "to_pdf": "將 Office 文件與圖片轉成 PDF。",
            "pdf_images": "將 PDF 頁面轉成圖片檔案。",
            "compress": "使用品質預設減少檔案大小。",
            "merge_split": "合併 PDF、分割檔案或擷取指定頁面。",
            "pages": "重新排序、旋轉或裁切 PDF 頁面。",
            "ocr": "在本機辨識文字，讓掃描頁面可搜尋。",
            "annotate": "加入頁面標記或永久遮蔽指定區域。",
            "protect": "為 PDF 加上密碼或移除密碼。",
            "images": "調整圖片尺寸或轉換格式。",
            "advanced": "比較兩份 PDF 或嘗試修復損毀檔案。",
        }.get(category_id, "選擇本機檔案處理方式。")

    def _populate_operations(self) -> None:
        if not hasattr(self, "operation_combo"):
            return
        selected = self.operation_combo.currentData() if self.operation_combo.count() else None
        self.operation_combo.blockSignals(True)
        self.operation_combo.clear()
        operations = self._category_operations(self._active_category)
        for operation_id in operations:
            operation = self._operations.get(operation_id, {})
            label = self._operation_label(operation_id, operation)
            self.operation_combo.addItem(label, operation_id)
        if selected:
            index = self.operation_combo.findData(selected)
            if index >= 0:
                self.operation_combo.setCurrentIndex(index)
        self.operation_combo.blockSignals(False)
        if operations:
            self.operation_combo.setEnabled(True)
            self.operation_count.setText(f"{len(operations)} 種方式")
        else:
            self.operation_combo.setEnabled(False)
            self.operation_combo.addItem("目前沒有可用的處理方式", "")
            self.operation_count.setText("清單載入中")
        self._operation_changed()

    def _operation_changed(self, *_args: Any) -> None:
        operation_id = self.operation_combo.currentData() if hasattr(self, "operation_combo") else None
        operation_id = str(operation_id or "")
        operation = self._operations.get(operation_id, {})
        self._selected_operation_available = bool(self._registry_ready and operation_id)
        capability_reason = ""
        if self._registry_ready and operation_id and operation.get("engine") != "ocr":
            try:
                checker = getattr(self._get_registry(), "operation_capability", None)
                if callable(checker):
                    self._selected_operation_available, capability_reason = checker(operation_id)
            except Exception as exc:
                self._selected_operation_available = False
                capability_reason = str(exc)
        # OCR language/executable availability depends on the user's selected
        # language; the engine reports missing tools and data when run.
        if operation.get("engine") == "ocr":
            self._selected_operation_available = True
            capability_reason = ""
        description = self._operation_help(operation_id, operation)
        if capability_reason:
            description = f"{description}\n\n目前無法使用：{capability_reason}"
        self.operation_description.setText(description)
        self._rebuild_options(operation_id, operation)
        self._sync_input_hint(operation)
        self._sync_run_button()

    @staticmethod
    def _operation_label(operation_id: str, operation: dict[str, Any]) -> str:
        return str(OPERATION_LABELS.get(operation_id) or operation.get("label") or operation_id.replace("_", " ").title())

    @staticmethod
    def _option_label(operation_id: str, key: str, spec: dict[str, Any]) -> str:
        if operation_id == "pdf_watermark" and key == "text":
            return "浮水印文字"
        if operation_id == "pdf_extract_pages" and key == "pages":
            return "要擷取的頁碼"
        if operation_id == "pdf_delete_pages" and key == "pages":
            return "要刪除的頁碼"
        return str(OPTION_LABELS.get(key) or spec.get("label") or key.replace("_", " ").title())

    def _operation_help(self, operation_id: str, operation: dict[str, Any]) -> str:
        descriptions = {
            "pdf_to_docx": "將 PDF 轉成可編輯的 Word 文件；版面還原程度視來源 PDF 而定。",
            "pdf_to_pptx": "將 PDF 頁面轉成可編輯的投影片文字與版面，轉換效果視來源而定。",
            "pdf_to_pptx_images": "每張投影片放入一頁圖片以保留外觀；文字無法編輯。",
            "pdf_to_markdown": "擷取 PDF 中可讀取的文字，逐頁寫入 Markdown 檔案。",
            "pdf_stamp_image": "將圖片或簽名圖檔放到 PDF 頁面上；這是圖片標記，不是數位憑證簽章。",
            "ocr_searchable_pdf": "使用本機 OCR 工具辨識文字；若缺少 Tesseract 或語言資料，會顯示錯誤原因。",
            "ocr_text": "使用已安裝的本機 OCR 引擎擷取文字並儲存為檔案。",
            "pdf_redact": "將指定的頁面區域永久遮蔽並移除其中內容。",
            "pdf_compare": "比較兩份 PDF 的可擷取文字，並產生本機差異報告。",
            "pdf_compress": "選擇壓縮程度；保留 PDF 的文字與向量圖形。",
            "office_compress": "使用壓縮預設整理支援的 Office 文件封裝。",
            "pdf_repair": "使用本機 MuPDF 引擎嘗試重新開啟並重寫損毀的 PDF。",
        }
        return str(descriptions.get(operation_id) or operation.get("description") or "處理程序會在本機執行，結果會儲存至指定資料夾。")

    def _sync_input_hint(self, operation: dict[str, Any]) -> None:
        extensions = operation.get("extensions", [])
        if isinstance(extensions, (list, tuple)) and extensions:
            formatted = ", ".join(str(item) for item in extensions)
            self.input_list.setToolTip(f"此處理方式支援：{formatted}")

    def _rebuild_options(self, operation_id: str, operation: dict[str, Any]) -> None:
        while self.options_layout.rowCount():
            self.options_layout.removeRow(0)
        self._field_widgets.clear()
        fallback = _normalize_options(FALLBACK_OPERATIONS.get(operation_id, {}).get("options", {}))
        described = _normalize_options(operation.get("options", {}))
        schema = {**fallback, **described}
        required_by_operation = {
            "pdf_extract_pages": {"pages"},
            "pdf_sort_pages": {"order"},
            "pdf_delete_pages": {"pages"},
            "pdf_watermark": {"text"},
            "pdf_redact": {"redactions"},
            "pdf_encrypt": {"user_password"},
            "pdf_decrypt": {"password"},
        }
        for required_key in required_by_operation.get(operation_id, set()):
            if required_key in schema:
                schema[required_key] = {**schema[required_key], "required": True}
        if operation_id == "image_resize":
            for key in ("width", "height", "scale"):
                if key in schema:
                    schema[key] = {**schema[key], "default": None, "nullable": True}
        if operation_id == "image_compress":
            schema.pop("quality", None)
            schema.setdefault("level", {"type": "choice", "label": "壓縮程度", "default": "balanced", "choices": ["high", "balanced", "strong"]})
        # A PDF password can be supplied to any operation that opens a PDF.
        # Operations that encrypt or decrypt already have their specific password field.
        if operation_id.startswith("pdf_") and operation_id not in {"pdf_encrypt", "pdf_decrypt"} and "password" not in schema:
            schema["password"] = {"type": "password", "label": "來源 PDF 密碼", "default": "", "help": "來源 PDF 有密碼時填寫。"}
        self._current_schema = schema
        if not schema:
            label = QLabel("此處理方式沒有其他選項。")
            label.setObjectName("subtleText")
            self.options_layout.addRow(label)
            return
        for key, raw_spec in schema.items():
            spec = {"type": "text", **raw_spec}
            widget = self._make_option_widget(key, spec)
            self._field_widgets[key] = widget
            option_label = self._option_label(operation_id, key, spec)
            label = QLabel(option_label)
            label.setObjectName("mutedText")
            if spec.get("required"):
                label.setText(label.text() + "  *")
            help_text = OPTION_HELP.get(key, spec.get("help", ""))
            if help_text:
                label.setToolTip(str(help_text))
                widget.setToolTip(str(help_text))
            if isinstance(widget, QCheckBox):
                widget.setText(option_label)
                self.options_layout.addRow(widget)
            else:
                self.options_layout.addRow(label, widget)

    def _make_option_widget(self, key: str, spec: dict[str, Any]) -> QWidget:
        kind = str(spec.get("type", "text")).lower()
        default = spec.get("default", "")
        if kind in {"bool", "boolean", "checkbox"}:
            widget = QCheckBox()
            widget.setChecked(bool(default))
            return widget
        if key == "permissions" or kind in {"permissions", "permission_flags"}:
            return self._make_permissions_editor(default)
        if kind in {"choice", "select", "enum"}:
            widget = QComboBox()
            choices = spec.get("choices", [])
            if isinstance(choices, dict):
                choices = [{"label": label, "value": value} for value, label in choices.items()]
            if not isinstance(choices, (list, tuple)):
                choices = []
            for choice in choices:
                if isinstance(choice, dict):
                    value = choice.get("value", choice.get("id", choice.get("label", "")))
                    label = choice.get("label", str(value))
                else:
                    value = choice
                    label = str(choice)
                if isinstance(spec.get("choice_labels"), dict):
                    label = spec["choice_labels"].get(value, label)
                else:
                    label = self._friendly_choice_label(key, value, label)
                widget.addItem(str(label), value)
            index = widget.findData(default)
            if index >= 0:
                widget.setCurrentIndex(index)
            elif widget.count() and default:
                widget.setCurrentText(str(default))
            return widget
        if kind in {"int", "integer"} and (spec.get("nullable") or ("default" not in spec and not spec.get("required"))):
            widget = QLineEdit("")
            widget.setPlaceholderText("選填")
            widget.setProperty("clockwork_optional_number", "int")
            widget.setProperty("clockwork_min", spec.get("min"))
            widget.setProperty("clockwork_max", spec.get("max"))
            return widget
        if kind in {"int", "integer"}:
            widget = QSpinBox()
            widget.setRange(int(spec.get("min", -1000000000)), int(spec.get("max", 1000000000)))
            widget.setSingleStep(int(spec.get("step", 1)))
            widget.setValue(int(default or 0))
            if spec.get("suffix"):
                widget.setSuffix(f" {spec['suffix']}")
            return widget
        if kind in {"float", "number", "decimal"} and (spec.get("nullable") or ("default" not in spec and not spec.get("required"))):
            widget = QLineEdit("")
            widget.setPlaceholderText("選填")
            widget.setProperty("clockwork_optional_number", "float")
            widget.setProperty("clockwork_min", spec.get("min"))
            widget.setProperty("clockwork_max", spec.get("max"))
            return widget
        if kind in {"float", "number", "decimal"}:
            widget = QDoubleSpinBox()
            widget.setDecimals(int(spec.get("decimals", 2)))
            widget.setRange(float(spec.get("min", -1000000000)), float(spec.get("max", 1000000000)))
            widget.setSingleStep(float(spec.get("step", 0.1)))
            widget.setValue(float(default or 0))
            if spec.get("suffix"):
                widget.setSuffix(f" {spec['suffix']}")
            return widget
        if kind in {"pages", "page_list", "page_order"}:
            widget = QLineEdit(str(default or ""))
            widget.setPlaceholderText(str(spec.get("placeholder", "例如：1, 3-5")))
            return widget
        if kind in {"password", "secret"}:
            widget = QLineEdit(str(default or ""))
            widget.setEchoMode(QLineEdit.EchoMode.Password)
            widget.setPlaceholderText(str(spec.get("placeholder", "輸入密碼")))
            return widget
        if kind in {"margins", "rect_margins"}:
            defaults = default if isinstance(default, dict) else {}
            container = QWidget()
            row = QHBoxLayout(container)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)
            controls: dict[str, QDoubleSpinBox] = {}
            for side in ("left", "top", "right", "bottom"):
                side_box = QVBoxLayout()
                side_box.setSpacing(2)
                cap = QLabel({"left": "左", "top": "上", "right": "右", "bottom": "下"}[side])
                cap.setObjectName("subtleText")
                box = QDoubleSpinBox()
                box.setDecimals(1)
                box.setRange(float(spec.get("min", 0)), float(spec.get("max", 1000)))
                box.setValue(float(defaults.get(side, 0)))
                box.setFixedWidth(73)
                side_box.addWidget(cap)
                side_box.addWidget(box)
                row.addLayout(side_box)
                controls[side] = box
            container.setProperty("clockwork_margins", True)
            container._clockwork_controls = controls  # type: ignore[attr-defined]
            return container
        if kind in {"redactions", "redaction_rectangles"}:
            return self._make_redactions_editor()
        if kind in {"textarea", "multiline"}:
            from PySide6.QtWidgets import QTextEdit

            widget = QTextEdit(str(default or ""))
            widget.setMinimumHeight(70)
            widget.setMaximumHeight(110)
            return widget
        widget = QLineEdit(str(default or ""))
        widget.setPlaceholderText(str(spec.get("placeholder", "")))
        return widget

    def _make_redactions_editor(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(["頁碼", "X0", "Y0", "X1", "Y1", "替代文字"])
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setMinimumHeight(90)
        table.setMaximumHeight(140)
        table.setAlternatingRowColors(True)
        layout.addWidget(table)
        buttons = QHBoxLayout()
        add = QPushButton("＋ 新增遮蔽區域")
        add.clicked.connect(lambda: self._add_redaction_row(table))
        remove = QPushButton("移除列")
        remove.clicked.connect(lambda: self._remove_redaction_row(table))
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        help_label = QLabel("座標單位為 PDF 點，原點位於頁面左上角。")
        help_label.setObjectName("subtleText")
        layout.addWidget(help_label)
        container._clockwork_redactions_table = table  # type: ignore[attr-defined]
        return container

    @staticmethod
    def _friendly_choice_label(key: str, value: Any, label: Any) -> str:
        value_text = str(value).lower()
        common = {
            "high": "高品質（較少壓縮）",
            "balanced": "均衡",
            "strong": "較小檔案（較強壓縮）",
            "fast": "快速",
            "maximum": "較小檔案（強力壓縮）",
            "pages": "每頁一個檔案",
            "chunks": "依頁數分組",
            "bottom-center": "下方置中",
            "bottom-right": "右下角",
            "top-right": "右上角",
            "fit": "符合圖片尺寸",
            "a4": "A4",
            "letter": "Letter",
            "auto": "自動",
            "portrait": "直向",
            "landscape": "橫向",
        }
        if value_text in common:
            return common[value_text]
        if key == "format":
            return value_text.upper()
        if value_text.isdigit() and key == "angle":
            return f"{value_text}°"
        return str(label)

    @staticmethod
    def _make_permissions_editor(default: Any) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 1, 0, 0)
        layout.setSpacing(5)
        captions = (
            (4, "列印"), (16, "複製文字與圖片"), (8, "修改文件內容"),
            (32, "新增註解"), (256, "填寫表單"), (512, "輔助技術讀取"),
            (1024, "組合或重新排列頁面"), (2048, "高品質列印"),
        )
        try:
            bits = int(default or 0)
        except (TypeError, ValueError):
            bits = 0
        controls: list[tuple[int, QCheckBox]] = []
        for flag, text in captions:
            check = QCheckBox(text)
            check.setChecked(bool(bits & flag))
            layout.addWidget(check)
            controls.append((flag, check))
        note = QLabel("未勾選的動作會在加密後的 PDF 中受到限制。")
        note.setObjectName("subtleText")
        layout.addWidget(note)
        container._clockwork_permission_controls = controls  # type: ignore[attr-defined]
        return container

    @staticmethod
    def _add_redaction_row(table: QTableWidget) -> None:
        row = table.rowCount()
        table.insertRow(row)
        for column, value in enumerate(("1", "0", "0", "120", "40", "")):
            table.setItem(row, column, QTableWidgetItem(value))

    @staticmethod
    def _remove_redaction_row(table: QTableWidget) -> None:
        row = table.currentRow()
        if row >= 0:
            table.removeRow(row)

    def _read_widget_value(self, key: str, widget: QWidget, spec: dict[str, Any]) -> Any:
        kind = str(spec.get("type", "text")).lower()
        optional_number = widget.property("clockwork_optional_number")
        if isinstance(widget, QLineEdit) and optional_number:
            raw = widget.text().strip()
            if not raw:
                return None
            try:
                value = int(raw) if optional_number == "int" else float(raw)
            except ValueError as exc:
                raise ValueError(f"{spec.get('label', key)}請輸入有效數字。") from exc
            minimum = widget.property("clockwork_min")
            maximum = widget.property("clockwork_max")
            if minimum is not None and value < float(minimum):
                raise ValueError(f"{spec.get('label', key)}不得小於 {minimum}。")
            if maximum is not None and value > float(maximum):
                raise ValueError(f"{spec.get('label', key)}不得大於 {maximum}。")
            return value
        if key == "permissions" or kind in {"permissions", "permission_flags"}:
            return sum(flag for flag, check in getattr(widget, "_clockwork_permission_controls", []) if check.isChecked())
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QComboBox):
            return widget.currentData()
        if isinstance(widget, QSpinBox):
            return widget.value()
        if isinstance(widget, QDoubleSpinBox):
            return widget.value()
        if kind in {"pages", "page_list", "page_order"} and isinstance(widget, QLineEdit):
            return _parse_pages(widget.text())
        if key in {"pages", "order"} and isinstance(widget, QLineEdit):
            return _parse_pages(widget.text())
        if kind in {"margins", "rect_margins"}:
            controls = getattr(widget, "_clockwork_controls", {})
            return {side: control.value() for side, control in controls.items()}
        if key == "margins" and isinstance(widget, QLineEdit):
            fields = [part.strip() for part in widget.text().split(",")]
            if len(fields) != 4:
                raise ValueError("裁切邊界請依序輸入左、上、右、下四個數值，例如 10,10,10,10。")
            try:
                return dict(zip(("left", "top", "right", "bottom"), (float(field) for field in fields)))
            except ValueError as exc:
                raise ValueError("裁切邊界請輸入有效數字。") from exc
        if kind in {"redactions", "redaction_rectangles"}:
            table = getattr(widget, "_clockwork_redactions_table", None)
            if table is None:
                return []
            rows = []
            for row in range(table.rowCount()):
                vals = [(table.item(row, col).text().strip() if table.item(row, col) else "") for col in range(6)]
                if not any(vals):
                    continue
                if not all(vals[index] for index in range(5)):
                    raise ValueError(f"第 {row + 1} 列遮蔽區域需要頁碼與四個座標。")
                try:
                    page = int(vals[0])
                    coordinates = [float(value) for value in vals[1:5]]
                except ValueError as exc:
                    raise ValueError(f"第 {row + 1} 列遮蔽區域包含無效數字。") from exc
                if page < 1 or coordinates[2] <= coordinates[0] or coordinates[3] <= coordinates[1]:
                    raise ValueError(f"第 {row + 1} 列遮蔽區域的頁碼或矩形尺寸無效。")
                rows.append({"page": page, "rect": coordinates, "replacement_text": vals[5]})
            return rows
        if key == "rect" and isinstance(widget, QLineEdit):
            raw = widget.text().strip()
            if not raw:
                return None
            fields = [part.strip() for part in raw.split(",")]
            if len(fields) != 4:
                raise ValueError("位置與大小請輸入 x0、y0、x1、y1 四個座標，例如 250,650,410,705。")
            try:
                values = [float(field) for field in fields]
            except ValueError as exc:
                raise ValueError("位置與大小請輸入有效數字。") from exc
            if values[2] <= values[0] or values[3] <= values[1]:
                raise ValueError("圖片區域的右下角座標必須大於左上角座標。")
            return values
        if key == "rect" and isinstance(widget, QLineEdit):
            raw = widget.text().strip()
            if not raw:
                return None
            fields = [part.strip() for part in raw.split(",")]
            if len(fields) != 4:
                raise ValueError("位置與大小請輸入 x0、y0、x1、y1 四個座標，例如 250,650,410,705。")
            try:
                values = [float(field) for field in fields]
            except ValueError as exc:
                raise ValueError("位置與大小請輸入有效數字。") from exc
            if values[2] <= values[0] or values[3] <= values[1]:
                raise ValueError("圖片區域的右下角座標必須大於左上角座標。")
            return values
        if kind in {"textarea", "multiline"}:
            return widget.toPlainText()  # type: ignore[attr-defined]
        if isinstance(widget, QLineEdit):
            if kind in {"password", "secret"}:
                return widget.text()
            return widget.text().strip()
        return None

    def _collect_options(self) -> dict[str, Any]:
        options: dict[str, Any] = {}
        missing: list[str] = []
        for key, widget in self._field_widgets.items():
            spec = self._current_schema.get(key, {})
            value = self._read_widget_value(key, widget, spec)
            if spec.get("required"):
                if value is None or value == "" or value == []:
                    missing.append(self._option_label(str(self.operation_combo.currentData() or ""), key, spec))
            if value is not None:
                options[key] = value
        if "width" in options or "height" in options:
            options.pop("scale", None)
        if not any(key in options for key in ("width", "height", "scale")) and self.operation_combo.currentData() == "image_resize":
            raise ValueError("請輸入寬度、高度或縮放比例。")
        if missing:
            raise ValueError("請完成必要選項：" + ", ".join(missing) + ".")
        return options

    # ---- input list --------------------------------------------------------

    def _choose_files(self) -> None:
        operation = self._operations.get(str(self.operation_combo.currentData() or ""), {})
        extensions = operation.get("extensions", [])
        if isinstance(extensions, (list, tuple)) and extensions:
            patterns = " ".join(f"*{str(ext)}" for ext in extensions)
            file_filter = f"支援的檔案 ({patterns});;所有檔案 (*)"
        else:
            file_filter = "所有檔案 (*)"
        paths, _ = QFileDialog.getOpenFileNames(self, "選擇來源檔案", str(Path.home()), file_filter)
        if paths:
            self._add_files(paths)

    def _add_files(self, paths: list[str]) -> None:
        existing = {self.input_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.input_list.count())}
        added = 0
        for raw_path in paths:
            path = Path(raw_path).expanduser()
            if not path.is_file():
                continue
            normalized = str(path.resolve())
            if normalized in existing:
                continue
            item = QListWidgetItem(path.name)
            item.setData(Qt.ItemDataRole.UserRole, normalized)
            item.setToolTip(normalized)
            item.setSizeHint(item.sizeHint())
            self.input_list.addItem(item)
            existing.add(normalized)
            added += 1
        if added:
            self._last_job_state = "idle"
            self._clear_error()
        self._files_changed()

    def _files_changed(self, *_args: Any) -> None:
        count = self.input_list.count()
        self.input_count.setText(f"{count} 個檔案")
        self._sync_run_button()

    def _remove_selected(self) -> None:
        for item in self.input_list.selectedItems():
            row = self.input_list.row(item)
            self.input_list.takeItem(row)
        self._files_changed()

    def _move_selected(self, offset: int) -> None:
        row = self.input_list.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= self.input_list.count():
            return
        item = self.input_list.takeItem(row)
        self.input_list.insertItem(target, item)
        self.input_list.setCurrentRow(target)
        self._files_changed()

    def _input_paths(self) -> list[str]:
        return [str(self.input_list.item(index).data(Qt.ItemDataRole.UserRole)) for index in range(self.input_list.count())]

    # ---- output destination and processing --------------------------------

    def _choose_output_dir(self) -> None:
        current = self.output_dir_edit.text().strip() or str(Path.home())
        selected = QFileDialog.getExistingDirectory(self, "選擇輸出資料夾", current)
        if selected:
            self.output_dir_edit.setText(selected)

    def _output_dir_changed(self, value: str) -> None:
        self._last_output_dir = value.strip()
        self.output_dir_edit.setToolTip(value.strip())
        self._sync_run_button()

    def _required_input_count(self, operation: dict[str, Any], operation_id: str) -> tuple[int, int | None]:
        minimum = operation.get("min_inputs", operation.get("min_files", 1))
        maximum = operation.get("max_inputs", operation.get("max_files"))
        if operation_id == "pdf_compare":
            minimum = maximum = 2
        if operation_id == "pdf_repair":
            minimum = maximum = 1
        if operation_id in {"pdf_merge", "pdf_stamp_image"}:
            minimum = maximum = 2
        if operation_id in {"pdf_export_images", "pdf_extract_pages", "pdf_sort_pages", "pdf_rotate", "pdf_crop", "pdf_delete_pages", "pdf_compress", "pdf_watermark", "pdf_page_numbers", "pdf_encrypt", "pdf_decrypt", "pdf_redact", "pdf_repair", "pdf_to_markdown"}:
            minimum = maximum = 1
        try:
            minimum = max(0, int(minimum))
        except (TypeError, ValueError):
            minimum = 1
        try:
            maximum = int(maximum) if maximum is not None else None
        except (TypeError, ValueError):
            maximum = None
        return minimum, maximum

    def _sync_run_button(self) -> None:
        if not hasattr(self, "start_button"):
            return
        operation_id = str(self.operation_combo.currentData() or "") if self.operation_combo.count() else ""
        operation = self._operations.get(operation_id, {})
        minimum, maximum = self._required_input_count(operation, operation_id)
        count = self.input_list.count()
        output_dir = self.output_dir_edit.text().strip()
        available = getattr(self, "_selected_operation_available", True)
        enabled = bool(self._registry_ready and available and operation_id and count >= minimum and (maximum is None or count <= maximum) and output_dir and (not self._worker or not self._worker.isRunning()))
        self.start_button.setEnabled(enabled)
        if self._worker and self._worker.isRunning():
            self.start_button.setText("處理中…")
        else:
            self.start_button.setText("開始處理   ›")
        if not self._registry_ready:
            self.progress_message.setText("處理方式清單載入中，請稍後重新開啟此分類。")
        elif not operation_id:
            self.progress_message.setText("此分類目前沒有可用的處理方式。")
        elif count < minimum:
            self.progress_message.setText(f"請加入至少 {minimum} 個來源檔案。")
        elif maximum is not None and count > maximum:
            self.progress_message.setText(f"此處理方式最多接受 {maximum} 個來源檔案。")

    def _validate_inputs(self, operation_id: str, operation: dict[str, Any], paths: list[str]) -> None:
        minimum, maximum = self._required_input_count(operation, operation_id)
        if len(paths) < minimum:
            raise ValueError(f"請至少選取 {minimum} 個來源檔案。")
        if maximum is not None and len(paths) > maximum:
            raise ValueError(f"此處理方式最多接受 {maximum} 個來源檔案。")
        allowed = operation.get("extensions", [])
        if isinstance(allowed, (list, tuple)) and allowed:
            allowed_set = {str(ext).lower() if str(ext).startswith(".") else f".{str(ext).lower()}" for ext in allowed}
            invalid = [Path(path).name for path in paths if Path(path).suffix.lower() not in allowed_set]
            if invalid:
                raise ValueError("此處理方式不支援以下檔案類型：" + ", ".join(invalid) + ".")
        if operation_id == "pdf_stamp_image":
            suffixes = [Path(path).suffix.lower() for path in paths]
            image_suffixes = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}
            if suffixes.count(".pdf") != 1 or sum(suffix in image_suffixes for suffix in suffixes) != 1:
                raise ValueError("請加入一個 PDF 與一個圖片檔案。")
        missing = [path for path in paths if not Path(path).is_file()]
        if missing:
            raise ValueError("以下來源檔案已無法使用：" + ", ".join(Path(path).name for path in missing))

    def _start_operation(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        if not self._refresh_registry():
            self._show_error("處理方式清單尚未就緒。請稍候，待應用程式完成啟動後重新開啟此頁面。")
            return
        operation_id = str(self.operation_combo.currentData() or "")
        operation = self._operations.get(operation_id, {})
        paths = self._input_paths()
        try:
            self._validate_inputs(operation_id, operation, paths)
            options = self._collect_options()
            output_raw = self.output_dir_edit.text().strip()
            if not output_raw:
                raise ValueError("請選擇輸出資料夾。")
            output_dir = Path(output_raw).expanduser()
            output_dir.mkdir(parents=True, exist_ok=True)
            if not output_dir.is_dir():
                raise ValueError("輸出位置不是資料夾。")
            registry = self._get_registry()
            execute_callable = getattr(registry, "execute", None)
            if not callable(execute_callable):
                raise RuntimeError("處理方式清單目前無法啟動本機引擎。")
        except Exception as exc:
            self._show_error(str(exc))
            return

        self._clear_error()
        self.results_list.clear()
        self.result_summary.setText("處理中…")
        self.progress_bar.setValue(0)
        self.progress_percent.setText("0%")
        operation_label = self._operation_label(operation_id, operation)
        self.progress_message.setText(f"正在啟動「{operation_label}」…")
        self._last_job_state = "running"
        self._worker = _JobThread(execute_callable, operation_id, paths, str(output_dir), options)
        self._worker.progress_update.connect(self._on_progress)
        self._worker.succeeded.connect(lambda results, op=operation_id, label=operation_label, inputs=paths, outdir=str(output_dir): self._on_success(op, label, inputs, outdir, results))
        self._worker.failed.connect(lambda error, op=operation_id, label=operation_label, inputs=paths, outdir=str(output_dir): self._on_failure(op, label, inputs, outdir, error))
        self._worker.finished.connect(self._on_worker_finished)
        self._sync_run_button()
        self._worker.start()

    def _on_progress(self, percent: int, message: str) -> None:
        self.progress_bar.setValue(percent)
        self.progress_percent.setText(f"{percent}%")
        self.progress_message.setText(message or "處理中…")

    def _on_success(self, operation_id: str, label: str, inputs: list[str], output_dir: str, outputs: list[str]) -> None:
        self._last_job_state = "done"
        self._last_output_dir = output_dir
        self._last_output_paths = outputs
        self.progress_bar.setValue(100)
        self.progress_percent.setText("完成")
        self.progress_message.setText(f"{label} 已完成。")
        self._render_results(inputs, outputs)
        self._record_history(operation_id, label, inputs, outputs, "done")
        self._sync_run_button()

    def _on_failure(self, operation_id: str, label: str, inputs: list[str], output_dir: str, error: str) -> None:
        self._last_job_state = "failed"
        self._last_output_dir = output_dir
        self.progress_percent.setText("錯誤")
        self.progress_message.setText(f"{label} 無法完成。")
        self.result_summary.setText("引擎沒有回報已完成的輸出檔案。")
        self._show_error(error)
        self._record_history(operation_id, label, inputs, [], "failed", error)
        self._sync_run_button()

    def _on_worker_finished(self) -> None:
        self._sync_run_button()

    def _render_results(self, inputs: list[str], outputs: list[str]) -> None:
        self.results_list.clear()
        input_sizes = [_file_size(path) for path in inputs]
        output_sizes = [_file_size(path) for path in outputs]
        total_in = sum(size for size in input_sizes if size is not None)
        total_out = sum(size for size in output_sizes if size is not None)
        if inputs and outputs and all(size is not None for size in input_sizes + output_sizes):
            delta = total_out - total_in
            if delta < 0:
                percent = (abs(delta) / total_in * 100) if total_in else 0
                summary = f"來源 {_pretty_size(total_in)}  →  輸出 {_pretty_size(total_out)}  ·  減少 {percent:.1f}%（{_pretty_size(abs(delta))}）"
            elif delta > 0:
                percent = (delta / total_in * 100) if total_in else 0
                summary = f"來源 {_pretty_size(total_in)}  →  輸出 {_pretty_size(total_out)}  ·  增加 {percent:.1f}%（{_pretty_size(delta)}）"
            else:
                summary = f"來源 {_pretty_size(total_in)}  →  輸出 {_pretty_size(total_out)}  ·  總大小相同"
        else:
            summary = f"已產生 {len(outputs)} 個輸出檔案。"
        self.result_summary.setText(summary)
        self.open_output_button.setEnabled(bool(outputs))
        self.open_folder_button.setEnabled(bool(outputs or self._last_output_dir))
        for path, size in zip(outputs, output_sizes):
            output_path = Path(path)
            item = QListWidgetItem(f"{output_path.name}   ·   {_pretty_size(size)}")
            item.setToolTip(str(output_path))
            item.setData(Qt.ItemDataRole.UserRole, str(output_path))
            self.results_list.addItem(item)
        if not outputs:
            item = QListWidgetItem("The operation completed without reporting output paths.")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.results_list.addItem(item)
        if outputs:
            self.results_list.setCurrentRow(0)

    def _record_history(self, operation: str, label: str, inputs: list[str], outputs: list[str], status: str, error: str = "") -> None:
        self._history.insert(0, {
            "operation": operation,
            "label": label,
            "inputs": list(inputs),
            "outputs": list(outputs),
            "timestamp": datetime.now().astimezone().isoformat(timespec="minutes"),
            "status": status,
            "error": error[:500],
        })
        self._save_history()
        self._populate_history()

    def _populate_history(self) -> None:
        if not hasattr(self, "history_list"):
            return
        self.history_list.clear()
        for row in self._history[:6]:
            time_text = str(row.get("timestamp", ""))
            try:
                time_text = datetime.fromisoformat(time_text).strftime("%b %d · %H:%M")
            except (TypeError, ValueError):
                pass
            label = str(row.get("label", row.get("operation", "Processing")))
            status = "完成" if row.get("status") == "done" else "失敗"
            outputs = row.get("outputs", [])
            count = len(outputs) if isinstance(outputs, list) else 0
            item = QListWidgetItem(f"{time_text}   ·   {label}   ·   {count} 個輸出   ·   {status}")
            item.setData(Qt.ItemDataRole.UserRole, outputs if isinstance(outputs, list) else [])
            self.history_list.addItem(item)
        if not self._history:
            item = QListWidgetItem("沒有最近的處理記錄")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.history_list.addItem(item)

    # ---- settings, file opening, and window behavior ----------------------

    def _sync_settings_controls(self) -> None:
        if not hasattr(self, "autostart_checkbox"):
            return
        try:
            actual = bool(self._get_platform().autostart_enabled())
            self.autostart_checkbox.blockSignals(True)
            self.autostart_checkbox.setChecked(actual)
            self.autostart_checkbox.blockSignals(False)
            self.autostart_status.setText("Windows 登入啟動已開啟。" if actual else "Windows 登入啟動已關閉。")
        except Exception as exc:
            self.autostart_checkbox.blockSignals(True)
            self.autostart_checkbox.setChecked(bool(self._config.get("autostart", True)))
            self.autostart_checkbox.blockSignals(False)
            self.autostart_status.setText(f"無法取得登入啟動狀態：{exc}")
        self.hold_ms_spin.setValue(int(self._config.get("hold_ms", 800) or 800))

    def _toggle_autostart(self, enabled: bool) -> None:
        try:
            self._get_platform().set_autostart(bool(enabled))
            self._save_config(autostart=bool(enabled))
            self.autostart_status.setText("Windows 登入啟動已開啟。" if enabled else "Windows 登入啟動已關閉。")
        except Exception as exc:
            self.autostart_checkbox.blockSignals(True)
            current = False
            try:
                current = bool(self._get_platform().autostart_enabled())
            except Exception:
                current = bool(self._config.get("autostart", not enabled))
            self.autostart_checkbox.setChecked(current)
            self.autostart_checkbox.blockSignals(False)
            self.autostart_status.setText(f"無法更新 Windows 登入啟動：{exc}")

    def _hold_threshold_changed(self, value: int) -> None:
        self._save_config(hold_ms=int(value))
        self.hold_status.setText(f"已儲存 · 按住 {value} 毫秒後開啟時鐘。")
        self.hold_threshold_changed.emit(int(value))

    def _show_error(self, message: str) -> None:
        self.error_banner.setText(message)
        self.error_banner.show()
        self._last_job_state = "failed"
        self.progress_percent.setText("錯誤")

    def _clear_error(self) -> None:
        self.error_banner.clear()
        self.error_banner.hide()

    def _open_path(self, path: str) -> None:
        if not path:
            return
        try:
            self._get_platform().open_path(path)
        except Exception:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))

    def _open_result_item(self, item: QListWidgetItem) -> None:
        self._open_path(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    def _open_selected_result(self) -> None:
        item = self.results_list.currentItem()
        if item:
            self._open_result_item(item)

    def _open_output_folder(self) -> None:
        path = self._last_output_dir or self.output_dir_edit.text().strip()
        if path:
            Path(path).mkdir(parents=True, exist_ok=True)
            self._open_path(path)

    def _open_history_item(self, item: QListWidgetItem) -> None:
        outputs = item.data(Qt.ItemDataRole.UserRole) or []
        if outputs:
            first = str(outputs[0])
            self._open_path(first if Path(first).exists() else str(Path(first).parent))

    def open_category(self, category_id: str) -> None:
        """Select a category and show the workbench window."""
        self._open_generation += 1
        generation = self._open_generation
        self._refresh_registry()
        self._select_category(category_id, refresh=False)
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self._invocation_screen = self._screen_for_cursor()
        self._connect_window_screen()
        if self._invocation_screen is not None:
            self._fit_to_screen(self._invocation_screen)
        # Frame margins are often unavailable until the native window has
        # completed its first show. Refit on the next event turn, then request
        # foreground; a newer invocation or a hidden window invalidates this.
        QTimer.singleShot(0, lambda token=generation: self._post_show_fit_and_activate(token))

    def _is_current_invocation(self, generation: int) -> bool:
        return generation == self._open_generation and self.isVisible() and not self.isMinimized()

    def _post_show_fit_and_activate(self, generation: int) -> None:
        if not self._is_current_invocation(generation):
            return
        screen = self._invocation_screen or self.screen() or self._screen_for_cursor()
        if screen is not None:
            self._watch_screen(screen)
            self._fit_to_screen(screen)
        self.raise_()
        self.activateWindow()
        self._bring_to_front(generation)
        QTimer.singleShot(75, lambda token=generation: self._retry_bring_to_front(token))

    def _bring_to_front(self, generation: int | None = None) -> None:
        if generation is not None and not self._is_current_invocation(generation):
            return
        try:
            helper = getattr(self._get_platform(), "bring_window_to_front", None)
            if callable(helper):
                helper(int(self.winId()))
        except (ImportError, AttributeError, OSError, RuntimeError):
            pass

    def _retry_bring_to_front(self, generation: int) -> None:
        if not self._is_current_invocation(generation):
            return
        self.raise_()
        self.activateWindow()
        self._bring_to_front(generation)

    def _screen_for_cursor(self):
        app = QApplication.instance()
        if app is None:
            return None
        return app.screenAt(QCursor.pos()) or self.screen() or app.primaryScreen()

    def _watch_screen(self, screen) -> None:
        if screen is None or id(screen) in self._watched_screen_ids:
            return
        self._watched_screen_ids.add(id(screen))
        for name in ("availableGeometryChanged", "geometryChanged", "logicalDotsPerInchChanged", "physicalDotsPerInchChanged"):
            signal = getattr(screen, name, None)
            if signal is not None:
                signal.connect(lambda *args, watched=screen: self._screen_metrics_changed(watched))

    def _connect_window_screen(self) -> None:
        handle = self.windowHandle()
        if handle is None:
            return
        if not self._window_screen_connected:
            handle.screenChanged.connect(self._window_screen_changed)
            self._window_screen_connected = True
        self._watch_screen(handle.screen())

    def _window_screen_changed(self, screen) -> None:
        self._invocation_screen = screen
        self._watch_screen(screen)
        self._queue_geometry_fit(screen)

    def _screen_metrics_changed(self, screen) -> None:
        active_screen = self._invocation_screen or self.screen()
        if active_screen is not None and screen != active_screen:
            return
        self._queue_geometry_fit(screen)

    def _queue_geometry_fit(self, screen=None) -> None:
        generation = self._open_generation

        def fit() -> None:
            if not self._is_current_invocation(generation):
                return
            target = screen or self.screen() or self._screen_for_cursor()
            if target is not None:
                self._fit_to_screen(target)

        QTimer.singleShot(0, fit)

    def _fit_to_cursor_screen(self) -> None:
        screen = self._screen_for_cursor()
        if screen is not None:
            self._watch_screen(screen)
            self._fit_to_screen(screen)

    def _fit_to_screen(self, screen, frame_margins: QMargins | None = None) -> None:
        self._connect_window_screen()
        self._watch_screen(screen)
        self._fit_to_geometry(screen.availableGeometry(), frame_margins=frame_margins)

    def _frame_margins(self) -> QMargins:
        handle = self.windowHandle()
        if handle is not None:
            try:
                return handle.frameMargins()
            except RuntimeError:
                pass
        return QMargins()

    def _fit_to_geometry(self, available: QRect, frame_margins: QMargins | None = None) -> None:
        """Fit the decorated frame inside a logical screen work area.

        QScreen geometry uses device-independent pixels. Subtracting Qt's
        native frame margins here keeps the title bar and system buttons inside
        the work area on Windows at every display scale.
        """
        margins = frame_margins if frame_margins is not None else self._frame_margins()
        work_width, work_height = max(1, available.width()), max(1, available.height())
        max_client_width = max(1, work_width - margins.left() - margins.right())
        max_client_height = max(1, work_height - margins.top() - margins.bottom())
        minimum_width = min(560, max_client_width)
        minimum_height = min(320, max_client_height)

        # Explicitly lower any layout-derived minimum when the screen is short;
        # the work area and operation forms are scrollable at these sizes.
        self.setMinimumSize(minimum_width, minimum_height)
        self.setMaximumSize(max_client_width, max_client_height)

        target_width = min(max(self.width(), minimum_width), max_client_width)
        target_height = min(max(self.height(), minimum_height), max_client_height)
        frame_width = target_width + margins.left() + margins.right()
        frame_height = target_height + margins.top() + margins.bottom()

        if self._has_been_positioned:
            if self.isVisible():
                old_frame = self.frameGeometry()
            else:
                geometry = self.geometry()
                old_frame = QRect(
                    geometry.x() - margins.left(),
                    geometry.y() - margins.top(),
                    geometry.width() + margins.left() + margins.right(),
                    geometry.height() + margins.top() + margins.bottom(),
                )
            frame_x, frame_y = old_frame.x(), old_frame.y()
            frame_x = min(max(frame_x, available.x()), available.x() + work_width - frame_width)
            frame_y = min(max(frame_y, available.y()), available.y() + work_height - frame_height)
        else:
            frame_x = available.x() + max(0, (work_width - frame_width) // 2)
            frame_y = available.y() + max(0, (work_height - frame_height) // 2)

        self.setGeometry(
            frame_x + margins.left(),
            frame_y + margins.top(),
            target_width,
            target_height,
        )
        self._has_been_positioned = True
        self._sync_responsive_layout()

    def _sync_responsive_layout(self) -> None:
        splitter = getattr(self, "operations_splitter", None)
        if splitter is None:
            return
        desired = Qt.Orientation.Vertical if self.width() < 1180 else Qt.Orientation.Horizontal
        if splitter.orientation() == desired:
            return
        splitter.setOrientation(desired)
        if desired == Qt.Orientation.Vertical:
            height = max(1, splitter.height())
            splitter.setSizes([round(height * 0.58), round(height * 0.42)])
        else:
            width = max(1, splitter.width())
            splitter.setSizes([round(width * 0.68), round(width * 0.32)])

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        super().resizeEvent(event)
        self._sync_responsive_layout()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        paths = [url.toLocalFile() for url in urls if url.isLocalFile()]
        if paths:
            self._add_files(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt callback name
        event.ignore()
        self.hide()
