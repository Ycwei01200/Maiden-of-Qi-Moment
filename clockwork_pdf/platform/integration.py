"""Small Windows integration helpers used by the tray application.

The app remains local-only: settings and history are ordinary JSON files in
the user's application data directory, autostart is a per-user Run entry, and
single-instance enforcement does not require administrator privileges.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

APP_NAME = "ClockworkPDF"
RUN_VALUE_NAME = "Clockwork PDF"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_MUTEX_NAME = r"Local\ClockworkPDF.SingleInstance"
DEFAULT_CONFIG: dict[str, Any] = {"autostart": True, "hold_ms": 800}

_single_instance_handle: int | None = None
_single_instance_file = None


def data_dir() -> Path:
    """Return the per-user directory for settings and processing history."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / "clockwork_pdf"
    return Path.home() / ".local" / "share" / "clockwork_pdf"


def config_path() -> Path:
    """Return the path to the user configuration JSON file."""
    return data_dir() / "config.json"


def history_path() -> Path:
    """Return the path to the local operation history JSON file."""
    return data_dir() / "history.json"


def load_config() -> dict[str, Any]:
    """Load user settings, supplying defaults for missing or invalid files."""
    path = config_path()
    try:
        # PowerShell 5.1's Set-Content -Encoding UTF8 writes a BOM. Accept that
        # on user-authored config while continuing to save plain UTF-8 below.
        with path.open("r", encoding="utf-8-sig") as stream:
            loaded = json.load(stream)
    except (OSError, json.JSONDecodeError):
        loaded = {}
    config = dict(DEFAULT_CONFIG)
    if isinstance(loaded, dict):
        config.update(loaded)
    return config


def save_config(config: dict[str, Any]) -> None:
    """Atomically save settings while retaining the app's default keys."""
    if not isinstance(config, dict):
        raise TypeError("config must be a dictionary")
    payload = dict(DEFAULT_CONFIG)
    payload.update(config)
    _write_json(config_path(), payload)


def load_history() -> list[dict[str, Any]]:
    """Load locally stored history rows, returning an empty list if absent."""
    path = history_path()
    try:
        with path.open("r", encoding="utf-8") as stream:
            loaded = json.load(stream)
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(loaded, list):
        return [item for item in loaded if isinstance(item, dict)]
    return []


def save_history(items: list[dict[str, Any]]) -> None:
    """Atomically persist history rows as local JSON."""
    if not isinstance(items, list):
        raise TypeError("history items must be a list")
    _write_json(history_path(), items)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temp_name = stream.name
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def set_autostart(enabled: bool) -> None:
    """Enable or disable login startup in the current Windows user profile.

    The Run entry is written under HKCU and never needs administrator rights.
    This raises a clear error on other operating systems.
    """
    if os.name != "nt":
        raise OSError("Windows login autostart is available only on Windows.")
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE_NAME)
            except FileNotFoundError:
                pass


def autostart_enabled() -> bool:
    """Return whether this user's Windows Run entry points at Clockwork PDF."""
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
    except FileNotFoundError:
        return False
    # The value name is app-specific, while the command may be either a
    # frozen executable path or ``python -m clockwork_pdf``.
    return isinstance(value, str) and bool(value.strip())


def _startup_command() -> str:
    executable = sys.executable
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([executable])
    # The NSIS distribution keeps the embedded interpreter under ``runtime``
    # and installs a small branded launcher next to that directory. Use the
    # launcher for the HKCU Run entry so Windows associates the taskbar window
    # with Clockwork PDF instead of pythonw.exe.
    runtime_dir = Path(executable).resolve().parent
    launcher = runtime_dir.parent / "ClockworkPDF.exe"
    if runtime_dir.name.casefold() == "runtime" and launcher.is_file():
        return subprocess.list2cmdline([str(launcher)])
    return subprocess.list2cmdline([executable, "-m", "clockwork_pdf"])


def acquire_single_instance() -> bool:
    """Acquire a per-user process lock; return False if another copy owns it."""
    global _single_instance_handle, _single_instance_file
    if _single_instance_handle is not None or _single_instance_file is not None:
        return True

    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, True, WINDOWS_MUTEX_NAME)
        if not handle:
            code = ctypes.get_last_error()
            raise OSError(code, f"CreateMutexW failed with error {code}")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _single_instance_handle = int(handle)
        return True

    # The file lock makes the helper useful during local development too.
    import fcntl

    lock_path = data_dir() / "instance.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = lock_path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return False
    stream.seek(0)
    stream.truncate()
    stream.write(f"{os.getpid()}\n")
    stream.flush()
    _single_instance_file = stream
    return True


def release_single_instance() -> None:
    """Release the process lock if this process owns it."""
    global _single_instance_handle, _single_instance_file
    if _single_instance_handle is not None and os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle(_single_instance_handle)
        _single_instance_handle = None
    if _single_instance_file is not None:
        try:
            import fcntl

            fcntl.flock(_single_instance_file.fileno(), fcntl.LOCK_UN)
        finally:
            _single_instance_file.close()
            _single_instance_file = None


def open_path(path: str | os.PathLike[str]) -> None:
    """Open a file or folder with the user's platform default application."""
    target = os.fspath(path)
    if os.name == "nt":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040


def _load_user32_for_foreground():
    """Load user32 with pointer-sized HWND signatures for 64-bit Windows."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    return user32


def _bring_window_to_front_using_api(hwnd: int, keep_topmost: bool, api: Any) -> bool:
    """Apply the focus request through a Win32-shaped API object.

    Keeping this small seam separate lets Linux tests exercise the ordering
    and fallback behavior without importing Windows-only modules.
    """
    if hwnd <= 0:
        return False

    if api.IsIconic(hwnd):
        api.ShowWindow(hwnd, SW_RESTORE)

    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
    if keep_topmost:
        # HWND_TOPMOST is the documented -1 insert-after value. ctypes
        # converts it to a pointer-sized HWND on 64-bit Windows.
        api.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        api.BringWindowToTop(hwnd)
        api.SetForegroundWindow(hwnd)
        return int(api.GetForegroundWindow() or 0) == hwnd

    api.BringWindowToTop(hwnd)
    api.SetForegroundWindow(hwnd)
    if int(api.GetForegroundWindow() or 0) == hwnd:
        return True

    # A background process may be denied SetForegroundWindow even after a
    # user gesture. Temporarily move an ordinary window into the topmost band,
    # try activation once more, and always return it to its original band.
    # Existing topmost windows are left there without toggling their state.
    original_style = api.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if original_style & WS_EX_TOPMOST:
        return False
    try:
        try:
            api.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            api.BringWindowToTop(hwnd)
            api.SetForegroundWindow(hwnd)
        finally:
            # Run this even if promotion, activation, or a mocked/native API
            # call fails after the window has entered the topmost band.
            api.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    except Exception:
        pass

    try:
        api.BringWindowToTop(hwnd)
        api.SetForegroundWindow(hwnd)
        return int(api.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


def bring_window_to_front(hwnd: int, keep_topmost: bool = False) -> bool:
    """Best-effort restore and activate a native window on Windows.

    The function does not inject input or change system foreground-lock
    settings. If Windows denies a regular foreground request, it briefly
    promotes a non-topmost window, retries once, and restores its original
    z-order band. If ``keep_topmost`` is true, the window remains in the
    topmost band for UI such as the floating wheel. The return value reports
    whether the window is actually foreground after these attempts. The caller
    should invoke this on the UI thread and may retry on a short Qt timer after
    showing the widget.
    """
    if os.name != "nt":
        return False
    try:
        target = int(hwnd)
        return _bring_window_to_front_using_api(
            target,
            bool(keep_topmost),
            _load_user32_for_foreground(),
        )
    except Exception:
        return False


def bring_window_to_foreground(hwnd: int) -> bool:
    """Compatibility wrapper for callers that do not request topmost state."""
    return bring_window_to_front(hwnd, keep_topmost=False)

