"""Focused interaction tests for the clock wheel's pointer contract."""

from __future__ import annotations

import os
import math

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from clockwork_pdf.ui.wheel import CATEGORIES, DESIGN_CENTER, SECTOR_INNER_RADIUS, ClockWheel

_APP_INSTANCE: QApplication | None = None


def _app() -> QApplication:
    global _APP_INSTANCE
    app = QApplication.instance()
    if app is not None:
        _APP_INSTANCE = app
    elif _APP_INSTANCE is None:
        _APP_INSTANCE = QApplication([])
    return _APP_INSTANCE


def _point_at(wheel: ClockWheel, angle: float, radius: float = 320.0) -> QPoint:
    local = QPoint(
        round(DESIGN_CENTER + radius * math.cos(math.radians(angle))),
        round(DESIGN_CENTER + radius * math.sin(math.radians(angle))),
    )
    return wheel.mapToGlobal(local)


def test_sector_angles_follow_roman_clock_order() -> None:
    _app()
    wheel = ClockWheel()
    wheel.move(100, 100)

    # I sits at one o'clock; XII is the top sector.
    for index, category in enumerate(CATEGORIES):
        angle = -60 + index * 30
        wheel.update_pointer(_point_at(wheel, angle))
        assert wheel.current_category_id == category.id

    assert CATEGORIES[0].roman == "I"
    assert CATEGORIES[-1].roman == "XII"
    assert CATEGORIES[-1].id == "settings"
    wheel.close()


def test_release_in_hub_or_outside_cancels() -> None:
    _app()
    wheel = ClockWheel()
    wheel.move(100, 100)
    results: list[str] = []
    wheel.selected.connect(lambda category_id: results.append(f"selected:{category_id}"))
    wheel.canceled.connect(lambda: results.append("canceled"))

    wheel._active = True
    wheel.update_pointer(_point_at(wheel, -60, radius=SECTOR_INNER_RADIUS - 8))
    wheel.finish_selection()
    assert results == ["canceled"]

    wheel._active = True
    wheel.update_pointer(wheel.mapToGlobal(QPoint(8, 8)))
    wheel.finish_selection()
    assert results == ["canceled", "canceled"]
    wheel.close()


def test_release_commits_the_hovered_category() -> None:
    _app()
    wheel = ClockWheel()
    wheel.move(100, 100)
    results: list[str] = []
    wheel.selected.connect(results.append)

    wheel._active = True
    wheel.update_pointer(_point_at(wheel, 30))  # IV / compress.
    assert wheel.current_category_id == "compress"
    wheel.finish_selection()
    assert results == ["compress"]
    wheel.close()
