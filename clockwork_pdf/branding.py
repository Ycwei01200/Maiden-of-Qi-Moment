"""Shared application identity and image resources."""

from __future__ import annotations

import sys
from importlib.resources import as_file, files


APP_USER_MODEL_ID = "ClockworkPDF.App"
APP_ICON_RESOURCE = ("resources", "branding", "app-icon.png")


def _icon_resource():
    resource = files("clockwork_pdf")
    for part in APP_ICON_RESOURCE:
        resource = resource.joinpath(part)
    if not resource.is_file():
        raise FileNotFoundError(
            "Clockwork PDF app icon is missing: " + "/".join(APP_ICON_RESOURCE)
        )
    return resource


def get_app_pixmap(size: int | None = None):
    """Load the shared transparent app artwork into a Qt pixmap.

    The pixmap owns its image data after the temporary resource path closes,
    which also supports packages loaded from a non-filesystem resource store.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap

    with as_file(_icon_resource()) as icon_path:
        pixmap = QPixmap(str(icon_path))
    if pixmap.isNull():
        raise RuntimeError("Clockwork PDF app icon could not be decoded.")
    if size is not None:
        if size < 1:
            raise ValueError("Pixmap size must be a positive integer.")
        pixmap = pixmap.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return pixmap


def get_app_icon():
    """Return a QIcon backed by the app's shared branding artwork."""
    from PySide6.QtGui import QIcon

    return QIcon(get_app_pixmap())


def set_windows_app_user_model_id() -> bool:
    """Set the stable Windows taskbar identity before QApplication creation.

    Returns ``False`` on non-Windows platforms or when Windows rejects the
    identifier. A failed identity call should not prevent the local app from
    starting.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_long
        return setter(APP_USER_MODEL_ID) == 0
    except (AttributeError, OSError):
        return False
