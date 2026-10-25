from __future__ import annotations

from pathlib import Path

from clockwork_pdf.platform import integration


class FakeUser32:
    def __init__(
        self,
        *,
        iconic: bool = False,
        foreground_accepted: bool = True,
        foreground_window: int = 0,
        topmost: bool = False,
        raise_on_foreground_call: int | None = None,
    ) -> None:
        self.iconic = iconic
        self.foreground_accepted = foreground_accepted
        self.foreground_window = foreground_window
        self.exstyle = integration.WS_EX_TOPMOST if topmost else 0
        self.raise_on_foreground_call = raise_on_foreground_call
        self.foreground_call_count = 0
        self.calls: list[tuple[object, ...]] = []

    def IsIconic(self, hwnd: int) -> bool:
        self.calls.append(("IsIconic", hwnd))
        return self.iconic

    def ShowWindow(self, hwnd: int, command: int) -> bool:
        self.calls.append(("ShowWindow", hwnd, command))
        return True

    def SetWindowPos(
        self, hwnd: int, insert_after: int, x: int, y: int,
        width: int, height: int, flags: int,
    ) -> bool:
        self.calls.append(("SetWindowPos", hwnd, insert_after, x, y, width, height, flags))
        if insert_after == integration.HWND_TOPMOST:
            self.exstyle |= integration.WS_EX_TOPMOST
        elif insert_after == integration.HWND_NOTOPMOST:
            self.exstyle &= ~integration.WS_EX_TOPMOST
        return True

    def BringWindowToTop(self, hwnd: int) -> bool:
        self.calls.append(("BringWindowToTop", hwnd))
        return True

    def SetForegroundWindow(self, hwnd: int) -> bool:
        self.calls.append(("SetForegroundWindow", hwnd))
        self.foreground_call_count += 1
        if self.foreground_call_count == self.raise_on_foreground_call:
            raise RuntimeError("simulated activation failure")
        if self.foreground_accepted:
            self.foreground_window = hwnd
        return self.foreground_accepted

    def GetForegroundWindow(self) -> int:
        self.calls.append(("GetForegroundWindow",))
        return self.foreground_window

    def GetWindowLongPtrW(self, hwnd: int, index: int) -> int:
        self.calls.append(("GetWindowLongPtrW", hwnd, index))
        return self.exstyle


def test_front_helper_restores_minimized_window_then_keeps_wheel_topmost() -> None:
    api = FakeUser32(iconic=True)

    assert integration._bring_window_to_front_using_api(0x1234, True, api)

    assert api.calls == [
        ("IsIconic", 0x1234),
        ("ShowWindow", 0x1234, integration.SW_RESTORE),
        (
            "SetWindowPos", 0x1234, integration.HWND_TOPMOST, 0, 0, 0, 0,
            integration.SWP_NOMOVE | integration.SWP_NOSIZE | integration.SWP_SHOWWINDOW,
        ),
        ("BringWindowToTop", 0x1234),
        ("SetForegroundWindow", 0x1234),
        ("GetForegroundWindow",),
    ]


def test_front_helper_keeps_regular_workbench_out_of_topmost_band() -> None:
    api = FakeUser32(iconic=False)

    assert integration._bring_window_to_front_using_api(0x2345, False, api)

    assert [call[0] for call in api.calls] == [
        "IsIconic", "BringWindowToTop", "SetForegroundWindow", "GetForegroundWindow",
    ]
    assert not any(call[0] == "SetWindowPos" for call in api.calls)


def test_front_helper_reports_current_foreground_when_request_is_denied() -> None:
    api = FakeUser32(foreground_accepted=False, foreground_window=0x3456)

    assert integration._bring_window_to_front_using_api(0x3456, False, api)
    assert api.calls[-1] == ("GetForegroundWindow",)

    denied = FakeUser32(foreground_accepted=False, foreground_window=0x4567)
    assert not integration._bring_window_to_front_using_api(0x3456, False, denied)


def test_denied_background_request_uses_bounded_topmost_bump_and_restores_band() -> None:
    api = FakeUser32(foreground_accepted=False, foreground_window=0x4567)

    assert not integration._bring_window_to_front_using_api(0x3456, False, api)

    positions = [call[2] for call in api.calls if call[0] == "SetWindowPos"]
    assert positions == [integration.HWND_TOPMOST, integration.HWND_NOTOPMOST]
    assert api.exstyle & integration.WS_EX_TOPMOST == 0
    assert api.calls.count(("SetForegroundWindow", 0x3456)) == 3


def test_existing_topmost_state_is_preserved_on_denied_background_request() -> None:
    api = FakeUser32(
        foreground_accepted=False,
        foreground_window=0x4567,
        topmost=True,
    )

    assert not integration._bring_window_to_front_using_api(0x3456, False, api)

    assert not any(call[0] == "SetWindowPos" for call in api.calls)
    assert api.exstyle & integration.WS_EX_TOPMOST


def test_transient_topmost_state_is_restored_when_activation_raises() -> None:
    api = FakeUser32(
        foreground_accepted=False,
        foreground_window=0x4567,
        raise_on_foreground_call=2,
    )

    assert not integration._bring_window_to_front_using_api(0x3456, False, api)

    positions = [call[2] for call in api.calls if call[0] == "SetWindowPos"]
    assert positions == [integration.HWND_TOPMOST, integration.HWND_NOTOPMOST]
    assert api.exstyle & integration.WS_EX_TOPMOST == 0


def test_front_helper_rejects_invalid_handle_and_is_safe_off_windows() -> None:
    api = FakeUser32()
    assert not integration._bring_window_to_front_using_api(0, True, api)
    assert api.calls == []
    assert integration.bring_window_to_front(0x1234) is False
    assert integration.bring_window_to_foreground(0x1234) is False


def test_packaged_runtime_autostart_prefers_branded_launcher(
    tmp_path: Path, monkeypatch,
) -> None:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    launcher = tmp_path / "ClockworkPDF.exe"
    launcher.touch()
    monkeypatch.setattr(integration.sys, "executable", str(runtime / "pythonw.exe"))
    monkeypatch.setattr(integration.sys, "frozen", False, raising=False)

    assert integration._startup_command() == integration.subprocess.list2cmdline([str(launcher)])


def test_development_and_frozen_autostart_commands_are_preserved(monkeypatch) -> None:
    monkeypatch.setattr(integration.sys, "executable", r"C:\Python\python.exe")
    monkeypatch.setattr(integration.sys, "frozen", False, raising=False)
    assert integration._startup_command() == integration.subprocess.list2cmdline(
        [r"C:\Python\python.exe", "-m", "clockwork_pdf"]
    )

    monkeypatch.setattr(integration.sys, "frozen", True, raising=False)
    assert integration._startup_command() == integration.subprocess.list2cmdline(
        [r"C:\Python\python.exe"]
    )
