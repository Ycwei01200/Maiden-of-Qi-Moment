"""The app icon resource and native app identity remain shared."""

from __future__ import annotations

import os
from pathlib import Path
import tomllib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from clockwork_pdf import __version__
from clockwork_pdf import branding


_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    instance = QApplication.instance()
    if instance is not None:
        _APP = instance
    elif _APP is None:
        _APP = QApplication([])
    return _APP


def test_version_is_bumped_for_branding_release() -> None:
    assert __version__ == "0.1.1"
    with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as stream:
        assert tomllib.load(stream)["project"]["version"] == __version__


def test_app_icon_uses_transparent_packaged_artwork() -> None:
    _app()
    pixmap = branding.get_app_pixmap()
    assert not pixmap.isNull()
    assert pixmap.toImage().hasAlphaChannel()
    assert pixmap.toImage().pixelColor(0, 0).alpha() == 0

    icon = branding.get_app_icon()
    assert not icon.isNull()
    assert not icon.pixmap(32, 32).isNull()


def test_app_user_model_id_is_a_noop_outside_windows(monkeypatch) -> None:
    monkeypatch.setattr(branding.sys, "platform", "linux")
    assert branding.set_windows_app_user_model_id() is False
