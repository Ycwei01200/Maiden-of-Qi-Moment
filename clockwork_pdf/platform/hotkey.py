"""Global Tab hold detection for Windows.

The state machine is deliberately independent of Win32 so its timing and
cancel behavior can be tested on any host.  The Windows adapter installs a
low-level keyboard hook on its own message-pump thread.  Its hook procedure
only inspects the event, updates the state machine, and returns; hold timing,
synthetic replay, and application callbacks are handled by the pump loop.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import logging
import sys
import threading
import time
from typing import Callable, Iterable

logger = logging.getLogger(__name__)

VK_TAB = 0x09
VK_ESCAPE = 0x1B

# Side-specific virtual key codes let a delayed replay preserve the modifier
# state that existed when Tab was first pressed.
MODIFIER_VKS = frozenset({
    0xA0, 0xA1,  # left/right Shift
    0xA2, 0xA3,  # left/right Ctrl
    0xA4, 0xA5,  # left/right Alt
    0x5B, 0x5C,  # left/right Windows key
})


@dataclass(frozen=True)
class HookAction:
    """An effect requested by the pure gesture state machine."""

    kind: str
    modifiers: frozenset[int] = frozenset()


@dataclass(frozen=True)
class KeyDisposition:
    """Whether a key event should be swallowed and any effects it caused."""

    suppress: bool = False
    actions: tuple[HookAction, ...] = ()


class TabHoldStateMachine:
    """Pure state machine for a delayed global Tab gesture.

    ``handle_key`` accepts only Tab and Escape events.  A Tab down is held
    until its matching up can be classified as a tap or an 800ms hold.  The
    caller must tick while the key is down, even when no other key events
    arrive.  Repeated Tab downs are swallowed without restarting the clock.
    """

    _VALID_PHASES = {"idle", "pending", "active", "cancelled", "bypass"}

    def __init__(self, hold_ms: int = 800) -> None:
        self._hold_ms = _validate_hold_ms(hold_ms)
        self.phase = "idle"
        self.tab_down = False
        self._started_at: float | None = None
        self._modifiers_at_press: frozenset[int] = frozenset()
        self._esc_suppressed = False

    @property
    def hold_ms(self) -> int:
        return self._hold_ms

    def set_hold_ms(self, hold_ms: int) -> None:
        self._hold_ms = _validate_hold_ms(hold_ms)

    @property
    def modifiers_at_press(self) -> frozenset[int]:
        return self._modifiers_at_press

    def tick(self, now: float) -> tuple[HookAction, ...]:
        """Advance time and emit the one-shot show action at the threshold."""
        if self.phase != "pending" or self._started_at is None:
            return ()
        # A tiny sub-microsecond tolerance avoids rejecting an exact threshold
        # because binary floats represent values such as 4.8 - 4.0 slightly
        # below 0.8. It is far smaller than any real input-timing resolution.
        if (now - self._started_at) * 1000.0 + 1e-6 < self._hold_ms:
            return ()
        self.phase = "active"
        return (HookAction("show"),)

    def handle_key(
        self,
        vk_code: int,
        is_down: bool,
        now: float,
        modifiers: Iterable[int] = (),
    ) -> KeyDisposition:
        """Consume relevant events and describe resulting effects.

        Time is advanced before processing the event so a release arriving at
        the exact threshold is treated as a completed hold.
        """
        actions = list(self.tick(now))

        if vk_code == VK_TAB:
            if is_down:
                if self.phase == "idle":
                    self.tab_down = True
                    self._modifiers_at_press = frozenset(
                        int(vk) for vk in modifiers if int(vk) in MODIFIER_VKS
                    )
                    if self._modifiers_at_press:
                        # Modifier+Tab combinations (including Shift+Tab,
                        # Ctrl+Tab and Alt+Tab) remain native keyboard input.
                        self.phase = "bypass"
                    else:
                        self.phase = "pending"
                        self._started_at = now
                # A repeat (or an unexpected duplicate down) must not reset
                # the original deadline. Bypassed modifier chords stay native.
                return KeyDisposition(self.phase != "bypass", tuple(actions))

            if not self.tab_down:
                return KeyDisposition(False, tuple(actions))

            if self.phase == "bypass":
                self._reset_gesture()
                return KeyDisposition(False, tuple(actions))

            if self.phase == "pending":
                actions.append(HookAction("replay_tab", self._modifiers_at_press))
            elif self.phase == "active":
                actions.append(HookAction("release"))
            # A cancelled gesture is intentionally eaten through key-up.
            self._reset_gesture()
            return KeyDisposition(True, tuple(actions))

        if vk_code == VK_ESCAPE:
            if is_down:
                if self._esc_suppressed:
                    return KeyDisposition(True, tuple(actions))
                if self.phase in {"pending", "active", "cancelled"}:
                    if self.phase == "active":
                        actions.append(HookAction("cancel"))
                    self.phase = "cancelled"
                    self._esc_suppressed = True
                    return KeyDisposition(True, tuple(actions))
                return KeyDisposition(False, tuple(actions))

            if self._esc_suppressed:
                self._esc_suppressed = False
                return KeyDisposition(True, tuple(actions))
            return KeyDisposition(False, tuple(actions))

        if self.phase == "pending":
            # A second key during a pending Tab press means this is ordinary
            # keyboard input. Replay the held Tab-down before allowing the
            # current key through, then pass repeats and the real Tab-up
            # through in order. The native adapter performs this one replay
            # synchronously in its callback to preserve event ordering.
            self.phase = "bypass"
            self._started_at = None
            actions.append(HookAction("replay_tab_down", self._modifiers_at_press))
        return KeyDisposition(False, tuple(actions))

    def shutdown(self) -> tuple[HookAction, ...]:
        """End a gesture cleanly when the native hook is being removed.

        If a tap is still physically held, replay its Tab down before
        unhooking; the real key-up will then pass through normally.  If the
        physical release has already happened, replay a full tap.  An active
        wheel is cancelled during shutdown.
        """
        actions: list[HookAction] = []
        if self.phase == "pending":
            if self.tab_down:
                actions.append(HookAction("replay_tab_down", self._modifiers_at_press))
            else:
                actions.append(HookAction("replay_tab", self._modifiers_at_press))
        elif self.phase == "active":
            actions.append(HookAction("cancel"))
        self._reset_gesture()
        self._esc_suppressed = False
        return tuple(actions)

    def _reset_gesture(self) -> None:
        self.phase = "idle"
        self.tab_down = False
        self._started_at = None
        self._modifiers_at_press = frozenset()


def _validate_hold_ms(hold_ms: int) -> int:
    if isinstance(hold_ms, bool) or not isinstance(hold_ms, int):
        raise TypeError("hold_ms must be an integer number of milliseconds")
    if not 1 <= hold_ms <= 60_000:
        raise ValueError("hold_ms must be between 1 and 60000 milliseconds")
    return hold_ms


class HoldTabHook:
    """Windows low-level keyboard hook for the global Tab hold gesture.

    The callbacks take no arguments.  They run on the hook thread and should
    only enqueue or emit a thread-safe GUI signal.  On Windows, a low-level
    hook cannot reliably inject replayed input into elevated applications
    when this process is running at a lower integrity level.
    """

    def __init__(
        self,
        on_show: Callable[[], None],
        on_release: Callable[[], None],
        on_cancel: Callable[[], None],
        hold_ms: int = 800,
    ) -> None:
        self.on_show = on_show
        self.on_release = on_release
        self.on_cancel = on_cancel
        self._machine = TabHoldStateMachine(hold_ms)
        self._thread: threading.Thread | None = None
        self._startup_event = threading.Event()
        self._stopped_event = threading.Event()
        self._stop_requested = threading.Event()
        self._startup_error: BaseException | None = None
        self._thread_id: int | None = None
        self._actions: deque[HookAction] = deque()
        self._state_lock = threading.Lock()
        self._native: dict[str, object] | None = None
        self._hook_handle: object | None = None
        self._hook_proc: object | None = None
        self._last_input_error: int | None = None

    @staticmethod
    def is_supported() -> bool:
        """Return whether this interpreter can install the native hook."""
        return sys.platform == "win32"

    @property
    def supported(self) -> bool:
        return self.is_supported()

    @property
    def last_input_error(self) -> int | None:
        """Last Win32 error recorded if a synthetic tap could not be replayed."""
        return self._last_input_error

    def start(self) -> None:
        """Install the hook, waiting until setup either succeeds or fails."""
        if not self.is_supported():
            raise RuntimeError("The global Tab hook is supported only on Windows.")
        if self._thread is not None and self._thread.is_alive():
            return

        self._startup_event.clear()
        self._stopped_event.clear()
        self._stop_requested.clear()
        self._startup_error = None
        self._thread = threading.Thread(
            target=self._thread_main,
            name="ClockworkPDF-TabHook",
            daemon=True,
        )
        self._thread.start()
        if not self._startup_event.wait(5.0):
            self.stop()
            raise RuntimeError("Timed out while starting the Windows keyboard hook.")
        if self._startup_error is not None:
            error = self._startup_error
            self.stop()
            raise RuntimeError(f"Could not install the Windows keyboard hook: {error}") from error

    def stop(self) -> None:
        """Stop the message pump and remove the hook. Safe to call repeatedly."""
        thread = self._thread
        if thread is None:
            return
        self._stop_requested.set()
        if self._thread_id is not None and self.is_supported():
            try:
                native = self._native or _load_win32()
                native["PostThreadMessageW"](
                    self._thread_id, native["WM_QUIT"], 0, 0
                )
            except Exception:
                logger.debug("Could not post WM_QUIT to hook thread", exc_info=True)
        if threading.current_thread() is not thread:
            thread.join(timeout=5.0)
            if thread.is_alive():
                logger.error("Windows keyboard hook thread did not stop within five seconds")

    def set_hold_ms(self, hold_ms: int) -> None:
        """Update the threshold; a pending gesture uses the new threshold."""
        hold_ms = _validate_hold_ms(hold_ms)
        with self._state_lock:
            self._machine.set_hold_ms(hold_ms)

    def _thread_main(self) -> None:
        try:
            self._native = _load_win32()
            self._thread_id = int(self._native["GetCurrentThreadId"]())
            # Force creation of this thread's message queue before the caller
            # can request shutdown with PostThreadMessageW.
            msg = self._native["MSG"]()
            self._native["PeekMessageW"](
                self._native["ctypes"].byref(msg), None, 0, 0,
                self._native["PM_NOREMOVE"],
            )
            self._install_hook()
            self._startup_event.set()
            self._message_loop()
        except BaseException as exc:
            self._startup_error = exc
            self._startup_event.set()
            logger.exception("Windows keyboard hook thread failed")
        finally:
            try:
                # Finish effects already produced by the last keyboard event,
                # then settle any held Tab before removing the hook. In
                # particular, replay_tab_down must precede the real Tab-up
                # that will pass through after unhooking.
                while self._actions:
                    self._dispatch_action(self._actions.popleft())
                # Flush a short Tab held when shutdown began, or close the
                # visible wheel before returning to the application.
                for action in self._machine.shutdown():
                    self._dispatch_action(action)
            except BaseException:
                logger.exception("Error while cleaning up the Windows keyboard hook")
            finally:
                if self._hook_handle is not None and self._native is not None:
                    self._native["UnhookWindowsHookEx"](self._hook_handle)
                    self._hook_handle = None
                if self._hook_proc is not None:
                    self._hook_proc = None
            self._thread_id = None
            self._stopped_event.set()

    def _install_hook(self) -> None:
        native = self._native
        assert native is not None
        callback_type = native["HOOKPROC"]

        def hook_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code != 0:
                return int(native["CallNextHookEx"](self._hook_handle, n_code, w_param, l_param))
            try:
                event = native["ctypes"].cast(
                    l_param, native["ctypes"].POINTER(native["KBDLLHOOKSTRUCT"])
                ).contents
                # Do not feed SendInput events back into the gesture machine.
                if event.flags & native["LLKHF_INJECTED"]:
                    return int(native["CallNextHookEx"](self._hook_handle, n_code, w_param, l_param))

                is_down = w_param in {
                    native["WM_KEYDOWN"], native["WM_SYSKEYDOWN"]
                }
                is_up = w_param in {
                    native["WM_KEYUP"], native["WM_SYSKEYUP"]
                }
                if is_down or is_up:
                    vk_code = int(event.vkCode)
                    modifiers = self._current_modifier_state() if (
                        vk_code == VK_TAB and is_down and self._machine.phase == "idle"
                    ) else ()
                    disposition = self._machine.handle_key(
                        vk_code, is_down, time.monotonic(), modifiers
                    )
                    for action in disposition.actions:
                        if action.kind == "replay_tab_down":
                            # This one replay precedes the non-Tab key that
                            # caused the gesture to switch to native pass-through.
                            self._dispatch_action(action)
                        else:
                            self._actions.append(action)
                    if disposition.suppress:
                        return 1
            except BaseException:
                # Never let a Python exception cross the native callback ABI.
                # Passing an event through is safer than leaving its key-up
                # trapped if anything in the adapter unexpectedly fails.
                logger.exception("Keyboard hook callback failed")
            return int(native["CallNextHookEx"](self._hook_handle, n_code, w_param, l_param))

        self._hook_proc = callback_type(hook_proc)
        module = native["GetModuleHandleW"](None)
        hook_handle = native["SetWindowsHookExW"](
            native["WH_KEYBOARD_LL"], self._hook_proc, module, 0
        )
        if not hook_handle:
            code = native["ctypes"].get_last_error()
            raise OSError(code, f"SetWindowsHookExW failed with error {code}")
        self._hook_handle = hook_handle

    def _message_loop(self) -> None:
        native = self._native
        assert native is not None
        msg = native["MSG"]()
        while not self._stop_requested.is_set():
            # A short wait lets the same thread service the low-level hook and
            # trigger the hold deadline even when the keyboard is otherwise
            # idle. It avoids sleeping inside the native hook callback.
            native["MsgWaitForMultipleObjects"](
                0, None, False, 16, native["QS_ALLINPUT"]
            )
            while native["PeekMessageW"](
                native["ctypes"].byref(msg), None, 0, 0, native["PM_REMOVE"]
            ):
                if msg.message == native["WM_QUIT"]:
                    self._stop_requested.set()
                    break
                native["TranslateMessage"](native["ctypes"].byref(msg))
                native["DispatchMessageW"](native["ctypes"].byref(msg))

            now = time.monotonic()
            self._actions.extend(self._machine.tick(now))
            while self._actions:
                self._dispatch_action(self._actions.popleft())

    def _current_modifier_state(self) -> frozenset[int]:
        native = self._native
        if native is None:
            return frozenset()
        return frozenset(
            vk for vk in MODIFIER_VKS
            if int(native["GetAsyncKeyState"](vk)) & 0x8000
        )

    def _dispatch_action(self, action: HookAction) -> None:
        if action.kind == "show":
            self._safe_callback(self.on_show)
        elif action.kind == "release":
            self._safe_callback(self.on_release)
        elif action.kind == "cancel":
            self._safe_callback(self.on_cancel)
        elif action.kind == "replay_tab":
            self._send_tab(action.modifiers, include_up=True)
        elif action.kind == "replay_tab_down":
            self._send_tab(action.modifiers, include_up=False)
        else:
            logger.warning("Ignoring unknown keyboard hook action %r", action.kind)

    @staticmethod
    def _safe_callback(callback: Callable[[], None]) -> None:
        try:
            callback()
        except BaseException:
            logger.exception("Clockwork PDF hotkey callback failed")

    def _send_tab(self, desired_modifiers: frozenset[int], include_up: bool) -> None:
        native = self._native
        if native is None:
            return
        current_modifiers = self._current_modifier_state()
        release_current = sorted(current_modifiers - desired_modifiers)
        press_desired = sorted(desired_modifiers - current_modifiers)
        events = []
        # Temporarily make the OS modifier state match the state captured on
        # Tab-down, then restore the user's current physical modifier state.
        events.extend((vk, native["KEYEVENTF_KEYUP"]) for vk in release_current)
        events.extend((vk, 0) for vk in press_desired)
        events.append((VK_TAB, 0))
        if include_up:
            events.append((VK_TAB, native["KEYEVENTF_KEYUP"]))
        events.extend((vk, native["KEYEVENTF_KEYUP"]) for vk in press_desired)
        events.extend((vk, 0) for vk in release_current)

        INPUT = native["INPUT"]
        KEYBDINPUT = native["KEYBDINPUT"]
        inputs = (INPUT * len(events))()
        for index, (vk, flags) in enumerate(events):
            inputs[index].type = native["INPUT_KEYBOARD"]
            inputs[index].ki = KEYBDINPUT(
                vk, 0, flags, 0, native["SELF_INJECTED_MARKER"]
            )
        sent = int(native["SendInput"](len(events), inputs, native["ctypes"].sizeof(INPUT)))
        if sent != len(events):
            self._last_input_error = int(native["ctypes"].get_last_error())
            logger.warning(
                "Tab replay sent %d of %d events (Win32 error %d); elevated target windows "
                "may reject input from this process",
                sent, len(events), self._last_input_error,
            )
        else:
            self._last_input_error = None


def _load_win32() -> dict[str, object]:
    """Load Win32 definitions with pointer-sized signatures for 64-bit Windows."""
    if sys.platform != "win32":
        raise RuntimeError("Win32 APIs are unavailable on this platform")

    import ctypes
    from ctypes import wintypes

    UINT = ctypes.c_uint32
    DWORD = ctypes.c_uint32
    WORD = ctypes.c_uint16
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    LRESULT = ctypes.c_ssize_t
    ULONG_PTR = ctypes.c_size_t
    HANDLE = ctypes.c_void_p

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hWnd", HANDLE),
            ("message", UINT),
            ("wParam", WPARAM),
            ("lParam", LPARAM),
            ("time", DWORD),
            ("pt", POINT),
        ]

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", DWORD),
            ("scanCode", DWORD),
            ("flags", DWORD),
            ("time", DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", WORD),
            ("wScan", WORD),
            ("dwFlags", DWORD),
            ("time", DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", DWORD),
            ("dwFlags", DWORD),
            ("time", DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]

    class INPUTUNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", DWORD), ("u", INPUTUNION)]

    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, HANDLE, DWORD]
    user32.SetWindowsHookExW.restype = HANDLE
    user32.CallNextHookEx.argtypes = [HANDLE, ctypes.c_int, WPARAM, LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [HANDLE]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), HANDLE, UINT, UINT, UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostThreadMessageW.argtypes = [DWORD, UINT, WPARAM, LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    user32.MsgWaitForMultipleObjects.argtypes = [
        DWORD, ctypes.POINTER(HANDLE), wintypes.BOOL, DWORD, DWORD
    ]
    user32.MsgWaitForMultipleObjects.restype = DWORD
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.SendInput.argtypes = [UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = UINT

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = DWORD
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = HANDLE

    return {
        "ctypes": ctypes,
        "MSG": MSG,
        "KBDLLHOOKSTRUCT": KBDLLHOOKSTRUCT,
        "KEYBDINPUT": KEYBDINPUT,
        "INPUT": INPUT,
        "HOOKPROC": HOOKPROC,
        "SetWindowsHookExW": user32.SetWindowsHookExW,
        "CallNextHookEx": user32.CallNextHookEx,
        "UnhookWindowsHookEx": user32.UnhookWindowsHookEx,
        "PeekMessageW": user32.PeekMessageW,
        "TranslateMessage": user32.TranslateMessage,
        "DispatchMessageW": user32.DispatchMessageW,
        "PostThreadMessageW": user32.PostThreadMessageW,
        "MsgWaitForMultipleObjects": user32.MsgWaitForMultipleObjects,
        "GetAsyncKeyState": user32.GetAsyncKeyState,
        "SendInput": user32.SendInput,
        "GetCurrentThreadId": kernel32.GetCurrentThreadId,
        "GetModuleHandleW": kernel32.GetModuleHandleW,
        "WH_KEYBOARD_LL": 13,
        "WM_KEYDOWN": 0x0100,
        "WM_KEYUP": 0x0101,
        "WM_SYSKEYDOWN": 0x0104,
        "WM_SYSKEYUP": 0x0105,
        "WM_QUIT": 0x0012,
        "QS_ALLINPUT": 0x04FF,
        "PM_REMOVE": 0x0001,
        "PM_NOREMOVE": 0x0000,
        "LLKHF_INJECTED": 0x0010,
        "KEYEVENTF_KEYUP": 0x0002,
        "INPUT_KEYBOARD": 1,
        "SELF_INJECTED_MARKER": 0x4357504446544142,
    }

