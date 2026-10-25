"""Application entry points for the Clockwork PDF tray utility."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import math
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .registry import CATEGORIES, OPERATIONS, office_com_apps, operation_capability


def _windows() -> bool:
    return sys.platform == "win32"


def _tesseract_report(config: dict[str, Any] | None = None) -> str:
    config = config or {}
    _apply_local_ocr_settings(config)
    try:
        from .engines.ocr import get_ocr_capabilities

        status = get_ocr_capabilities("chi_tra+eng")
        executable = status.get("executable") or "PyMuPDF 內建 OCR 引擎"
        if "embedded Tesseract" in str(executable):
            executable = "PyMuPDF 內建 OCR 引擎"
        if status.get("available"):
            return f"本機 OCR：{executable}；語言資料包含 chi_tra、eng"
        missing = status.get("missing_languages") or []
        if missing:
            return f"本機 OCR：{executable}；缺少語言資料：{', '.join(missing)}"
        return f"本機 OCR：{executable}；{status.get('message') or 'OCR 無法使用'}"
    except Exception as exc:
        return f"Tesseract：語言資料檢查失敗：{exc}"


def _apply_local_ocr_settings(config: dict[str, Any]) -> None:
    executable = config.get("tesseract_cmd") or config.get("tesseract_path") or os.environ.get("CLOCKWORK_TESSERACT")
    tessdata = config.get("tessdata_dir") or os.environ.get("CLOCKWORK_TESSDATA") or os.environ.get("TESSDATA_PREFIX")
    if _windows() and not (executable and tessdata):
        executable = executable or _user_environment_value("CLOCKWORK_TESSERACT")
        tessdata = tessdata or _user_environment_value("CLOCKWORK_TESSDATA")
    if executable:
        os.environ["CLOCKWORK_TESSERACT"] = str(executable)
    if not tessdata:
        try:
            from .platform.integration import config_path

            override_path = config_path().parent / "tessdata_override.txt"
            if override_path.is_file():
                tessdata = override_path.read_text(encoding="utf-8").strip() or None
        except Exception:
            pass
    if not tessdata:
        tessdata = _bundled_tessdata_path()
    if tessdata:
        os.environ["CLOCKWORK_TESSDATA"] = str(tessdata)


def _user_environment_value(name: str) -> str | None:
    """Read one value from HKCU\\Environment; a missing value must not hide the others."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except (ImportError, OSError):
        return None
    return value or None


def _valid_hold_ms(value: Any, default: int = 800) -> int:
    """Return a usable hold threshold; hand-edited config values must not stop startup."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    value = int(value)
    return value if 1 <= value <= 60_000 else default


def _set_checked_silently(action: Any, checked: bool) -> None:
    """Change a checkable action without re-entering its toggled handler."""
    was_blocked = action.blockSignals(True)
    try:
        action.setChecked(checked)
    finally:
        action.blockSignals(was_blocked)


def _bundled_tessdata_path() -> Path | None:
    package_root = Path(__file__).resolve().parent
    candidates = [package_root / "resources" / "tessdata"]
    if getattr(sys, "frozen", False):
        bundle_root = Path(getattr(sys, "_MEIPASS", package_root.parent))
        candidates.insert(0, bundle_root / "clockwork_pdf" / "resources" / "tessdata")
    for candidate in candidates:
        if (candidate / "eng.traineddata").is_file() and (candidate / "chi_tra.traineddata").is_file():
            return candidate
    return None


def diagnostic_report() -> str:
    """Return a read-only environment and engine capability report."""
    lines = [f"Clockwork PDF {__version__}", f"作業系統：{sys.platform}", f"Python：{sys.version.split()[0]}"]
    version = None
    for package_name in ("PySide6-Essentials", "PySide6"):
        try:
            version = importlib.metadata.version(package_name)
            break
        except importlib.metadata.PackageNotFoundError:
            continue
    lines.append(f"PySide6 Essentials：{version or '未安裝'}")

    try:
        from .platform.integration import load_config, autostart_enabled

        config = load_config()
        lines.append(f"Windows 登入自動啟動：{'已啟用' if autostart_enabled() else '未啟用' if _windows() else '僅 Windows 支援'}")
    except Exception as exc:
        config = {}
        lines.append(f"Windows 整合：無法載入（{exc}）")

    lines.append(_tesseract_report(config))
    office = office_com_apps()
    if _windows():
        lines.append(f"Office COM：{', '.join(office) if office else '未偵測到 Word、Excel 或 PowerPoint'}")
    else:
        lines.append("Office COM：僅 Windows 支援，且需要電腦已安裝對應的 Office 應用程式")
    try:
        from .platform.hotkey import HoldTabHook

        hook_state = "支援（Windows 執行階段）" if _windows() else "不支援此作業系統；可使用 --preview"
        del HoldTabHook
    except Exception as exc:
        hook_state = f"不可用：{exc}"
    lines.append(f"全域 Tab 快捷鍵：{hook_state}")

    lines.append("引擎功能：")
    for operation_id, metadata in OPERATIONS.items():
        available, reason = operation_capability(operation_id)
        state = "可用" if available else f"不可用（{reason}）"
        lines.append(f"  {operation_id}: {state}")
    lines.append("PDF/A：未提供；此版本不會產生或標示 PDF/A 文件。")
    return "\n".join(lines)


def _make_icon():
    from .branding import get_app_icon

    return get_app_icon()


def _preview(category_id: str | None = None) -> int:
    from PySide6.QtGui import QCursor
    from PySide6.QtWidgets import QApplication

    from .branding import set_windows_app_user_model_id

    set_windows_app_user_model_id()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("Clockwork PDF")
    app.setOrganizationName("Clockwork")
    app.setWindowIcon(_make_icon())
    app.setQuitOnLastWindowClosed(True)
    try:
        from .platform.integration import load_config

        _apply_local_ocr_settings(load_config())
    except Exception:
        _apply_local_ocr_settings({})
    if category_id:
        from .ui.theme import apply_theme
        from .ui.workbench import Workbench

        apply_theme(app)
        window = Workbench()
        window.open_category(category_id)
        return app.exec()

    from .ui.wheel import ClockWheel

    wheel = ClockWheel()
    wheel.setWindowTitle("Clockwork PDF — Preview")
    wheel.setWindowIcon(app.windowIcon())
    wheel.selected.connect(lambda _: app.quit())
    wheel.canceled.connect(app.quit)
    screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
    wheel.show_for_screen(screen)
    wheel.update_pointer(QCursor.pos())
    return app.exec()


def _run_tray() -> int:
    if not _windows():
        print("Clockwork PDF 的常駐模式需要 Windows。Linux/macOS 可用 `python -m clockwork_pdf --preview` 預覽介面或 `--diagnose` 檢查環境。", file=sys.stderr)
        return 2

    from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot
    from PySide6.QtGui import QAction, QCursor
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    from .branding import set_windows_app_user_model_id
    from .platform import integration
    from .platform.hotkey import HoldTabHook
    from .ui.theme import apply_theme
    from .ui.wheel import ClockWheel
    from .ui.workbench import Workbench

    try:
        if not integration.acquire_single_instance():
            return 0
    except Exception as exc:
        print(f"無法建立單一執行個體鎖定：{exc}", file=sys.stderr)
        return 3

    set_windows_app_user_model_id()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Clockwork PDF")
    app.setOrganizationName("Clockwork")
    app.setQuitOnLastWindowClosed(False)
    icon = _make_icon()
    app.setWindowIcon(icon)
    apply_theme(app)

    config = integration.load_config()
    _apply_local_ocr_settings(config)
    threshold = _valid_hold_ms(config.get("hold_ms", 800))
    if "autostart" not in config:
        config["autostart"] = True
    try:
        integration.set_autostart(bool(config["autostart"]))
    except Exception as exc:
        print(f"無法設定登入自動啟動：{exc}", file=sys.stderr)
    try:
        integration.save_config(config)
    except Exception as exc:
        print(f"無法儲存設定：{exc}", file=sys.stderr)

    window = Workbench()
    wheel = ClockWheel()
    wheel.setWindowIcon(icon)

    class HookSignals(QObject):
        show_wheel = Signal()
        release_wheel = Signal()
        cancel_wheel = Signal()

    class WheelUiBridge(QObject):
        """Deliver hook-thread events to widgets on the QApplication thread."""

        def __init__(self) -> None:
            super().__init__(app)
            self._focus_generation = 0

        def _bring_to_front(self, widget: Any, *, keep_topmost: bool) -> None:
            if widget.isMinimized():
                widget.showNormal()
            widget.raise_()
            widget.activateWindow()
            try:
                bring_to_front = getattr(integration, "bring_window_to_front", None)
                if callable(bring_to_front):
                    bring_to_front(int(widget.winId()), keep_topmost=keep_topmost)
                    return
                legacy = getattr(integration, "bring_window_to_foreground", None)
                if callable(legacy):
                    legacy(int(widget.winId()))
            except (AttributeError, OSError, RuntimeError, TypeError):
                pass

        @Slot()
        def show(self) -> None:
            self._focus_generation += 1
            generation = self._focus_generation
            screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
            wheel.show_for_screen(screen)
            self._bring_to_front(wheel, keep_topmost=True)
            QTimer.singleShot(75, lambda: self._retry_wheel_focus(generation))

        def _retry_wheel_focus(self, generation: int) -> None:
            if (
                generation == self._focus_generation
                and wheel.active
                and wheel.isVisible()
            ):
                self._bring_to_front(wheel, keep_topmost=True)

        @Slot()
        def release(self) -> None:
            self._focus_generation += 1
            wheel.update_pointer(QCursor.pos())
            wheel.finish_selection()

        @Slot()
        def cancel(self) -> None:
            self._focus_generation += 1
            wheel.cancel()

    signals = HookSignals()
    bridge = WheelUiBridge()
    signals.show_wheel.connect(bridge.show, Qt.ConnectionType.QueuedConnection)
    signals.release_wheel.connect(bridge.release, Qt.ConnectionType.QueuedConnection)
    signals.cancel_wheel.connect(bridge.cancel, Qt.ConnectionType.QueuedConnection)
    wheel.selected.connect(window.open_category)

    hook = HoldTabHook(
        on_show=signals.show_wheel.emit,
        on_release=signals.release_wheel.emit,
        on_cancel=signals.cancel_wheel.emit,
        hold_ms=threshold,
    )
    threshold_signal = getattr(window, "hold_threshold_changed", None)
    if threshold_signal is not None:
        threshold_signal.connect(lambda value: _save_threshold(value, config, hook, integration))

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("Clockwork PDF — 按住 Tab 開啟工具輪盤")
    menu = QMenu()
    open_action = QAction("開啟工具", menu)
    settings_action = QAction("設定", menu)
    autostart_action = QAction("登入時啟動", menu)
    autostart_action.setCheckable(True)
    autostart_action.setChecked(bool(config.get("autostart", True)))
    quit_action = QAction("結束 Clockwork PDF", menu)
    menu.addAction(open_action)
    menu.addAction(settings_action)
    menu.addSeparator()
    menu.addAction(autostart_action)
    menu.addSeparator()
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    open_action.triggered.connect(lambda: window.open_category("pdf_export"))
    settings_action.triggered.connect(lambda: window.open_category("settings"))

    def set_autostart_from_menu(enabled: bool) -> None:
        try:
            integration.set_autostart(enabled)
            latest = integration.load_config()
            latest["autostart"] = enabled
            integration.save_config(latest)
            config.update(latest)
        except Exception as exc:
            tray.showMessage("Clockwork PDF", f"無法更新自動啟動設定：{exc}")
            _set_checked_silently(autostart_action, not enabled)

    def sync_autostart_menu() -> None:
        try:
            actual = bool(integration.autostart_enabled())
            _set_checked_silently(autostart_action, actual)
            config.update(integration.load_config())
            config["autostart"] = actual
        except Exception:
            pass

    def request_quit() -> None:
        worker = getattr(window, "_worker", None)
        if worker is not None and worker.isRunning():
            quit_action.setEnabled(False)
            tray.showMessage("Clockwork PDF", "正在完成目前的文件工作；完成後程式會結束。")
            worker.finished.connect(app.quit, Qt.ConnectionType.QueuedConnection)
            return
        app.quit()

    autostart_action.toggled.connect(set_autostart_from_menu)
    menu.aboutToShow.connect(sync_autostart_menu)
    quit_action.triggered.connect(request_quit)
    tray.activated.connect(lambda reason: window.open_category("pdf_export") if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    if not QSystemTrayIcon.isSystemTrayAvailable():
        tray.showMessage("Clockwork PDF", "系統匣目前無法使用；程式仍在背景執行。")
    try:
        hook.start()
    except Exception as exc:
        print(f"無法啟動全域 Tab 快捷鍵：{exc}", file=sys.stderr)
        tray.showMessage("Clockwork PDF", f"全域 Tab 快捷鍵無法啟動：{exc}\n可從系統匣開啟工具。")

    def cleanup() -> None:
        try:
            hook.stop()
        finally:
            tray.hide()
            integration.release_single_instance()

    app.aboutToQuit.connect(cleanup)
    return app.exec()


def _save_threshold(value: int, config: dict[str, Any], hook: Any, integration: Any) -> None:
    try:
        hook.set_hold_ms(int(value))
        latest = integration.load_config()
        latest["hold_ms"] = int(value)
        integration.save_config(latest)
        config.update(latest)
    except Exception as exc:
        print(f"無法儲存按住時間設定：{exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="clockwork", description="Clockwork PDF 本機文件工具")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--diagnose", action="store_true", help="檢查安裝與本機功能，不啟動常駐程式")
    mode.add_argument("--preview", action="store_true", help="顯示工具輪盤預覽；供 Linux/macOS 開發測試")
    parser.add_argument("--category", choices=[category["id"] for category in CATEGORIES], help="預覽指定工具分類")
    args = parser.parse_args(argv)
    if args.diagnose:
        print(diagnostic_report())
        return 0
    if args.preview:
        return _preview(args.category)
    if args.category:
        parser.error("--category 只能與 --preview 一起使用")
    return _run_tray()


if __name__ == "__main__":
    raise SystemExit(main())

