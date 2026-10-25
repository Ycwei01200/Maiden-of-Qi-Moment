"""Animated, screen-centred clock wheel for the Clockwork PDF tray app.

The wheel is drawn in Qt rather than assembled from bitmap artwork so it stays
sharp at different display scales.  Its painted style takes cues from the
provided clock reference: an aged ivory dial, engraved bronze, crimson accents
and a visible mechanical core.  No character artwork is included.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QCursor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget


@dataclass(frozen=True)
class WheelCategory:
    id: str
    label: str
    english: str
    roman: str


# The sector order follows the category registry: I is one o'clock and XII is
# top-centre.  Every sector uses its Traditional Chinese display name first.
CATEGORIES: tuple[WheelCategory, ...] = (
    WheelCategory("pdf_export", "匯出 PDF", "PDF EXPORT", "I"),
    WheelCategory("to_pdf", "轉為 PDF", "TO PDF", "II"),
    WheelCategory("pdf_images", "PDF 轉圖片", "PDF IMAGES", "III"),
    WheelCategory("compress", "壓縮 PDF", "COMPRESS", "IV"),
    WheelCategory("merge_split", "合併／拆分", "MERGE / SPLIT", "V"),
    WheelCategory("pages", "頁面整理", "PAGES", "VI"),
    WheelCategory("ocr", "OCR 辨識", "OCR", "VII"),
    WheelCategory("annotate", "註解標記", "ANNOTATE", "VIII"),
    WheelCategory("protect", "安全保護", "PROTECT", "IX"),
    WheelCategory("images", "圖片工具", "IMAGES", "X"),
    WheelCategory("advanced", "進階工具", "ADVANCED", "XI"),
    WheelCategory("settings", "設定", "SETTINGS", "XII"),
)

DESIGN_SIZE = 920
DESIGN_CENTER = DESIGN_SIZE / 2
SECTOR_INNER_RADIUS = 247.0
SECTOR_OUTER_RADIUS = 414.0
GEAR_FIELD_RADIUS = 237.0


def _point_at(radius: float, degrees: float) -> QPointF:
    radians = math.radians(degrees)
    return QPointF(DESIGN_CENTER + radius * math.cos(radians), DESIGN_CENTER + radius * math.sin(radians))


def _annular_sector(start_degrees: float, end_degrees: float, inner: float, outer: float) -> QPainterPath:
    """Return the ring-shaped path for an angular range (Qt's y-down angles)."""
    path = QPainterPath()
    first = _point_at(outer, start_degrees)
    path.moveTo(first)
    path.arcTo(QRectF(DESIGN_CENTER - outer, DESIGN_CENTER - outer, 2 * outer, 2 * outer), -start_degrees, -(end_degrees - start_degrees))
    path.lineTo(_point_at(inner, end_degrees))
    path.arcTo(QRectF(DESIGN_CENTER - inner, DESIGN_CENTER - inner, 2 * inner, 2 * inner), -end_degrees, end_degrees - start_degrees)
    path.closeSubpath()
    return path


def _gear_path(center: QPointF, radius: float, teeth: int, angle: float) -> QPainterPath:
    """Build a compact six-point-per-tooth spur gear silhouette."""
    path = QPainterPath()
    root = radius * 0.835
    tooth_outer = radius
    tooth_inner = radius * 0.91
    points: list[QPointF] = []
    # A tooth fills 46% of the pitch, leaving a visible valley between teeth.
    offsets = (0.0, 0.13, 0.24, 0.72, 0.83, 1.0)
    radii = (root, tooth_inner, tooth_outer, tooth_outer, tooth_inner, root)
    for tooth in range(teeth):
        for offset, r in zip(offsets, radii):
            a = math.radians(angle + (tooth + offset) * 360.0 / teeth)
            points.append(QPointF(center.x() + r * math.cos(a), center.y() + r * math.sin(a)))
    if points:
        path.moveTo(points[0])
        for point in points[1:]:
            path.lineTo(point)
        path.closeSubpath()
    return path


class ClockWheel(QWidget):
    """Transparent always-on-top 12-sector selector.

    The global hotkey owner calls ``show_for_screen`` after the hold threshold,
    forwards pointer positions through ``update_pointer``, and calls
    ``finish_selection`` when Tab is released.  Release in the gear hub or
    outside the sector band emits ``canceled``.
    """

    selected = Signal(str)
    canceled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(DESIGN_SIZE, DESIGN_SIZE)

        self._active = False
        self._highlight_index: int | None = None
        self._animation_phase = 0.0
        self._last_screen_geometry = QRect(0, 0, DESIGN_SIZE, DESIGN_SIZE)
        self._render_scale = 1.0
        installed_families = set(QFontDatabase.families())
        self._cjk_font_family = next(
            (
                family
                for family in (
                    "Microsoft JhengHei UI",
                    "Microsoft JhengHei",
                    "Noto Sans CJK TC",
                    "Noto Serif CJK TC",
                    "Microsoft YaHei UI",
                    "Microsoft YaHei",
                    "Noto Sans CJK SC",
                )
                if family in installed_families
            ),
            "Segoe UI",
        )
        cjk_metrics = QFontMetricsF(QFont(self._cjk_font_family, 13))
        self._supports_chinese_labels = all(
            cjk_metrics.inFontUcs4(ord(character))
            for category in CATEGORIES
            for character in category.label
            if ord(character) > 127
        )

        self._animation = QTimer(self)
        self._animation.setInterval(33)
        self._animation.timeout.connect(self._advance_animation)

    @property
    def current_category_id(self) -> str | None:
        """The hovered category ID, or ``None`` over the hub/outside the dial."""
        if self._highlight_index is None:
            return None
        return CATEGORIES[self._highlight_index].id

    @property
    def active(self) -> bool:
        return self._active

    def show_for_screen(self, screen: Any) -> None:
        """Centre the wheel on ``screen`` and size it to that display."""
        geometry = screen.geometry()
        self._last_screen_geometry = QRect(geometry)
        available = max(1, min(geometry.width(), geometry.height()))
        size = max(1, min(DESIGN_SIZE, round(available * 0.88)))
        self._render_scale = size / DESIGN_SIZE
        self.setFixedSize(size, size)
        self.move(geometry.center() - QPoint(size // 2, size // 2))
        self._active = True
        self._highlight_index = None
        self._animation_phase = 0.0
        self._animation.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self.update_pointer(QCursor.pos())
        self.update()

    def update_pointer(self, global_pos: QPoint | QPointF | tuple[int, int]) -> None:
        """Update the highlighted sector from a global desktop position."""
        if isinstance(global_pos, tuple):
            point = QPointF(float(global_pos[0]), float(global_pos[1]))
        else:
            point = QPointF(global_pos)
        local = self.mapFromGlobal(point.toPoint())
        sx = self.width() / DESIGN_SIZE
        sy = self.height() / DESIGN_SIZE
        dx = (local.x() + 0.5) / sx - DESIGN_CENTER
        dy = (local.y() + 0.5) / sy - DESIGN_CENTER
        radius = math.hypot(dx, dy)

        highlight: int | None = None
        if SECTOR_INNER_RADIUS <= radius <= SECTOR_OUTER_RADIUS:
            degrees = math.degrees(math.atan2(dy, dx))
            # I is centred at one o'clock; sector centres advance clockwise.
            highlight = int(((degrees + 60.0 + 15.0) % 360.0) // 30.0) % len(CATEGORIES)
        if self._highlight_index != highlight:
            self._highlight_index = highlight
            self.update()

    def finish_selection(self) -> None:
        """Commit the hovered sector, or cancel from the hub/outside area."""
        if not self._active:
            return
        if self.isVisible():
            self.update_pointer(QCursor.pos())
        category_id = self.current_category_id
        self._finish()
        if category_id is None:
            self.canceled.emit()
        else:
            self.selected.emit(category_id)

    def cancel(self) -> None:
        """Dismiss the active wheel without selecting a category."""
        if not self._active:
            return
        self._finish()
        self.canceled.emit()

    def _finish(self) -> None:
        self._active = False
        self._highlight_index = None
        self._animation.stop()
        self.hide()

    def _advance_animation(self) -> None:
        self._animation_phase = (self._animation_phase + 1.0) % 360.0
        # Polling keeps hover selection live even when the cursor leaves the
        # overlay's mouse area; the global Tab hook need not track mouse input.
        if self._active:
            self.update_pointer(QCursor.pos())
        self.update()

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        self.update_pointer(event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def paintEvent(self, event: Any) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.scale(self.width() / DESIGN_SIZE, self.height() / DESIGN_SIZE)

        self._paint_atmosphere(painter)
        self._paint_outer_frame(painter)
        self._paint_dial(painter)
        self._paint_gears(painter)
        self._paint_sector_labels(painter)
        self._paint_center_cap(painter)
        painter.end()

    def _paint_atmosphere(self, painter: QPainter) -> None:
        center = QPointF(DESIGN_CENTER, DESIGN_CENTER)
        halo = QRadialGradient(center, DESIGN_SIZE * 0.49)
        halo.setColorAt(0.0, QColor(11, 13, 19, 46))
        halo.setColorAt(0.54, QColor(12, 15, 21, 58))
        halo.setColorAt(0.77, QColor(13, 16, 23, 88))
        halo.setColorAt(0.92, QColor(21, 19, 24, 52))
        halo.setColorAt(1.0, QColor(17, 20, 27, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(8, 8, DESIGN_SIZE - 16, DESIGN_SIZE - 16))

        # Hairline radial filaments lend the surrounding darkness some depth.
        painter.save()
        painter.translate(DESIGN_CENTER, DESIGN_CENTER)
        for i in range(36):
            angle = i * 10 + 4
            alpha = 18 if i % 3 else 28
            pen = QPen(QColor(178, 115, 74, alpha), 1.0)
            painter.setPen(pen)
            painter.drawLine(QPointF(426, 0), QPointF(448 + (i % 4) * 3, 0))
            painter.rotate(10)
        painter.restore()

    def _paint_outer_frame(self, painter: QPainter) -> None:
        center = QPointF(DESIGN_CENTER, DESIGN_CENTER)

        # The silhouette uses nested bronze rails with a ruby light spill.
        painter.setPen(QPen(QColor(28, 19, 18, 210), 19))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, 424, 424)
        rim_gradient = QConicalGradient(center, -90)
        for pos, color in (
            (0.0, QColor("#edc98d")),
            (0.12, QColor("#69412b")),
            (0.28, QColor("#d2a468")),
            (0.46, QColor("#4c3024")),
            (0.62, QColor("#d8b078")),
            (0.78, QColor("#61372a")),
            (0.91, QColor("#d8ae76")),
            (1.0, QColor("#edc98d")),
        ):
            rim_gradient.setColorAt(pos, color)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(rim_gradient), 8))
        painter.drawEllipse(center, 419, 419)
        painter.setPen(QPen(QColor(255, 226, 168, 170), 1.5))
        painter.drawEllipse(center, 413, 413)
        painter.setPen(QPen(QColor(28, 18, 16, 205), 3))
        painter.drawEllipse(center, 405, 405)
        painter.setPen(QPen(QColor(193, 137, 82, 190), 2))
        painter.drawEllipse(center, 250, 250)

        # Thin radial minute marks on the outer bronze rail.
        for minute in range(60):
            angle = -90 + minute * 6
            inner = 405 if minute % 5 else 397
            outer = 412
            p1 = _point_at(inner, angle)
            p2 = _point_at(outer, angle)
            width = 1.0 if minute % 5 else 2.0
            color = QColor(239, 207, 155, 185 if minute % 5 == 0 else 112)
            painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(p1, p2)

        # Twelve bright boundary studs echo the reference's clockwork rim.
        for index in range(12):
            point = _point_at(424, -90 + index * 30)
            painter.setPen(QPen(QColor(62, 37, 27), 2))
            painter.setBrush(QColor(229, 187, 126))
            painter.drawEllipse(point, 5.2, 5.2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(133, 54, 42))
            painter.drawEllipse(point, 1.8, 1.8)

    def _paint_dial(self, painter: QPainter) -> None:
        center = QPointF(DESIGN_CENTER, DESIGN_CENTER)
        face = QRadialGradient(center, SECTOR_OUTER_RADIUS)
        face.setColorAt(0.0, QColor("#eee0bd"))
        face.setColorAt(0.66, QColor("#e9d4a9"))
        face.setColorAt(0.9, QColor("#dbc18e"))
        face.setColorAt(1.0, QColor("#a8784c"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(face)
        painter.drawEllipse(center, SECTOR_OUTER_RADIUS, SECTOR_OUTER_RADIUS)

        # Subtle radial variation in each sector gives the face engraved depth.
        for index, category in enumerate(CATEGORIES):
            center_angle = -60 + index * 30
            start = center_angle - 15
            end = center_angle + 15
            path = _annular_sector(start, end, SECTOR_INNER_RADIUS, 407)
            if index == self._highlight_index:
                fill = QColor(153, 47, 37, 192)
                painter.setPen(QPen(QColor(245, 190, 128, 230), 2.2))
            else:
                shade = 9 if index % 2 == 0 else -2
                fill = QColor(236 + shade, 220 + shade, 188 + shade, 72)
                painter.setPen(QPen(QColor(107, 67, 42, 132), 1.35))
            painter.setBrush(fill)
            painter.drawPath(path)

            # A faint red inset follows the highlighted sector's outer edge.
            if index == self._highlight_index:
                inner_arc = QPainterPath()
                inner_arc.arcMoveTo(QRectF(DESIGN_CENTER - 398, DESIGN_CENTER - 398, 796, 796), -start)
                inner_arc.arcTo(QRectF(DESIGN_CENTER - 398, DESIGN_CENTER - 398, 796, 796), -start, -(end - start))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(255, 112, 77, 212), 3.4))
                painter.drawPath(inner_arc)

        # Face edge and inner bronze rail.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 242, 207, 195), 1.2))
        painter.drawEllipse(center, 407, 407)
        painter.setPen(QPen(QColor(111, 67, 42, 190), 2.4))
        painter.drawEllipse(center, SECTOR_INNER_RADIUS, SECTOR_INNER_RADIUS)
        painter.setPen(QPen(QColor(247, 220, 173, 180), 1.0))
        painter.drawEllipse(center, 258, 258)

        # Fine concentric engraving inside the cream field.
        painter.setPen(QPen(QColor(111, 71, 45, 38), 1))
        for radius in (265, 270, 391, 396):
            painter.drawEllipse(center, radius, radius)

    def _paint_gears(self, painter: QPainter) -> None:
        center = QPointF(DESIGN_CENTER, DESIGN_CENTER)

        field = QRadialGradient(center, GEAR_FIELD_RADIUS)
        field.setColorAt(0.0, QColor("#28211c"))
        field.setColorAt(0.65, QColor("#473325"))
        field.setColorAt(0.88, QColor("#6c4a2f"))
        field.setColorAt(1.0, QColor("#211b18"))
        painter.setPen(QPen(QColor(185, 132, 79), 4))
        painter.setBrush(field)
        painter.drawEllipse(center, GEAR_FIELD_RADIUS, GEAR_FIELD_RADIUS)

        inner_clip = QPainterPath()
        inner_clip.addEllipse(center, GEAR_FIELD_RADIUS - 4, GEAR_FIELD_RADIUS - 4)
        painter.save()
        painter.setClipPath(inner_clip)

        # Dark recessed plate and concentric lathe lines.
        plate = QRadialGradient(center, 220)
        plate.setColorAt(0.0, QColor("#211d19"))
        plate.setColorAt(0.75, QColor("#35281e"))
        plate.setColorAt(1.0, QColor("#171718"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(plate)
        painter.drawEllipse(center, 228, 228)
        for radius in range(204, 231, 8):
            painter.setPen(QPen(QColor(213, 163, 99, 45), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, radius, radius)

        # Fine gear-train spokes behind the larger cogs.
        painter.save()
        painter.translate(center)
        painter.rotate(self._animation_phase * 0.11)
        for i in range(24):
            painter.setPen(QPen(QColor(197, 140, 82, 68 if i % 2 else 98), 2 if i % 2 else 3))
            painter.drawLine(QPointF(30, 0), QPointF(206, 0))
            painter.rotate(15)
        painter.restore()

        gears = (
            (-2, -122, 65, 16, 1.0, QColor("#bd8955")),
            (-113, -50, 70, 18, -0.72, QColor("#8e704d")),
            (96, -61, 88, 20, 0.54, QColor("#c69a66")),
            (-67, 95, 86, 20, -0.48, QColor("#a98055")),
            (108, 102, 60, 16, 0.84, QColor("#d0a36c")),
        )
        for gear_index, (gx, gy, radius, teeth, speed, metal) in enumerate(gears):
            gear_center = QPointF(DESIGN_CENTER + gx, DESIGN_CENTER + gy)
            rotation = self._animation_phase * speed + gear_index * 11
            self._paint_gear(painter, gear_center, radius, teeth, rotation, metal, gear_index)

        # Small exposed ratchet and escapement parts fill the gaps in the train.
        self._paint_escapement(painter, QPointF(DESIGN_CENTER + 4, DESIGN_CENTER + 3), self._animation_phase)
        painter.restore()

        # Raised edge, screws and ruby markers remain above the gear field.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(244, 203, 134, 212), 1.5))
        painter.drawEllipse(center, GEAR_FIELD_RADIUS - 2, GEAR_FIELD_RADIUS - 2)
        for angle in range(-90, 270, 30):
            point = _point_at(228, angle)
            painter.setPen(QPen(QColor(53, 32, 24), 1.4))
            painter.setBrush(QColor(208, 161, 101))
            painter.drawEllipse(point, 4.4, 4.4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(111, 45, 36))
            painter.drawEllipse(point, 1.5, 1.5)

    def _paint_gear(
        self,
        painter: QPainter,
        center: QPointF,
        radius: float,
        teeth: int,
        angle: float,
        metal: QColor,
        gear_index: int,
    ) -> None:
        painter.save()
        painter.translate(center)
        painter.rotate(angle)

        silhouette = _gear_path(QPointF(0, 0), radius, teeth, 0)
        gear_gradient = QLinearGradient(QPointF(-radius, -radius), QPointF(radius, radius))
        gear_gradient.setColorAt(0.0, metal.lighter(136))
        gear_gradient.setColorAt(0.38, metal)
        gear_gradient.setColorAt(0.75, metal.darker(145))
        gear_gradient.setColorAt(1.0, QColor("#3a2b22"))
        painter.setPen(QPen(QColor(35, 23, 18, 240), 4))
        painter.setBrush(gear_gradient)
        painter.drawPath(silhouette)

        root_radius = radius * 0.79
        painter.setPen(QPen(QColor(239, 199, 132, 190), 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), root_radius, root_radius)
        painter.setPen(QPen(QColor(36, 26, 21, 220), 1.2))
        painter.drawEllipse(QPointF(0, 0), radius * 0.59, radius * 0.59)

        # Alternating open windows let the dark clockwork plate show through.
        window_count = 6 if teeth >= 18 else 5
        painter.save()
        painter.rotate(self._animation_phase * -0.13)
        painter.setBrush(QColor(31, 26, 23, 235))
        painter.setPen(QPen(QColor(237, 190, 120, 155), 1.8))
        for i in range(window_count):
            painter.save()
            painter.rotate(i * 360.0 / window_count)
            window = QPainterPath()
            window.addRoundedRect(QRectF(-radius * 0.115, -radius * 0.48, radius * 0.23, radius * 0.38), radius * 0.08, radius * 0.08)
            painter.drawPath(window)
            painter.restore()
        painter.restore()

        # The middle hub has dark rings, warm spokes and a polished bearing.
        hub_radius = radius * 0.31
        painter.setPen(QPen(QColor(33, 23, 19), 3))
        painter.setBrush(QColor(48, 38, 30))
        painter.drawEllipse(QPointF(0, 0), hub_radius, hub_radius)
        painter.save()
        painter.rotate(self._animation_phase * (0.16 if gear_index % 2 == 0 else -0.16))
        for i in range(8):
            painter.setPen(QPen(QColor(218, 171, 107, 205), 2.5))
            painter.drawLine(QPointF(hub_radius * 0.28, 0), QPointF(hub_radius * 0.82, 0))
            painter.rotate(45)
        painter.restore()
        painter.setPen(QPen(QColor(238, 203, 151), 2))
        painter.setBrush(QRadialGradient(QPointF(-3, -4), hub_radius * 0.7, QPointF(-3, -4)))
        painter.drawEllipse(QPointF(0, 0), hub_radius * 0.48, hub_radius * 0.48)
        painter.setPen(QPen(QColor(61, 39, 26), 2))
        painter.setBrush(QColor(149, 70, 48))
        painter.drawEllipse(QPointF(0, 0), hub_radius * 0.22, hub_radius * 0.22)

        # Fine etched ring marks on each gear face.
        painter.setPen(QPen(QColor(255, 224, 168, 86), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), radius * 0.67, radius * 0.67)
        for i in range(teeth):
            painter.save()
            painter.rotate(i * 360.0 / teeth)
            painter.setPen(QPen(QColor(250, 221, 173, 115), 1))
            painter.drawLine(QPointF(0, -root_radius * 0.94), QPointF(0, -root_radius * 0.84))
            painter.restore()

        painter.restore()

    def _paint_escapement(self, painter: QPainter, center: QPointF, phase: float) -> None:
        painter.save()
        painter.translate(center)
        painter.rotate(math.sin(math.radians(phase * 6)) * 6.0)
        painter.setPen(QPen(QColor(24, 19, 18, 238), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(QColor(204, 161, 101))
        anchor = QPainterPath()
        anchor.moveTo(-16, -29)
        anchor.lineTo(-42, -48)
        anchor.lineTo(-38, -57)
        anchor.lineTo(-7, -38)
        anchor.lineTo(8, -42)
        anchor.lineTo(38, -57)
        anchor.lineTo(44, -47)
        anchor.lineTo(17, -28)
        anchor.lineTo(14, 30)
        anchor.lineTo(5, 49)
        anchor.lineTo(-5, 49)
        anchor.lineTo(-14, 30)
        anchor.closeSubpath()
        painter.drawPath(anchor)
        painter.setPen(QPen(QColor(241, 209, 158, 210), 2))
        painter.setBrush(QColor(84, 49, 33))
        painter.drawEllipse(QPointF(0, 0), 18, 18)
        painter.setPen(QPen(QColor(233, 186, 112), 2))
        painter.setBrush(QColor(157, 57, 44))
        painter.drawEllipse(QPointF(0, 0), 8, 8)
        painter.restore()

    def _paint_sector_labels(self, painter: QPainter) -> None:
        for index, category in enumerate(CATEGORIES):
            angle = -60 + index * 30
            is_selected = index == self._highlight_index

            # Roman numerals sit at the traditional hour positions, kept upright.
            roman_point = _point_at(376, angle)
            roman_font = QFont("Georgia", 28, QFont.Weight.DemiBold)
            roman_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
            painter.setFont(roman_font)
            roman_rect = QRectF(
                roman_point.x() - 42,
                roman_point.y() - 24,
                84,
                48,
            )
            painter.setPen(QColor(95, 47, 34, 180))
            painter.drawText(roman_rect.translated(1.4, 2.0), Qt.AlignmentFlag.AlignCenter, category.roman)
            painter.setPen(QColor(119, 57, 41) if is_selected else QColor(76, 48, 35))
            painter.drawText(roman_rect, Qt.AlignmentFlag.AlignCenter, category.roman)

            # Chinese labels take the primary line; English is a smaller cue.
            # Both stay horizontal so each action remains legible at a glance.
            label_point = _point_at(286, angle)
            label_rect = QRectF(label_point.x() - 70, label_point.y() - 22, 140, 22)
            zh_font = QFont(self._cjk_font_family, 13, QFont.Weight.DemiBold)
            zh_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.15)
            painter.setFont(zh_font)
            primary_label = category.label if self._supports_chinese_labels else category.english
            painter.setPen(QColor(255, 224, 192, 180))
            painter.drawText(label_rect.translated(0.8, 1.2), Qt.AlignmentFlag.AlignCenter, primary_label)
            painter.setPen(QColor(249, 220, 180) if is_selected else QColor(75, 49, 36))
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, primary_label)

            english_rect = QRectF(label_point.x() - 71, label_point.y() + 1, 142, 13)
            en_font = QFont("Segoe UI", 7, QFont.Weight.Bold)
            en_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.35)
            painter.setFont(en_font)
            if self._supports_chinese_labels:
                painter.setPen(QColor(255, 224, 192, 165))
                painter.drawText(english_rect.translated(0.6, 0.9), Qt.AlignmentFlag.AlignCenter, category.english)
                painter.setPen(QColor(236, 191, 146) if is_selected else QColor(113, 70, 47))
                painter.drawText(english_rect, Qt.AlignmentFlag.AlignCenter, category.english)
            if is_selected:
                pip = _point_at(276, angle)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(154, 42, 35))
                painter.drawEllipse(pip, 4.0, 4.0)
                painter.setPen(QPen(QColor(255, 196, 138), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(pip, 4.0, 4.0)

    def _paint_center_cap(self, painter: QPainter) -> None:
        center = QPointF(DESIGN_CENTER, DESIGN_CENTER)
        painter.setPen(QPen(QColor(28, 20, 18), 5))
        painter.setBrush(QRadialGradient(center, 58))
        cap = QRadialGradient(center, 62)
        cap.setColorAt(0.0, QColor("#3b2b22"))
        cap.setColorAt(0.58, QColor("#8f5c3c"))
        cap.setColorAt(0.84, QColor("#c69861"))
        cap.setColorAt(1.0, QColor("#4b2e25"))
        painter.setBrush(cap)
        painter.drawEllipse(center, 55, 55)
        painter.setPen(QPen(QColor(237, 194, 124, 205), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, 47, 47)
        painter.setPen(QPen(QColor(36, 21, 19), 2))
        ruby = QRadialGradient(QPointF(DESIGN_CENTER - 8, DESIGN_CENTER - 8), 27)
        ruby.setColorAt(0.0, QColor("#ffb27b"))
        ruby.setColorAt(0.36, QColor("#b94638"))
        ruby.setColorAt(0.82, QColor("#6c2628"))
        ruby.setColorAt(1.0, QColor("#2c1b1d"))
        painter.setBrush(ruby)
        painter.drawEllipse(center, 30, 30)
        painter.setPen(QPen(QColor(250, 206, 145, 165), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, 20, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 217, 175, 210))
        painter.drawEllipse(QPointF(center.x() - 7, center.y() - 9), 4, 2.6)


def _render_preview(path: str = "preview.png") -> int:
    """Render one full-resolution highlighted frame without a display server."""
    app = QApplication.instance() or QApplication(["clockwork-wheel-preview"])
    wheel = ClockWheel()
    wheel.setFixedSize(DESIGN_SIZE, DESIGN_SIZE)
    wheel.move(0, 0)
    wheel._active = True
    wheel._highlight_index = 3  # Show the COMPRESS sector in the review image.
    wheel.show()
    app.processEvents()
    pixmap = wheel.grab()
    if not pixmap.save(path, "PNG"):
        print(f"Unable to save preview to {path}", file=sys.stderr)
        wheel.close()
        return 1
    wheel.close()
    print(f"Saved clock wheel preview to {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clockwork PDF clock wheel")
    parser.add_argument("--preview", action="store_true", help="render a highlighted PNG for visual review")
    parser.add_argument("--output", default="preview.png", help="preview PNG destination")
    args = parser.parse_args(argv)
    if args.preview:
        return _render_preview(args.output)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
