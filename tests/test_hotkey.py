from __future__ import annotations

import pytest

from clockwork_pdf.platform.hotkey import (
    HookAction,
    TabHoldStateMachine,
    VK_ESCAPE,
    VK_TAB,
)


def test_short_unmodified_tab_is_suppressed_then_replayed() -> None:
    machine = TabHoldStateMachine(hold_ms=800)

    down = machine.handle_key(VK_TAB, True, 1.0)
    up = machine.handle_key(VK_TAB, False, 1.12)

    assert down.suppress
    assert up.suppress
    assert up.actions == (HookAction("replay_tab"),)
    assert machine.phase == "idle"
    assert not machine.tab_down


def test_repeat_tab_does_not_restart_timer_or_leak_into_the_foreground() -> None:
    machine = TabHoldStateMachine(hold_ms=800)

    assert machine.handle_key(VK_TAB, True, 10.0).suppress
    assert machine.handle_key(VK_TAB, True, 10.6).suppress  # keyboard repeat
    assert machine.tick(10.79) == ()
    assert machine.tick(10.8) == (HookAction("show"),)
    assert machine.tick(12.0) == ()
    assert machine.handle_key(VK_TAB, True, 12.1).suppress
    assert machine.handle_key(VK_TAB, False, 12.2).actions == (HookAction("release"),)


@pytest.mark.parametrize("modifier", [0xA0, 0xA2, 0xA4, 0x5B])
def test_modifier_tab_combinations_pass_through_without_showing_wheel(modifier: int) -> None:
    machine = TabHoldStateMachine(hold_ms=800)

    down = machine.handle_key(VK_TAB, True, 1.0, modifiers=(modifier,))
    repeat = machine.handle_key(VK_TAB, True, 2.0)
    up = machine.handle_key(VK_TAB, False, 2.1)

    assert not down.suppress
    assert not repeat.suppress
    assert not up.suppress
    assert down.actions == repeat.actions == up.actions == ()
    assert machine.phase == "idle"


def test_other_key_during_pending_tab_replays_tab_down_before_passing_key() -> None:
    machine = TabHoldStateMachine(hold_ms=800)
    machine.handle_key(VK_TAB, True, 1.0)

    other_key = machine.handle_key(0x41, True, 1.2)  # A
    repeat = machine.handle_key(VK_TAB, True, 1.3)
    tab_up = machine.handle_key(VK_TAB, False, 1.4)

    assert not other_key.suppress
    assert other_key.actions == (HookAction("replay_tab_down"),)
    assert not repeat.suppress
    assert not tab_up.suppress
    assert machine.phase == "idle"


def test_release_at_exact_threshold_shows_once_then_releases() -> None:
    machine = TabHoldStateMachine(hold_ms=800)
    machine.handle_key(VK_TAB, True, 4.0)

    result = machine.handle_key(VK_TAB, False, 4.8)

    assert result.suppress
    assert result.actions == (HookAction("show"), HookAction("release"))
    assert machine.phase == "idle"


def test_escape_cancels_pending_tab_and_consumes_escape_pair() -> None:
    machine = TabHoldStateMachine(hold_ms=800)
    machine.handle_key(VK_TAB, True, 0.0)

    esc_down = machine.handle_key(VK_ESCAPE, True, 0.2)
    repeated_esc = machine.handle_key(VK_ESCAPE, True, 0.3)
    esc_up = machine.handle_key(VK_ESCAPE, False, 0.4)
    tab_up = machine.handle_key(VK_TAB, False, 0.5)

    assert esc_down.suppress and esc_down.actions == ()
    assert repeated_esc.suppress and repeated_esc.actions == ()
    assert esc_up.suppress and esc_up.actions == ()
    assert tab_up.suppress and tab_up.actions == ()
    assert machine.tick(3.0) == ()
    assert machine.phase == "idle"


def test_escape_cancels_visible_hold_once_without_release_action() -> None:
    machine = TabHoldStateMachine(hold_ms=800)
    machine.handle_key(VK_TAB, True, 2.0)
    assert machine.tick(2.8) == (HookAction("show"),)

    first = machine.handle_key(VK_ESCAPE, True, 2.9)
    repeated = machine.handle_key(VK_ESCAPE, True, 3.0)
    machine.handle_key(VK_ESCAPE, False, 3.1)
    tab_up = machine.handle_key(VK_TAB, False, 3.2)

    assert first.suppress and first.actions == (HookAction("cancel"),)
    assert repeated.suppress and repeated.actions == ()
    assert tab_up.suppress and tab_up.actions == ()
    assert machine.phase == "idle"


def test_escape_outside_a_tab_gesture_remains_an_ordinary_key() -> None:
    machine = TabHoldStateMachine()

    assert not machine.handle_key(VK_ESCAPE, True, 1.0).suppress
    assert not machine.handle_key(VK_ESCAPE, False, 1.1).suppress


def test_next_tap_works_after_a_cancelled_gesture() -> None:
    machine = TabHoldStateMachine()
    machine.handle_key(VK_TAB, True, 0.0)
    machine.handle_key(VK_ESCAPE, True, 0.1)
    machine.handle_key(VK_ESCAPE, False, 0.2)
    machine.handle_key(VK_TAB, False, 0.3)

    machine.handle_key(VK_TAB, True, 2.0)
    replay = machine.handle_key(VK_TAB, False, 2.2)

    assert replay.actions == (HookAction("replay_tab"),)


def test_shutdown_preserves_pending_tab_down_and_cancels_active_wheel() -> None:
    pending = TabHoldStateMachine()
    pending.handle_key(VK_TAB, True, 0.0)
    assert pending.shutdown() == (HookAction("replay_tab_down"),)

    active = TabHoldStateMachine()
    active.handle_key(VK_TAB, True, 0.0)
    active.tick(0.8)
    assert active.shutdown() == (HookAction("cancel"),)


def test_set_hold_ms_changes_a_pending_gesture_deadline() -> None:
    machine = TabHoldStateMachine(hold_ms=800)
    machine.handle_key(VK_TAB, True, 0.0)
    machine.set_hold_ms(300)

    assert machine.tick(0.299) == ()
    assert machine.tick(0.3) == (HookAction("show"),)


@pytest.mark.parametrize("hold_ms", [0, -1, 60_001, True, 800.0])
def test_hold_threshold_must_be_a_positive_integer(hold_ms: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        TabHoldStateMachine(hold_ms=hold_ms)  # type: ignore[arg-type]

