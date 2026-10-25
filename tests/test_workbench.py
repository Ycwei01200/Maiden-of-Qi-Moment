"""Focused UI tests for Clockwork's local operation workbench."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import fitz
import pytest
from PySide6.QtCore import QMargins, QRect, Qt
from PySide6.QtWidgets import QApplication, QLineEdit

from clockwork_pdf.ui.workbench import Workbench


_APP_INSTANCE: QApplication | None = None


def _app() -> QApplication:
    global _APP_INSTANCE
    app = QApplication.instance()
    if app is not None:
        _APP_INSTANCE = app
    elif _APP_INSTANCE is None:
        _APP_INSTANCE = QApplication([])
    return _APP_INSTANCE


class _MemoryPlatform:
    def __init__(self) -> None:
        self.config = {"autostart": False, "hold_ms": 800}
        self.history: list[dict] = []
        self.foreground_handles: list[int] = []

    def load_config(self) -> dict:
        return dict(self.config)

    def save_config(self, config: dict) -> None:
        self.config = dict(config)

    def load_history(self) -> list[dict]:
        return list(self.history)

    def save_history(self, items: list[dict]) -> None:
        self.history = list(items)

    def autostart_enabled(self) -> bool:
        return bool(self.config.get("autostart", False))

    def set_autostart(self, enabled: bool) -> None:
        self.config["autostart"] = bool(enabled)

    def open_path(self, path: str) -> None:
        return None

    def bring_window_to_front(self, hwnd: int) -> bool:
        self.foreground_handles.append(int(hwnd))
        return True


@pytest.fixture

def platform(monkeypatch: pytest.MonkeyPatch) -> _MemoryPlatform:
    helper = _MemoryPlatform()
    monkeypatch.setattr(Workbench, "_get_platform", lambda self: helper)
    return helper


def _workbench(platform: _MemoryPlatform) -> Workbench:
    _app()
    window = Workbench()
    window.resize(1200, 820)
    return window


def _select_operation(window: Workbench, category: str, operation: str) -> None:
    window._select_category(category, refresh=False)
    index = window.operation_combo.findData(operation)
    assert index >= 0
    window.operation_combo.setCurrentIndex(index)
    _app().processEvents()


def _make_pdf(path: Path) -> Path:
    document = fitz.open()
    page = document.new_page(width=240, height=320)
    page.insert_text((24, 50), "Clockwork workbench output check", fontsize=14)
    document.save(path)
    document.close()
    return path


def test_every_category_and_operation_form_constructs(platform: _MemoryPlatform) -> None:
    app = _app()
    window = _workbench(platform)
    assert len(window.category_buttons) == 12
    assert not window.windowIcon().isNull()
    assert not window._brand_pixmap.isNull()

    rendered = 0
    for category in window._categories:
        window._select_category(category["id"], refresh=False)
        app.processEvents()
        if category["id"] == "settings":
            assert window.stack.currentWidget() is window.settings_page
            continue
        for index in range(window.operation_combo.count()):
            operation = window.operation_combo.itemData(index)
            if not operation:
                continue
            window.operation_combo.setCurrentIndex(index)
            app.processEvents()
            assert isinstance(window._current_schema, dict)
            for key, widget in window._field_widgets.items():
                window._read_widget_value(key, widget, window._current_schema.get(key, {}))
            rendered += 1
    assert rendered >= 25
    window.deleteLater()
    app.processEvents()


def test_pdf_worker_writes_output_and_reports_size_change(tmp_path: Path, platform: _MemoryPlatform) -> None:
    app = _app()
    window = _workbench(platform)
    source = _make_pdf(tmp_path / "source.pdf")
    output_dir = tmp_path / "results"
    _select_operation(window, "pdf_export", "pdf_to_markdown")
    window.output_dir_edit.setText(str(output_dir))
    window._add_files([str(source)])

    window._start_operation()
    assert window._worker is not None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        app.processEvents()
        if window._last_job_state in {"done", "failed"} and not window._worker.isRunning():
            break
        time.sleep(0.01)
    app.processEvents()

    assert window._last_job_state == "done"
    assert window.results_list.count() == 1
    output = Path(window.results_list.item(0).data(Qt.ItemDataRole.UserRole))
    assert output.is_file()
    assert "來源" in window.result_summary.text()
    assert "輸出" in window.result_summary.text()
    assert platform.history and platform.history[0]["status"] == "done"
    window.deleteLater()
    app.processEvents()


def test_password_options_preserve_leading_and_trailing_spaces(platform: _MemoryPlatform) -> None:
    window = _workbench(platform)
    _select_operation(window, "compress", "pdf_compress")
    password = window._field_widgets["password"]
    assert isinstance(password, QLineEdit)
    password.setText("  secret phrase  ")
    options = window._collect_options()
    assert options["password"] == "  secret phrase  "
    window.deleteLater()
    _app().processEvents()


def test_pages_and_crop_margin_options_are_structured(platform: _MemoryPlatform) -> None:
    window = _workbench(platform)
    _select_operation(window, "pages", "pdf_extract_pages")
    window._field_widgets["pages"].setText("1, 3-5")
    assert window._collect_options()["pages"] == [1, 3, 4, 5]

    _select_operation(window, "pages", "pdf_crop")
    margins = window._field_widgets["margins"]._clockwork_controls
    for side, control in margins.items():
        control.setValue({"left": 10, "top": 12, "right": 14, "bottom": 16}[side])
    assert window._collect_options()["margins"] == {"left": 10, "top": 12, "right": 14, "bottom": 16}
    window.deleteLater()
    _app().processEvents()


def test_empty_output_folder_is_rejected_before_starting_worker(tmp_path: Path, platform: _MemoryPlatform) -> None:
    window = _workbench(platform)
    source = _make_pdf(tmp_path / "source.pdf")
    _select_operation(window, "pdf_export", "pdf_to_markdown")
    window._add_files([str(source)])
    window.output_dir_edit.setText("")

    window._start_operation()

    assert window._worker is None
    assert "請選擇輸出資料夾" in window.error_banner.text()
    window.deleteLater()
    _app().processEvents()


def test_window_geometry_fits_small_logical_screen_with_native_frame(platform: _MemoryPlatform) -> None:
    app = _app()
    window = _workbench(platform)
    # This is a 768×432 logical work area (for example, a 1536×864 display at
    # 200%). Asymmetric margins represent a native Windows title bar and frame.
    available = QRect(137, 55, 768, 432)
    frame_margins = QMargins(8, 32, 8, 8)

    window._fit_to_geometry(available, frame_margins=frame_margins)

    geometry = window.geometry()
    max_client_width = available.width() - frame_margins.left() - frame_margins.right()
    max_client_height = available.height() - frame_margins.top() - frame_margins.bottom()
    expected_frame = QRect(
        geometry.x() - frame_margins.left(),
        geometry.y() - frame_margins.top(),
        geometry.width() + frame_margins.left() + frame_margins.right(),
        geometry.height() + frame_margins.top() + frame_margins.bottom(),
    )
    assert geometry.width() <= max_client_width
    assert geometry.height() <= max_client_height
    assert expected_frame.x() >= available.x()
    assert expected_frame.y() >= available.y()
    assert expected_frame.x() + expected_frame.width() <= available.x() + available.width()
    assert expected_frame.y() + expected_frame.height() <= available.y() + available.height()
    assert window.minimumWidth() <= max_client_width
    assert window.minimumHeight() <= max_client_height
    assert window.maximumWidth() == max_client_width
    assert window.maximumHeight() == max_client_height
    assert window.minimumSizeHint().height() < 480
    assert window.category_scroller.minimumSizeHint().height() < window.category_scroller.widget().minimumSizeHint().height()
    assert window.operations_splitter.orientation() == Qt.Orientation.Vertical

    window.show()
    window.resize(max_client_width, max_client_height)
    app.processEvents()
    assert window.width() <= max_client_width
    assert window.height() <= max_client_height
    assert window.category_scroller.verticalScrollBar().maximum() > 0
    assert len(window.category_buttons) == 12
    window.deleteLater()
    app.processEvents()


def test_open_category_restores_and_requests_foreground(platform: _MemoryPlatform) -> None:
    app = _app()
    window = _workbench(platform)
    window.showMinimized()
    app.processEvents()

    window.open_category("compress")
    app.processEvents()

    assert window.isVisible()
    assert not window.isMinimized()
    assert platform.foreground_handles
    assert isinstance(platform.foreground_handles[0], int)
    window.close()
    window.deleteLater()
    app.processEvents()
