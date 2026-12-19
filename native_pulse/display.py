"""Raster-painted 1024×600 Pulse display. Only the fan animates between samples."""

from functools import lru_cache
import time
import traceback

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PyQt6.QtWidgets import QWidget

from .model import (LOAD, POWER, SAMPLES, SPACE, TEMPS, heat, power_bands,
                    rate, rate_limit)

INK = QColor(234, 240, 248)
LABEL = QColor(186, 202, 224, 165)
FAINT = QColor(186, 202, 224, 90)
RULE = QColor(200, 216, 240, 22)
DARK = QColor("#070910")
HUES = {"cpu": QColor("#46e4d6"), "gpu": QColor("#b08cff"), "mem": QColor("#6cb0ff")}
TEMP = QColor("#ecf0fa")
IN, OUT = QColor("#5cccff"), QColor("#ff7ec4")
WARM, HOT = QColor("#ffbe5c"), QColor("#ff545c")
PANELS = {"cpu": (12, 12, 494, 370), "gpu": (518, 12, 494, 370),
          "mem": (12, 392, 196, 202), "net": (220, 392, 232, 202),
          "disk": (464, 392, 232, 202), "store": (708, 392, 304, 202)}


def alpha(color, opacity):
    result = QColor(color)
    result.setAlphaF(opacity)
    return result


def warm(base, amount):
    if not amount:
        return base
    a, b = (base, WARM) if amount <= 0.5 else (WARM, HOT)
    t = amount * 2 if amount <= 0.5 else amount * 2 - 1
    return QColor(*(round(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


@lru_cache(maxsize=64)
def font(size, style):
    f = QFont()
    f.setFamilies(["Fira Sans", "DejaVu Sans", "Noto Sans"])
    f.setPixelSize(size)
    if style == "number":
        f.setWeight(QFont.Weight.ExtraLight if size > 40 else QFont.Weight.Light)
    else:
        f.setStretch(84)
        if style == "label":
            f.setWeight(QFont.Weight.Medium)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.7)
    return f


def text(p, x, baseline, value, size=18, color=LABEL, width=None, style="book", align="left",
         on_chart=False):
    """Anchor a single baseline and condense unusually wide readings to fit."""
    f = font(size, style)
    length = QFontMetricsF(f).horizontalAdvance(value)
    if not length or (width is not None and width <= 0):
        return 0
    used = min(length, width) if width is not None else length
    if align == "right":
        x -= used
    elif align == "center":
        x -= used / 2
    p.save()
    p.translate(x, baseline)
    p.scale(used / length, 1)
    p.setFont(f)
    if on_chart:
        # Keep axis labels legible when a horizontal trace crosses them.
        p.fillRect(QRectF(-2, -size + 2, length + 4, size + 1), alpha(DARK, 0.72))
    p.setPen(color)
    p.drawText(QPointF(0, 0), value)
    p.restore()
    return used


def number(p, x, y, value, unit, width, size=31, unit_size=18, color=INK,
           digits=0, raised=0, right=False):
    if value is None:
        text(p, x + width / 2, y, "–", size, FAINT, width, "number", "center")
        return
    suffix = QFontMetricsF(font(unit_size, "book")).horizontalAdvance(unit)
    available = width - suffix - 3
    label = f"{value:.{digits}f}"
    if right:
        x += max(0, available - QFontMetricsF(font(size, "number")).horizontalAdvance(label))
    length = text(p, x, y, label, size, color, available, "number")
    text(p, x + length + 3, y - raised, unit, unit_size)


def box(p, rect, radius, fill, border=RULE, thickness=1):
    p.setBrush(QBrush(fill))
    p.setPen(QPen(border, thickness) if border else Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(*rect), radius, radius)


def glow(p, x, y, color, radius):
    g = QRadialGradient(x, y, radius)
    g.setColorAt(0, color)
    g.setColorAt(1, alpha(color, 0))
    p.setBrush(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(x, y), radius, radius)


def background():
    """Cache the instrument glass, dividers and chart grids once per window."""
    pixmap = QPixmap(1024, 600)
    pixmap.fill(DARK)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for x, hue in ((215, HUES["cpu"]), (809, HUES["gpu"])):
        glow(p, x, -40, alpha(hue, 0.105), 420)
    for y in range(8, 500, 16):
        p.setPen(QPen(QColor(255, 255, 255, int(13 * (1 - y / 500))), 1.6))
        for x in range(8, 1024, 16):
            p.drawPoint(x, y)
    for name, (x, y, w, h) in PANELS.items():
        p.save()
        p.translate(x, y)
        gradient = QLinearGradient(0, 0, 0, h)
        gradient.setColorAt(0, QColor(255, 255, 255, 13))
        gradient.setColorAt(1, QColor(255, 255, 255, 5))
        box(p, (0, 0, w, h), 16, gradient)
        if name in POWER:
            for i in range(3 if name == "cpu" else 4):
                wide = name == "cpu" and i == 2
                box(p, (10 + 120 * i, 272, 234 if wide else 114, 88), 10,
                    QColor(0, 0, 0, 46), QColor(210, 225, 255, 14))
            grid = (142, 48, 308, 196)
        elif name == "mem":
            grid = (13, 138, 170, 54)
        elif name != "store":
            grid = (12, 120, 208, 72)
        else:
            p.restore()
            continue
        gx, gy, gw, gh = grid
        box(p, grid, 9, QColor(0, 0, 0, 55))
        p.setPen(QPen(RULE, 1))
        mirror = name in ("net", "disk")
        for i in (1, 2, 3):
            if mirror or (name in POWER and i == 2):
                px = gx + i * gw / 4
                p.drawLine(QPointF(px, gy), QPointF(px, gy + gh))
            if not mirror or i == 2:
                py = gy + i * gh / 4
                p.drawLine(QPointF(gx, py), QPointF(gx + gw, py))
        p.restore()
    p.end()
    return pixmap


def trace(p, values, rect, limits, color, bands=None, *, area=True, peak=False, mirror=0):
    """Draw disjoint segments. Mirror signs put I/O on opposite sides of zero."""
    x, y, width, height = rect
    bottom = y + height / 2 if mirror else y + height - 1
    span = mirror * (height / 2 - 3) if mirror else height - 4
    low, high = limits
    stroke = QLinearGradient(0, bottom, 0, bottom - span)
    fill = QLinearGradient(0, bottom, 0, bottom - span)
    for v in (low, *(b for b in bands or () if low < b < high), high):
        t = (v - low) / (high - low)
        hue = warm(color, heat(v, bands))
        stroke.setColorAt(t, hue)
        fill.setColorAt(t, alpha(hue, 0.045 + 0.30 * t))
    path, shade = QPainterPath(), QPainterPath()
    last_x = maximum = None
    count = 0
    step = width / (SAMPLES - 1)
    first_x = x + width - (len(values) - 1) * step
    for i, v in enumerate(values):
        if v is None:
            if last_x is not None:
                shade.lineTo(last_x, bottom)
            last_x = None
            continue
        count += 1
        # Only the endpoints of a horizontal run affect the curve or peak.
        if 0 < i < len(values) - 1 and values[i - 1] == v == values[i + 1]:
            continue
        px = first_x + i * step
        py = bottom - span * max(0, min(1, (v - low) / (high - low)))
        if last_x is None:
            path.moveTo(px - 0.5, py)
            shade.moveTo(px, bottom)
        path.lineTo(px, py)
        if area:
            shade.lineTo(px, py)
        last_x = px
        if peak and (maximum is None or v >= maximum[0]):
            maximum = (v, px, py, i)
    if not count:
        return False
    if last_x is not None:
        shade.lineTo(last_x, bottom)
    if area:
        p.fillPath(shade, fill)
    if height > 100:
        p.strokePath(path, QPen(alpha(color, 0.1), 6))
    p.strokePath(path, QPen(QBrush(stroke), 2.3 if height > 100 else 1.7))
    if maximum and count > 3 and maximum[3] < len(values) - 2:
        value, peak_x, peak_y, _ = maximum
        box(p, (peak_x - 4, peak_y - 4, 8, 8), 4, DARK, INK, 1.4)
        left = peak_x > x + width - 49
        text(p, peak_x + (-8 if left else 8), max(y + 15, peak_y + 5), f"{value:.0f}%",
             16, INK, align="right" if left else "left", on_chart=True)
    if last_x is not None:
        dot = warm(color, heat(values[-1], bands))
        r = 3 if height < 30 else 4.5
        glow(p, last_x, py, alpha(dot, 0.54), 3 * r)
        box(p, (last_x - r, py - r, 2 * r, 2 * r), r, dot, DARK, 1.6)
    return True


class Display(QWidget):
    def __init__(self, model):
        super().__init__()
        self.setWindowTitle("Pulse")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.resize(1024, 600)
        self.model = model
        self.backdrop = background()
        self.stale = True
        self.fan = QTimer(self, interval=67)
        self.fan.timeout.connect(self._step)
        self.angle = 0
        self.fan_speed = 0
        self.fan_rect = None
        self.paint_failed = False
        self.last_step = time.monotonic()

    def refresh(self, stale):
        self.stale = stale
        gpu = self.model.data.get("gpu") or {}
        rpm = gpu.get("fan_rpm") or 0
        if rpm > 0 and not stale:
            self.fan_speed = (1.2 + 4.8 * min(1, rpm / (gpu.get("fan_max_rpm") or 3300))) * 360 / 7
            if not self.fan.isActive():
                self.last_step = time.monotonic()
                self.fan.start()
        else:
            self.fan.stop()
        self.update()

    def _step(self):
        now = time.monotonic()
        self.angle = (self.angle + self.fan_speed * (now - self.last_step)) % 360
        self.last_step = now
        if self.fan_rect is not None:
            self.update(self.fan_rect)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self._draw(p, event)
            self.paint_failed = False
        except Exception:
            # Discard the failed frame. Retry on the next reading, and avoid
            # flooding the journal or animating a broken frame in the meantime.
            if not self.paint_failed:
                traceback.print_exc()
            self.paint_failed = True
            self.fan.stop()
            self.fan_rect = None
            p.resetTransform()
            p.fillRect(self.rect(), DARK)
            p.setPen(WARM)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Display error · retrying on next reading")
        finally:
            p.end()

    def _draw(self, p, event):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = min(self.width() / 1024, self.height() / 600)
        p.fillRect(self.rect(), DARK)
        p.translate((self.width() - 1024 * scale) / 2, (self.height() - 600 * scale) / 2)
        p.scale(scale, scale)
        p.drawPixmap(0, 0, self.backdrop)
        fan_only = self.fan.isActive() and self.fan_rect and self.fan_rect.contains(event.rect())
        for name, (x, y, w, h) in PANELS.items():
            if fan_only and name != "gpu":
                continue
            p.save()
            p.translate(x, y)
            level = self.model.alerts.get(name, 0)
            if level >= 3:
                color = HOT if level == 4 else WARM
                box(p, (0, 0, w, h), 16, alpha(color, 0.04), alpha(color, 0.55), 1.5)
            if fan_only:
                p.restore()
                continue
            if name in POWER:
                self._unit(p, name)
            elif name == "mem":
                self._memory(p)
            elif name == "store":
                self._storage(p)
            else:
                self._io(p, name)
            p.restore()
        self._rotor(p)
        if self.stale:
            p.fillRect(0, 0, 1024, 600, QColor(5, 7, 10, 155))
            box(p, (342, 175, 340, 50), 25, DARK, alpha(WARM, 0.4))
            text(p, 512, 208, "WAITING FOR SENSORS", 24, QColor("#ffd6aa"),
                 style="label", align="center")

    def _rotor(self, p):
        if (self.model.data.get("gpu") or {}).get("fan_rpm") is None:
            return
        p.save()
        p.translate(self.fan_x, 37)
        self.fan_rect = p.transform().mapRect(QRectF(-16, -16, 32, 32)).toAlignedRect()
        color = HUES["gpu"] if self.fan.isActive() else FAINT
        box(p, (-14, -14, 28, 28), 14, Qt.GlobalColor.transparent, alpha(color, 0.3))
        p.rotate(self.angle)
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(7):
            p.drawPie(QRectF(-11, -11, 22, 22), 0, 30 * 16)
            p.rotate(360 / 7)
        box(p, (-3, -3, 6, 6), 3, color, DARK)
        p.restore()

    def _unit(self, p, name):
        s = self.model.data.get(name) or {}
        hue = HUES[name]
        accent = warm(hue, self.model.accent.get(name, 0))
        edge = QLinearGradient(24, 0, 470, 0)
        edge.setColorAt(0, alpha(accent, 0))
        edge.setColorAt(0.5, accent)
        edge.setColorAt(1, alpha(accent, 0))
        p.fillRect(24, 0, 446, 1, edge)
        text(p, 16, 35, name.upper(), 28, INK, style="label")
        status = self.model.status.get(name, "NO DATA")
        level = self.model.alerts.get(name, 0)
        chip_color = HOT if level == 4 else WARM if level == 3 else INK
        start = 482 - min(208, QFontMetricsF(font(18, "label")).horizontalAdvance(status) + 40)
        box(p, (start, 10, 482 - start, 30), 15,
            alpha(chip_color, 0.1 if level >= 3 else 0.045),
            alpha(chip_color, 0.45) if level >= 3 else RULE)
        if status == "NO DATA":
            accent = chip_color = FAINT
        glow(p, start + 15, 25, alpha(accent, 0.5), 12)
        box(p, (start + 10.5, 20.5, 9, 9), 4.5, accent, None)
        text(p, start + 28, 31, status, 18, chip_color, 442 - start, "label")
        model = "Ryzen 7 5800X3D · 8C/16T"
        room = start - 92
        if name == "gpu":
            model = ("Radeon " if level < 3 else "") + "RX 6800 · 16 GB"
            self.fan_x = PANELS["gpu"][0] + start - 26
            room -= 42
        text(p, 80, 32, model, 20, LABEL, room)
        for key, label, unit, bands, offset in (("usage", "LOAD", "%", LOAD, 0),
                                                ("temp", "TEMP", "°C", TEMPS[name], 104)):
            v = s.get(key)
            wide = v is not None and v >= 99.5
            number(p, 10, 108 + offset, v, unit, 120, 56 if wide else 72, 26,
                   warm(INK, heat(v, bands)), raised=23 if wide else 32)
            box(p, (14, 129 + offset, 16, 4), 2, TEMP if offset else hue, None)
            text(p, 38, 137 + offset, label, 18, LABEL if offset else accent, style="label")

        hist = self.model.history
        rect = (142, 48, 308, 196)
        any_data = trace(p, hist[name + ".usage"], rect, (0, 100), hue, LOAD, peak=True)
        limits = self.model.ranges.get(name + ".temp")
        if limits:
            any_data |= trace(p, hist[name + ".temp"], rect, limits, TEMP, TEMPS[name], area=False)
        for i in (1, 2, 3):
            y = 244 - 49 * i
            text(p, 148, y - 5, str(25 * i), 17, alpha(hue, 0.88), on_chart=True)
            if limits:
                value = limits[0] + i * (limits[1] - limits[0]) / 4
                text(p, 456, y + 6, f"{value:g}°", 17, alpha(TEMP, 0.8), 34)
        if not any_data:
            text(p, 296, 152, "NO DATA", 18, FAINT, align="center")
        text(p, 144, 263, "2 min ago", 17)
        text(p, 296, 263, "1 min", 17, align="center")
        text(p, 448, 263, "now", 17, align="right")

        powers = [v for v in hist[name + ".power"] if v is not None]
        note = f"max {max(powers):.0f}" if len(powers) > 3 else ""
        self._stat(p, 0 if name == "cpu" else 1, "POWER", s.get("power"), "W",
                   name + ".power", hue, (0, POWER[name]), power_bands(name), note)
        if name == "cpu":
            avg, fastest = s.get("clock_avg"), s.get("clock")
            note = f"max {fastest / 1000:.2f}" if avg is not None and fastest is not None else ""
            clock = avg if avg is not None else fastest
            self._stat(p, 1, "CLOCK", clock / 1000 if clock is not None else None, "GHz",
                       "cpu.clock", hue, self.model.ranges.get("cpu.clock"), note=note, digits=2)
            self._cores(p, s)
        else:
            self._stat(p, 0, "HOTSPOT", s.get("hotspot"), "°C", "gpu.hotspot", TEMP,
                       self.model.ranges.get("gpu.hotspot"), TEMPS["hotspot"])
            self._stat(p, 2, "CLOCK", s.get("clock"), "MHz", "gpu.clock", hue, (0, 2600))
            total = s.get("vram_total_gb")
            self._stat(p, 3, "VRAM", s.get("vram_used_gb"), "GB", "gpu.vram", hue,
                       (0, 100), LOAD, f"of {total:.0f}" if total else "", 1)

    def _stat(self, p, index, label, value, unit, key, hue, limits, bands=None, note="", digits=0):
        x = 17 + 120 * index
        used = text(p, x, 294, label, 17, LABEL, 48 if note else 100, "label")
        text(p, x + 100, 294, note, 16, INK, 96 - used, align="right")
        values = self.model.history[key]
        amount = heat(values[-1], bands) if values else 0
        number(p, x, 326, value, unit, 100, color=warm(INK, amount), digits=digits)
        if limits:
            trace(p, values, (x, 337, 100, 17), limits, hue, bands, area=hue != TEMP)

    def _cores(self, p, cpu):
        text(p, 257, 294, "CORES", 17, LABEL, style="label")
        if cpu.get("active") is not None:
            text(p, 477, 294, f"{cpu['active']}/{cpu.get('cores') or 8} active", 16, INK, align="right")
        loads = cpu.get("core_loads") or [None] * 8
        groups = cpu.get("core_groups") or []
        if sum(groups) != len(loads):
            groups = [len(loads)]
        gap = min(4, 48 / len(loads))
        width = (216 - gap * (len(loads) - 1 + 1.5 * (len(groups) - 1))) / len(loads)
        x = 259
        i = 0
        for group in groups:
            for _ in range(group):
                value = loads[i]
                box(p, (x, 303, width, 50), 3, RULE, None)
                if value is not None:
                    h = max(2, min(50, value / 2))
                    box(p, (x, 353 - h, width, h), min(3, h / 2),
                        warm(HUES["cpu"], heat(value, LOAD)), None)
                x += width + gap
                i += 1
            x += gap * 1.5

    def _memory(self, p):
        mem = self.model.data.get("mem") or {}
        text(p, 14, 29, "MEMORY", style="label")
        text(p, 183, 29, "DDR4", align="right")
        pct, total = mem.get("percent"), mem.get("total_gb")
        number(p, 11, 96, pct, "%", 172, 68, 28, warm(INK, heat(pct, LOAD)))
        number(p, 14, 125, mem.get("used_gb"), f"/ {total:.1f} GB" if total else "/ – GB",
               168, 21, digits=1)
        trace(p, self.model.history["mem.percent"], (13, 138, 170, 54),
              (0, 100), HUES["mem"], LOAD)

    def _io(self, p, name):
        net = name == "net"
        data = self.model.data.get(name) or {}
        text(p, 14, 29, "NETWORK" if net else "DISK", style="label")
        if net:
            text(p, 219, 29, data.get("iface") or "", 18, LABEL, 106, align="right")
        keys = ("down_bps", "up_bps") if net else ("read_bps", "write_bps")
        for i, key in enumerate(keys):
            y = 68 + 38 * i
            color = OUT if i else IN
            text(p, 14, y, ("↓↑" if net else "RW")[i], 20, color, style="label")
            value = data.get(key)
            label, unit = rate(value)
            text(p, 126, y, label, 36, INK if value else FAINT, 90, "number", "right")
            text(p, 133, y, unit, 19)
            values = self.model.history[name + "." + key]
            limit = rate_limit(values)
            if trace(p, values, (12, 120, 208, 72), (0, limit), color, mirror=1 - 2 * i):
                label, unit = rate(limit)
                text(p, 18, 137 + 49 * i, f"{float(label):g} {unit}", 16, alpha(INK, 0.84),
                     on_chart=True)

    def _storage(self, p):
        notice = self.model.data.get("notice")
        if notice:
            color = WARM if "?" in notice or self.model.data.get("warm_notice") else HOT
            box(p, (8, 6, 146, 30), 9, alpha(color, .14), alpha(color, .6))
            text(p, 81, 28, "! " + notice.upper(), 18, color, 134, "label", "center")
        else:
            text(p, 14, 29, "STORAGE", style="label")
        text(p, 163, 29, "Board")
        board = self.model.data.get("mobo_temp")
        number(p, 216, 31, board, "°C", 75, 30, color=warm(INK, heat(board, TEMPS["board"])), right=True)
        drives = self.model.data.get("drives") or []
        for i in range(4):
            drive = drives[i] if i < len(drives) else {}
            pct, temp = drive.get("used_pct"), drive.get("temp")
            y = 64 + i * 38
            text(p, 14, y, (drive.get("label") or "–").upper(), 20, INK, 133)
            box(p, (14, y + 7, 133, 4), 2, RULE, None)
            space = heat(pct, SPACE)
            if pct:
                box(p, (14, y + 7, min(100, pct) * 1.33, 4), 2,
                    warm(QColor("#96c8ff"), space), None)
            number(p, 153, y + 6, pct, "%", 68, 29, color=warm(INK, space), right=True)
            number(p, 227, y + 6, temp, "°C", 64, 29,
                   color=warm(INK, heat(temp, TEMPS["drive"])), right=True)
