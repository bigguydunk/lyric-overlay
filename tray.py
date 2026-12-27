"""The tray icon and the settings sidebar it opens.

The sidebar slides in at the right edge of the screen. There is no preview in it: the lyrics on the screen itself
change as you change things, with a sample song when nothing is playing. Everything is saved to settings.json at once.
It uses Windows' own controls, accent colour, and light or dark theme.
"""
import sys

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import (QAction, QColor, QCursor, QFont, QGuiApplication, QIcon, QImage, QPainter, QPainterPath,
                           QPalette, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractButton, QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QScrollArea, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget)

WIDTH, MARGIN = 392, 12
MUSIC, CLOSE = "\ue8d6", "\ue711"  # in Windows' icon font

LAYOUTS = {"STACK": "Stacked", "LINES": "Plain lines", "SINGLE": "Single line", "WORDS": "Large first word",
           "WORDS_TILTED": "Mixed sizes", "SCATTER": "Scattered words"}
FONTS = {"DEFAULT": "Segoe UI", "MONTSERRAT": "Montserrat", "POPPINS": "Poppins", "BEBAS": "Bebas Neue",
         "RIGHTEOUS": "Righteous", "PLAYFAIR": "Playfair Display", "LOBSTER": "Lobster", "PACIFICO": "Pacifico",
         "PRESS_START": "Press Start 2P", "COMIC_RELIEF": "Comic Relief", "EAGLE_LAKE": "Eagle Lake"}
APPEAR = {"NONE": "None", "FADE": "Fade", "POP": "Pop", "WORDS": "Grow", "DROP": "Drop", "RISE": "Rise",
          "WAVE": "Wave up", "WAVE_DOWN": "Wave down", "TYPEWRITER": "Typewriter"}
DISAPPEAR = {"NONE": "None", "FADE": "Fade", "POP": "Shrink", "WORDS": "Word by word", "DROP": "Fall", "RISE": "Rise",
             "DRIFT": "Drift away", "WAVE": "Wave up", "WAVE_DOWN": "Wave down", "TYPEWRITER": "Backspace"}
IDLE = {"NONE": "None", "FLOAT": "Float", "WAVE": "Wave", "BOUNCE": "Bounce", "SWAY": "Sway", "PULSE": "Pulse", "SHAKE": "Shake"}
SCREENS = {"FOLLOW_MOUSE": "Where the mouse is", "BOTH_SAME": "All, same lyrics", "BOTH_ACROSS": "All, spread out"}
SWATCHES = (0xFFFFFF, 0xFF8000, 0xF2B33D, 0x6CCB5F, 0x4CA0E0, 0xB48EF0, 0xF0709A, 0xE5484D)

times = lambda x: f"{x:.1f}×"
percent = lambda x: f"{x:.0f}%"
share = lambda x: f"{x * 100:.0f}%"
degrees = lambda x: f"{x:.0f}°"
number = lambda x: f"{x:.2f}".rstrip("0").rstrip(".")
is_ = lambda key, *values: lambda c: c[key] in values
tilts = is_("layoutMode", "SINGLE", "WORDS_TILTED", "SCATTER")

# section -> rows of (key, label, control, options, shown when). A slider's options: (min, max, step, how to write it)
SECTIONS = {
    "Text": [
        ("lyricsFont", "Font", "font", FONTS, None),
        ("lyricsFontScale", "Size", "slider", (0.4, 3.0, 0.05, share), None),
        ("boldActiveLyric", "Bold", "switch", None, None),
        ("lyricsUppercase", "All caps", "switch", None, None),
        ("letterSpacing", "Letter spacing", "slider", (-2.0, 10.0, 0.5, number), None),
        ("outlineThickness", "Outline", "slider", (0.0, 4.0, 0.25, number), None),
        ("lyricsOutlineColorHex", "Outline colour", "colour", None, lambda c: c["outlineThickness"] > 0),
        ("lyricsDropShadow", "Shadow", "switch", None, None),
        ("lyricsBgAlpha", "Dark background", "slider", (0.0, 1.0, 0.05, share), None),
    ],
    "Highlight": [
        ("colorMode", "Colour", "choice", {"ALBUM": "From album cover", "SOLID": "One colour", "GRADIENT": "Two colours",
                                           "RAINBOW_FLOW": "Rainbow", "RAINBOW_LINES": "New colour per line"}, None),
        ("lyricsColorHex", "First colour", "colour", None, is_("colorMode", "SOLID", "GRADIENT")),
        ("secondColorHex", "Second colour", "colour", None, is_("colorMode", "GRADIENT")),
        ("glowMode", "Letter glow", "choice", {"OFF": "Off", "SOFT": "Soft", "STRONG": "Strong"}, None),
        ("voiceShake", "React to singing", "slider", (0.0, 2.0, 0.1, share), None),
    ],
    "Position": [
        ("monitor", "Screen", "choice", SCREENS, None),
        ("middleWidth", "Clear middle, width", "zone", (0, 80, 1, percent), None),
        ("middleHeight", "Clear middle, height", "zone", (0, 80, 1, percent), None),
        ("edgeX", "Side margins", "zone", (0, 35, 1, percent), None),
        ("edgeY", "Top and bottom margins", "zone", (0, 35, 1, percent), None),
    ],
    "Layout": [
        ("layoutMode", "Arrangement", "choice", LAYOUTS, None),
        ("stackStyle", "Tilt rows", "switch", ("STRAIGHT", "AROUND"), is_("layoutMode", "STACK")),
        ("lineTiltRandom", "Random tilt", "switch", None, is_("layoutMode", "SINGLE")),
        ("lineTilt", "Tilt", "slider", (-30.0, 30.0, 1.0, degrees), lambda c: tilts(c) and not c["lineTiltRandom"]),
        ("lineTiltRange", "Most tilt", "slider", (0.0, 45.0, 1.0, degrees), lambda c: tilts(c) and c["lineTiltRandom"]),
    ],
    "Animation": [
        ("appearAnimation", "Appear", "choice", APPEAR, None),
        ("appearLength", "Appear duration", "slider", (0.2, 3.0, 0.1, times), lambda c: c["appearAnimation"] != "NONE"),
        ("disappearAnimation", "Disappear", "choice", DISAPPEAR, None),
        ("disappearLength", "Disappear duration", "slider", (0.2, 3.0, 0.1, times), lambda c: c["disappearAnimation"] != "NONE"),
        ("idleAnimation", "While visible", "choice", IDLE, None),
        ("idleStrength", "Movement", "slider", (0.0, 3.0, 0.1, share), lambda c: c["idleAnimation"] != "NONE"),
    ],
    "Timing": [
        ("timeOffsetMs", "Delay", "slider", (-3000, 3000, 10, lambda x: f"{x:+.0f} ms" if x else "0 ms"), None),
        ("learnWords", "Learn word timing", "switch", None, None),
    ],
}


def theme():
    dark = QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
    keys = ("bg", "card", "line", "text", "muted", "hover")
    c = dict(zip(keys, ("#202020", "#2b2b2b", "#383838", "#ffffff", "#a6a6a6", "#353535") if dark else
                 ("#f3f3f3", "#fbfbfb", "#e5e5e5", "#1b1b1b", "#5f5f5f", "#eaeaea")))
    c["accent"] = QGuiApplication.palette().color(QPalette.Accent).name()
    c["dark"] = dark
    return c


def qss(c):
    return f"""
    #panel, #page, #scroll {{ background: {c['bg']}; border: none; }}
    #card {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 6px; }}
    #divider {{ background: {c['line']}; border: none; }}
    QLabel {{ color: {c['text']}; font-size: 13px; background: transparent; }}
    #title {{ font-size: 18px; font-weight: 600; }}
    #section {{ font-weight: 600; }}
    #song {{ font-size: 13px; font-weight: 600; }}
    #muted, #value {{ color: {c['muted']}; font-size: 12px; }}
    #icon {{ font-family: 'Segoe Fluent Icons', 'Segoe MDL2 Assets'; font-size: 12px; color: {c['text']};
             background: transparent; border: none; border-radius: 4px; min-width: 32px; min-height: 32px; }}
    #icon:hover, #flat:hover {{ background: {c['hover']}; }}
    #icon:focus, #flat:focus {{ border: 1px solid {c['muted']}; }}
    #flat {{ font-size: 13px; color: {c['text']}; background: transparent; border: 1px solid transparent; border-radius: 4px;
             padding: 6px 10px; }}
    """


def icon_font(px):
    f = QFont()
    f.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    f.setPixelSize(px)
    return f


def note(size, colour, tile=None):
    """The app's icon: two joined notes, on a rounded tile for icon.ico."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size, size)
    p.setPen(Qt.NoPen)
    if tile:
        p.setBrush(QColor(tile))
        p.drawRoundedRect(QRectF(0, 0, 1, 1), 0.2, 0.2)
        p.translate(0.17, 0.17)
        p.scale(0.66, 0.66)
    shape = QPainterPath()
    shape.setFillRule(Qt.WindingFill)
    shape.addPolygon(QPolygonF([QPointF(*q) for q in ((.27, .16), (.92, .04), (.92, .24), (.27, .36))]))
    for x, y in ((.27, .82), (.83, .70)):
        shape.addRect(QRectF(x, .16, .09, y - .16))
        shape.addEllipse(QPointF(x - .07, y), .16, .125)
    p.setBrush(QColor(colour))
    p.drawPath(shape)
    p.end()
    return pm


def make_icon():
    """White on a dark taskbar and black on a light one, as Windows' own tray icons are."""
    return QIcon(note(64, "white" if theme()["dark"] else "black"))


class Switch(QAbstractButton):
    """Windows 11's on/off switch, which Qt has no widget for."""

    def __init__(self, on):
        super().__init__(checkable=True, checked=on)
        self.setFixedSize(40, 20)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, _):
        c, on = theme(), self.isChecked()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        p.setPen(QColor(c["text"]) if self.hasFocus() else QColor(c["accent"] if on else c["muted"]))
        p.setBrush(QColor(c["accent"]) if on else Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, 39, 19), 9.5, 9.5)
        r = 6.5 if self.underMouse() else 6
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("black" if c["dark"] else "white") if on else QColor(c["muted"]))
        x = 30 if on else 10
        p.drawEllipse(QRectF(x - r, 10 - r, 2 * r, 2 * r))


class Slider(QSlider):
    def wheelEvent(self, e):  # scrolling the sidebar mustn't change whatever is under the mouse
        e.ignore()


class Combo(QComboBox):
    def wheelEvent(self, e):
        e.ignore()


class Swatch(QAbstractButton):
    """A colour square that opens a small menu of colours."""

    def __init__(self, rgb, picked):
        super().__init__()
        self.rgb, self.picked = int(rgb), picked
        self.setFixedSize(40, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.clicked.connect(self.menu)

    def paintEvent(self, _):
        c = theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(c["text"] if self.hasFocus() or self.underMouse() else c["muted"]))
        p.setBrush(QColor(f"#{self.rgb:06x}"))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 4, 4)

    def choose(self, rgb):
        self.rgb = rgb
        self.update()
        self.picked(rgb)

    def menu(self):
        m = QMenu(self)
        for rgb in SWATCHES:
            pm = QPixmap(16, 16)
            pm.fill(QColor(f"#{rgb:06x}"))
            m.addAction(QIcon(pm), f"#{rgb:06X}", lambda rgb=rgb: self.choose(rgb))
        m.addSeparator()
        m.addAction("Other...", self.other)
        m.exec(self.mapToGlobal(QPoint(0, self.height() + 4)))

    def other(self):
        c = QColorDialog.getColor(QColor(f"#{self.rgb:06x}"), self.window(), "Choose a colour")
        if c.isValid():
            self.choose((c.red() << 16) | (c.green() << 8) | c.blue())


class Elided(QLabel):
    """One line of text, cut off with ... where it runs out of room."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(self.palette().color(QPalette.WindowText))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()))

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        s.setWidth(0)
        return s


class Settings(QWidget):
    """load/save/defaults: the settings; on_change(): called after each change; on_zones(shown): show the areas kept
    clear on the screen; on_power(on): lyrics on or off; song(): (title, artist, cover bytes, status); can_learn: the
    machine learning extra is installed; families: the bundled fonts, as Qt knows them."""

    def __init__(self, load, save, defaults, on_change, on_zones, on_power, song, can_learn=False, families=()):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.load, self.save, self.defaults, self.on_change = load, save, defaults, on_change
        self.on_zones, self.song, self.can_learn, self.families = on_zones, song, can_learn, dict(families)
        self.cfg, self.art, self.open_ = load(), None, False
        self.setObjectName("panel")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("Lyric Overlay")
        self.setFixedWidth(WIDTH)
        self.setFocusPolicy(Qt.ClickFocus)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(20, 14, 12, 10)
        head.addWidget(QLabel("Lyric Overlay", objectName="title"), 1)
        self.power = Switch(True)
        self.power.setToolTip("Show lyrics")
        self.power.setAccessibleName("Show lyrics")
        self.power.toggled.connect(on_power)
        head.addWidget(self.power)
        head.addSpacing(8)
        close = QPushButton(CLOSE, objectName="icon")
        close.setToolTip("Close")
        close.setAccessibleName("Close")
        close.clicked.connect(self.dismiss)
        head.addWidget(close)
        outer.addLayout(head)

        now = QHBoxLayout()
        now.setContentsMargins(20, 0, 20, 14)
        now.setSpacing(12)
        self.cover = QLabel()
        self.cover.setFixedSize(48, 48)
        now.addWidget(self.cover)
        names = QVBoxLayout()
        names.setSpacing(1)
        self.title, self.artist, self.status = Elided(objectName="song"), Elided(objectName="muted"), Elided(objectName="muted")
        for w in (self.title, self.artist, self.status):
            names.addWidget(w)
        now.addLayout(names, 1)
        outer.addLayout(now)

        self.scroll = QScrollArea(objectName="scroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(12, 8, 12, 10)
        self.reset = QPushButton("Reset settings", objectName="flat")
        self.reset.clicked.connect(self._reset)
        self.reset_timer = QTimer(self, singleShot=True, interval=4000, timeout=lambda: self.reset.setText("Reset settings"))
        foot.addWidget(self.reset)
        foot.addStretch(1)
        outer.addLayout(foot)

        self.build()
        self.restyle()
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self.restyle())
        self.poll = QTimer(self, interval=500, timeout=self.follow)
        self.slide = QParallelAnimationGroup(self)
        self.moving = QPropertyAnimation(self, b"pos", self.slide)
        self.fading = QPropertyAnimation(self, b"windowOpacity", self.slide)
        for a in (self.moving, self.fading):
            a.setDuration(160)
            a.setEasingCurve(QEasingCurve.OutCubic)
            self.slide.addAnimation(a)
        self.slide.finished.connect(lambda: None if self.open_ else self.hide())

    # ---- building
    def build(self):
        """(Re)makes every section from the current settings."""
        self.rows, self.fields = [], {}
        page = QWidget(objectName="page")
        col = QVBoxLayout(page)
        col.setContentsMargins(20, 2, 20, 8)
        col.setSpacing(6)
        for n, (name, rows) in enumerate(SECTIONS.items()):
            col.addSpacing(14 if n else 0)
            col.addWidget(QLabel(name, objectName="section"))
            card = QFrame(objectName="card")
            inner = QVBoxLayout(card)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(0)
            for key, label, kind, opt, when in rows:
                w = QWidget()
                v = QVBoxLayout(w)
                v.setContentsMargins(0, 0, 0, 0)
                v.setSpacing(0)
                line = QFrame(objectName="divider")
                line.setFixedHeight(1)
                v.addWidget(line)
                h = QHBoxLayout()
                h.setContentsMargins(14, 0, 14, 0)
                h.setSpacing(10)
                text = QLabel(label)
                text.setMinimumHeight(43)
                h.addWidget(text, 1)
                field = self.field(key, label, kind, opt)
                h.addLayout(field) if isinstance(field, QHBoxLayout) else h.addWidget(field)
                v.addLayout(h)
                if key == "learnWords":
                    note = QLabel("Learns songs that only have line timing by listening to them once." if self.can_learn
                                  else "Not included in this download. The project page has the version that can."
                                  if getattr(sys, "frozen", False) else "Not installed. Run install-ml.bat to add it.", objectName="muted")
                    note.setWordWrap(True)
                    note.setContentsMargins(14, 0, 14, 12)
                    v.addWidget(note)
                    if not self.can_learn:  # shown off, whatever is saved
                        self.fields[key].blockSignals(True)
                        self.fields[key].setChecked(False)
                        self.fields[key].setEnabled(False)
                inner.addWidget(w)
                self.rows.append((w, line, card, when))
            col.addWidget(card)
        col.addStretch(1)
        self.scroll.setWidget(page)
        self.show_rows()

    def field(self, key, label, kind, opt):
        v = self.cfg[key]
        if kind in ("slider", "zone"):
            lo, hi, step, write = opt
            s, num = Slider(Qt.Horizontal), QLabel(objectName="value")
            value = lambda i: type(self.defaults[key])(round(lo + i * step, 3))
            s.setFixedWidth(112)
            s.setRange(0, round((hi - lo) / step))
            s.setPageStep(max(1, s.maximum() // 10))
            s.setValue(round((float(v) - lo) / step))
            num.setFixedWidth(52)
            num.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            num.setText(write(value(s.value())))
            s.valueChanged.connect(lambda i: (num.setText(write(value(i))), self.set(key, value(i))))
            if kind == "zone":  # while it's dragged, the screen shows what it does
                s.sliderPressed.connect(lambda: self.on_zones(True))
                s.sliderReleased.connect(lambda: self.on_zones(False))
            h = QHBoxLayout()
            h.setSpacing(6)
            h.addWidget(s)
            h.addWidget(num)
            w = h
        elif kind == "switch":
            off, on = opt or (False, True)
            w = s = Switch(v == on)
            s.toggled.connect(lambda x: self.set(key, on if x else off))
        elif kind == "colour":
            w = s = Swatch(v, lambda rgb: self.set(key, rgb))
        else:
            if key == "monitor":
                opt = opt | {f"MONITOR_{n + 1}": f"Screen {n + 1}" for n in range(len(QGuiApplication.screens()))}
            opt = opt if v in opt else opt | {v: str(v).replace("_", " ").capitalize()}
            w = s = Combo()
            s.setFixedWidth(170)
            for k, text in opt.items():
                s.addItem(text, k)
                if kind == "font" and k in self.families:
                    s.setItemData(s.count() - 1, QFont(self.families[k], 7 if k == "PRESS_START" else 10), Qt.FontRole)
            s.setCurrentIndex(s.findData(v))
            s.currentIndexChanged.connect(lambda _: self.set(key, s.currentData()))
        s.setAccessibleName(label)
        self.fields[key] = s
        return w

    # ---- behaviour
    def set(self, key, value):
        self.cfg = self.load()  # start from what's on disk, so nothing else in the file gets lost
        self.cfg[key] = value
        self.save(self.cfg)
        self.on_change()
        self.show_rows()

    def show_rows(self):
        """Only the rows that do something with the current choices, with a line between each two."""
        seen = set()
        for w, line, card, when in self.rows:
            on = when is None or bool(when(self.cfg))
            w.setVisible(on)
            if on:
                line.setVisible(card in seen)
                seen.add(card)

    def _reset(self):
        if not self.reset_timer.isActive():  # it can't be undone, so it takes a second click
            self.reset.setText("Click again to reset everything")
            self.reset_timer.start()
            return
        self.reset_timer.stop()
        self.reset.setText("Reset settings")
        self.save(dict(self.defaults))
        self.cfg = self.load()
        self.build()
        self.on_change()

    def restyle(self):
        self.setStyleSheet(qss(theme()))
        self.art = None
        self.follow()

    def follow(self):
        title, artist, art, status = self.song()
        self.title.setText(title or "Nothing playing")
        self.artist.setText(artist)
        self.artist.setVisible(bool(artist))
        self.status.setText(status)
        if (art or b"") != self.art:
            self.art = art or b""
            self.cover.setPixmap(self.cover_image(self.art))

    def cover_image(self, data):
        k = self.devicePixelRatioF()
        size = round(48 * k)
        c, img, pm = theme(), QImage(), QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, size, size), 4 * k, 4 * k)
        p.setClipPath(clip)
        if data and img.loadFromData(data):
            img = img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage((size - img.width()) // 2, (size - img.height()) // 2, img)
        else:
            p.fillRect(pm.rect(), QColor(c["card"]))
            p.setFont(icon_font(round(20 * k)))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, MUSIC)
        p.end()
        pm.setDevicePixelRatio(k)
        return pm

    # ---- sliding in and out
    def home(self):
        """Where it sits while it's open, with its margins, as (x, y, w, h)."""
        return self.at.x() - MARGIN, self.at.y() - MARGIN, WIDTH + 2 * MARGIN, self.height() + 2 * MARGIN

    def bring_up(self):
        if not self.open_:
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            g = screen.availableGeometry()  # without the taskbar
            self.setFixedHeight(g.height() - 2 * MARGIN)
            home = self.at = QPoint(g.right() + 1 - WIDTH - MARGIN, g.top() + MARGIN)
            self.open_ = True
            self.follow()
            self.poll.start()
            self.setWindowOpacity(0)
            self.move(home + QPoint(48, 0))
            self.show()
            self.round_corners()
            self.setFocus()  # Tab then starts at the top, with nothing highlighted before that
            self.go(home, 1.0)
        self.raise_()
        self.activateWindow()

    def dismiss(self):
        if self.open_:
            self.open_ = False
            self.poll.stop()
            self.on_zones(False)
            self.go(self.pos() + QPoint(48, 0), 0.0)

    def toggle(self):
        self.dismiss() if self.open_ else self.bring_up()

    def go(self, pos, opacity):
        self.slide.stop()
        self.moving.setStartValue(self.pos())
        self.moving.setEndValue(pos)
        self.fading.setStartValue(self.windowOpacity())
        self.fading.setEndValue(opacity)
        self.slide.start()

    def round_corners(self):
        if sys.platform == "win32":  # Windows 11 rounds it and adds the shadow; Windows 10 ignores this
            import ctypes
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())), 33, ctypes.byref(ctypes.c_int(2)), 4)

    def closeEvent(self, e):  # Alt+F4 closes the sidebar, not the overlay
        e.ignore()
        self.dismiss()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(e)


def make_tray(app, settings):
    """Tray icon: a click opens or closes the sidebar, a right-click opens the menu."""
    tray, menu = QSystemTrayIcon(make_icon(), app), QMenu()
    on = QAction("Show lyrics", menu, checkable=True, checked=True)
    on.toggled.connect(settings.power.setChecked)
    settings.power.toggled.connect(on.setChecked)
    menu.addAction(on)
    menu.addAction("Settings", settings.bring_up)
    menu.addSeparator()
    menu.addAction("Quit", app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda why: settings.toggle() if why == QSystemTrayIcon.Trigger else None)
    app.styleHints().colorSchemeChanged.connect(lambda _: tray.setIcon(make_icon()))
    tray.setToolTip("Lyric Overlay")
    tray.show()
    tray.menu = menu  # keep a reference, or Qt drops the menu
    return tray


def selftest():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from overlay import DEFAULTS
    app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841 (Qt needs it kept)
    disk, zones, power = dict(DEFAULTS), [], []
    s = Settings(lambda: dict(disk), disk.update, DEFAULTS, lambda: None, zones.append, power.append,
                 lambda: ("", "", None, ""), can_learn=True)
    keys = [r[0] for rows in SECTIONS.values() for r in rows]
    assert len(keys) == len(set(keys)) and set(keys) <= set(DEFAULTS) and disk == DEFAULTS, "building changes nothing"
    for rows in SECTIONS.values():
        for key, _, kind, opt, _ in rows:
            w, before = s.fields[key], disk[key]
            if kind in ("slider", "zone"):
                assert abs(opt[0] + w.value() * opt[2] - before) < opt[2], f"{key} can't show its default"
                for end, want in ((w.minimum(), opt[0]), (w.maximum(), opt[1])):
                    w.setValue(end)
                    assert abs(disk[key] - want) < 1e-6, (key, disk[key], want)
            elif kind == "switch":
                w.click()
                assert disk[key] != before
            elif kind == "colour":
                w.choose(0x123456)
                assert disk[key] == 0x123456
            else:
                for i in range(w.count()):
                    w.setCurrentIndex(i)
                    assert disk[key] == w.itemData(i), key
            assert type(disk[key]) is type(DEFAULTS[key]), (key, disk[key])
    row = {key: w for key, (w, *_) in zip(keys, s.rows)}
    s.set("colorMode", "ALBUM")
    assert row["lyricsColorHex"].isHidden() and row["secondColorHex"].isHidden()
    s.set("colorMode", "GRADIENT")
    assert not row["lyricsColorHex"].isHidden() and not row["secondColorHex"].isHidden()
    s.reset.click()
    assert disk != DEFAULTS, "one click must not reset"
    s.reset.click()
    assert disk == DEFAULTS and s.fields["lyricsFont"].currentData() == DEFAULTS["lyricsFont"]
    s.power.click()
    s.fields["edgeX"].sliderPressed.emit()
    s.fields["edgeX"].sliderReleased.emit()
    assert power == [False] and zones == [True, False]
    print("settings ok")


if __name__ == "__main__":
    selftest()
