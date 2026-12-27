"""The overlay's tray icon (bottom-right, under the ^ arrow) and its Settings window.

Settings are saved to settings.json the moment you change them; the overlay picks them up within a frame.
The window shows a live preview drawn by the overlay's own renderer, so what you see there is what you get.
"""
import time
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
                               QSlider, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
FONTS = ["DEFAULT", "MONTSERRAT", "POPPINS", "BEBAS", "RIGHTEOUS", "PLAYFAIR", "LOBSTER", "PACIFICO",
         "PRESS_START", "COMIC_RELIEF", "EAGLE_LAKE"]
TABS = ["Zones", "Text", "Layout", "Colour", "Motion", "Timing"]
# (tab, key, label, kind, options): kind is pct (slider, % of screen), num (min, max, step), int (min, max, step),
# bool, choice, color
SPEC = [
    ("Zones", "monitor", "Show on", "choice", ["FOLLOW_MOUSE", "BOTH_SAME", "BOTH_ACROSS"]),  # + each monitor
    ("Zones", "middleWidth", "Middle width", "pct", (0, 80)),
    ("Zones", "middleHeight", "Middle height", "pct", (0, 80)),
    ("Zones", "edgeX", "Side edges", "pct", (0, 35)),
    ("Zones", "edgeY", "Top & bottom", "pct", (0, 35)),
    ("Text", "lyricsFontScale", "Size", "num", (0.4, 3.0, 0.05)),
    ("Text", "lyricsFont", "Font", "choice", FONTS),
    ("Text", "boldActiveLyric", "Bold", "bool", None),
    ("Text", "lyricsUppercase", "All caps", "bool", None),
    ("Text", "letterSpacing", "Letter spacing", "num", (-2.0, 10.0, 0.5)),
    ("Text", "outlineThickness", "Outline", "num", (0.0, 4.0, 0.25)),
    ("Text", "lyricsDropShadow", "Drop shadow", "bool", None),
    ("Text", "lyricsBgAlpha", "Backdrop", "num", (0.0, 1.0, 0.05)),
    ("Layout", "layoutMode", "Layout", "choice", ["STACK", "WORDS_TILTED", "WORDS", "LINES", "SINGLE", "SCATTER"]),
    ("Layout", "stackStyle", "Stack rows", "choice", ["AROUND", "STRAIGHT"]),
    ("Layout", "lineTilt", "Tilt", "num", (-30.0, 30.0, 1.0)),
    ("Layout", "lineTiltRandom", "Random tilt", "bool", None),
    ("Layout", "lineTiltRange", "Random range", "num", (0.0, 45.0, 1.0)),
    ("Colour", "colorMode", "Colour", "choice", ["ALBUM", "SOLID", "GRADIENT", "RAINBOW_FLOW", "RAINBOW_LINES"]),
    ("Colour", "lyricsColorHex", "Main", "color", None),
    ("Colour", "secondColorHex", "Second", "color", None),
    ("Colour", "lyricsOutlineColorHex", "Outline", "color", None),
    ("Colour", "glowMode", "Glow", "choice", ["STRONG", "SOFT", "OFF"]),
    ("Colour", "glowColor", "Glow colour", "choice", ["MATCH", "WHITE", "BLACK", "CUSTOM"]),
    ("Colour", "glowColorHex", "Custom glow", "color", None),
    ("Motion", "appearAnimation", "Appear", "choice",
     ["POP", "FADE", "DROP", "RISE", "WORDS", "WAVE", "WAVE_DOWN", "TYPEWRITER", "NONE"]),
    ("Motion", "disappearAnimation", "Disappear", "choice",
     ["FADE", "DROP", "RISE", "POP", "WORDS", "WAVE", "WAVE_DOWN", "TYPEWRITER", "DRIFT", "NONE"]),
    ("Motion", "appearLength", "Appear length", "num", (0.2, 3.0, 0.1)),
    ("Motion", "disappearLength", "Disappear length", "num", (0.2, 3.0, 0.1)),
    ("Motion", "idleAnimation", "Idle", "choice", ["FLOAT", "WAVE", "BOUNCE", "SHAKE", "PULSE", "SWAY", "NONE"]),
    ("Motion", "idleStrength", "Idle strength", "num", (0.0, 3.0, 0.1)),
    ("Motion", "voiceShake", "Voice shake", "num", (0.0, 2.0, 0.1)),
    ("Timing", "timeOffsetMs", "Offset", "int", (-3000, 3000, 10)),
    ("Timing", "learnWords", "Learn word timing", "bool", None),
]
TIPS = {
    "monitor": "Follow mouse: the monitor your mouse is on. Both same: copies. Both across: lines spread over them. "
               "Monitor 1 is your main one.",
    "middleWidth": "Empty box around your crosshair.", "edgeX": "Empty strip on the left and right of the screen.",
    "lyricsBgAlpha": "Dark box behind each line. 0 is none.", "colorMode": "Album: colours from the song's cover.",
    "voiceShake": "How hard the sung word reacts to the singer. 0 is off.",
    "learnWords": "When no site has word times, learn them by listening to the song once. "
                  "Needs the machine learning extra (install-ml.bat). Applies from the next song.",
    "timeOffsetMs": "Positive shows words later, negative earlier.", "stackStyle": "Around tilts rows alternately.",
}

BG, LINE, MUTED, TEXT = "#0b0b0c", "#242428", "#6c6c72", "#dcdcdf"


def qss(accent):
    return f"""
    * {{ font-family: 'Segoe UI'; font-size: 13px; color: {TEXT}; }}
    #root, #left, QScrollArea, #rows {{ background: {BG}; }}
    #mark {{ font-family: '{DISPLAY}'; font-size: 30px; letter-spacing: 2px; color: white; }}
    #song {{ color: {MUTED}; font-size: 12px; }}
    QPushButton#tab {{ font-family: '{DISPLAY}'; font-size: 20px; letter-spacing: 1px; color: #5a5a60;
                       background: transparent; border: none; border-bottom: 2px solid transparent; padding: 2px 0 4px 0; }}
    QPushButton#tab:hover {{ color: #a0a0a6; }}
    QPushButton#tab:checked {{ color: white; border-bottom: 2px solid {accent}; }}
    QPushButton#power {{ font-family: '{DISPLAY}'; font-size: 18px; letter-spacing: 1px; background: transparent;
                         border: 1px solid #333; padding: 3px 12px 1px 12px; color: {MUTED}; }}
    QPushButton#power:checked {{ border-color: {accent}; color: {accent}; }}
    QFrame#row {{ border: none; border-bottom: 1px solid {LINE}; }}
    #label {{ color: {TEXT}; }}
    #value {{ color: {MUTED}; font-family: 'Consolas'; font-size: 12px; }}
    QSlider::groove:horizontal {{ height: 2px; background: #2c2c30; }}
    QSlider::sub-page:horizontal {{ background: {accent}; }}
    QSlider::handle:horizontal {{ background: white; width: 8px; height: 14px; margin: -6px 0; }}
    QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid #4a4a50; background: transparent; }}
    QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
    QPushButton#opt {{ background: transparent; border: none; color: #6a6a70; padding: 4px 6px; }}
    QPushButton#opt:hover {{ color: {TEXT}; }}
    QPushButton#opt:checked {{ color: white; text-decoration: underline; }}
    QPushButton#drop {{ background: transparent; border: none; border-bottom: 1px solid #333; color: white;
                        padding: 4px 2px; text-align: left; min-width: 140px; }}
    QPushButton#drop:hover {{ border-bottom-color: {accent}; }}
    QPushButton#swatch {{ border: 1px solid #444; min-width: 16px; max-width: 16px; min-height: 16px; max-height: 16px; }}
    QPushButton#text {{ background: transparent; border: none; color: {MUTED}; text-decoration: underline; padding: 0; }}
    QPushButton#text:hover, QPushButton#text:checked {{ color: {accent}; }}
    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 6px; }}
    QScrollBar::handle:vertical {{ background: #2a2a2e; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
    QMenu {{ background: #141416; border: 1px solid #2a2a2e; padding: 4px 0; }}
    QMenu::item {{ padding: 6px 26px 6px 18px; }}
    QMenu::item:selected {{ background: #222226; color: white; }}
    QMenu::separator {{ height: 1px; background: #2a2a2e; margin: 4px 0; }}
    QToolTip {{ background: #141416; color: {TEXT}; border: 1px solid #2a2a2e; padding: 4px 6px; }}
    """


DISPLAY = "Segoe UI"  # replaced by Bebas Neue once it's loaded


def load_display_font():
    global DISPLAY
    ids = QFontDatabase.addApplicationFont(str(HERE / "fonts" / "bebas.ttf"))
    fams = QFontDatabase.applicationFontFamilies(ids) if ids >= 0 else []
    if fams:
        DISPLAY = fams[0]


def pretty(v):
    return str(v).replace("_", " ").capitalize()


def make_icon(size=64):
    """A white note on black: the tray and window icon."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#101012"))
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.16, size * 0.16)
    f = QFont("Segoe UI Symbol")
    f.setPixelSize(int(size * 0.72))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(0, -size * 0.05, size, size), Qt.AlignCenter, "\u266a")
    p.end()
    return pm


class Preview(QWidget):
    """The overlay's own renderer, drawing the current song (or a sample) into a small 16:9 screen."""

    def __init__(self, renderer_cls, live, sample):
        super().__init__()
        self.r = renderer_cls(1920, 1080)
        self.live, self.sample, self.src = live, sample, None
        self.zones, self.t0, self.caption = False, time.time(), ""
        self.setMinimumSize(480, 270)
        self.timer = QTimer(self, interval=33, timeout=self.update)

    def showEvent(self, e):
        self.timer.start()

    def hideEvent(self, e):
        self.timer.stop()

    def paintEvent(self, _):
        lines, timed, pos, album, meter = self.live()
        if not lines:  # nothing playing: loop the sample song
            lines, timed, album = self.sample, None, None
            pos = 24000 + ((time.time() - self.t0) * 1000) % 16000
        if lines is not self.src:
            self.src = lines
            self.r.set_lines(lines, timed)
        self.r.timed, self.r.album, self.r.meter = (timed if timed is not None else self.r.timed), album, meter
        self.r.reload_config()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = min(self.width(), (self.height() - 30) * 16 / 9)
        h = w * 9 / 16
        s = QRectF(self.width() - w, 0, w, h)  # top-right, caption underneath
        g = QRadialGradient(s.center(), w * 0.7)  # a dim "game" behind the lyrics
        g.setColorAt(0, QColor("#24262b"))
        g.setColorAt(1, QColor("#111214"))
        p.fillRect(s, g)
        c = self.r.cfg
        ex, ey = w * float(c["edgeX"]) / 100, h * float(c["edgeY"]) / 100
        mw, mh = w * float(c["middleWidth"]) / 100, h * float(c["middleHeight"]) / 100
        free = s.adjusted(ex, ey, -ex, -ey)
        mid = QRectF(s.center().x() - mw / 2, s.center().y() - mh / 2, mw, mh)
        if self.zones:
            dead = QPainterPath()
            dead.addRect(s)
            inner = QPainterPath()
            inner.addRect(free)
            dead = dead.subtracted(inner)
            dead.addRect(mid)
            p.fillPath(dead, QBrush(QColor(255, 255, 255, 34), Qt.BDiagPattern))
        p.setPen(QPen(QColor(255, 255, 255, 60 if self.zones else 22), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(free)
        p.drawRect(mid)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))  # crosshair
        cx, cy = s.center().x(), s.center().y()
        p.drawLine(QPointF(cx - 5, cy), QPointF(cx + 5, cy))
        p.drawLine(QPointF(cx, cy - 5), QPointF(cx, cy + 5))
        p.save()
        p.setClipRect(s)
        p.translate(s.topLeft())
        p.scale(w / 1920, h / 1080)
        self.r.draw(p, pos + float(c["timeOffsetMs"]))
        p.restore()
        p.setPen(QPen(QColor("#2a2a2e"), 1))
        p.drawRect(s.adjusted(0, 0, -1, -1))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(s.left(), s.bottom() + 8, s.width(), 20), Qt.AlignLeft | Qt.AlignTop, self.caption)


class Settings(QWidget):
    power_changed = Signal(bool)

    def __init__(self, load, save, on_change, on_zones, renderer_cls=None, live=None, sample=None, song=None):
        super().__init__()
        load_display_font()
        self.load, self.save, self.on_change, self.on_zones, self.song = load, save, on_change, on_zones, song
        self.cfg, self.accent = load(), "#e8e8e8"
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("Lyric Overlay")
        self.setWindowIcon(QIcon(make_icon()))
        self.setStyleSheet(qss(self.accent))
        self.resize(1180, 640)
        self.setMinimumSize(980, 520)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        left = QWidget(objectName="left")
        left.setFixedWidth(440)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(32, 26, 24, 20)
        lv.setSpacing(0)
        top = QHBoxLayout()
        top.addWidget(QLabel("Lyric Overlay", objectName="mark"))
        top.addStretch(1)
        self.power = QPushButton("On", objectName="power", checkable=True, checked=True)
        self.power.setCursor(Qt.PointingHandCursor)
        self.power.setToolTip("Show or hide the lyrics (same as left-clicking the tray icon)")
        self.power.toggled.connect(self._power)
        top.addWidget(self.power, 0, Qt.AlignVCenter)
        lv.addLayout(top)
        lv.addSpacing(18)
        tabs = QHBoxLayout()
        tabs.setSpacing(18)
        self.tabs, self.pages = [], QStackedWidget()
        for i, name in enumerate(TABS):
            b = QPushButton(name, objectName="tab", checkable=True, checked=i == 0)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_tab(i))
            self.tabs.append(b)
            tabs.addWidget(b)
            page = QWidget(objectName="rows")
            col = QVBoxLayout(page)
            col.setContentsMargins(0, 8, 8, 8)
            col.setSpacing(0)
            for tab, key, label, kind, opt in SPEC:
                if key == "monitor":
                    opt = opt + [f"MONITOR_{n + 1}" for n in range(len(QGuiApplication.screens()))]
                if tab == name:
                    col.addWidget(self.row(label, self.field(key, kind, opt), TIPS.get(key)))
            if name == "Zones":
                self.screen_btn = QPushButton("Show zones on my screen", objectName="text", checkable=True)
                self.screen_btn.setCursor(Qt.PointingHandCursor)
                self.screen_btn.toggled.connect(self._screen)
                col.addSpacing(14)
                col.addWidget(self.screen_btn, 0, Qt.AlignLeft)
            col.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidget(page)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.pages.addWidget(scroll)
        tabs.addStretch(1)
        lv.addLayout(tabs)
        lv.addSpacing(8)
        lv.addWidget(self.pages, 1)
        outer.addWidget(left)

        right = QWidget(objectName="left")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 34, 32, 20)
        self.preview = Preview(renderer_cls, live, sample) if renderer_cls else QWidget()
        rv.addWidget(self.preview, 1)
        outer.addWidget(right, 1)
        self.show_tab(0)
        self.poll = QTimer(self, interval=500, timeout=self._follow)

    # ---- building blocks
    def row(self, label, control, tip=None):
        f = QFrame(objectName="row")
        f.setMinimumHeight(46)
        h = QHBoxLayout(f)
        h.setContentsMargins(0, 6, 0, 6)
        l = QLabel(label, objectName="label")
        if tip:
            f.setToolTip(tip)
        h.addWidget(l, 1)
        h.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
        return f

    def set(self, key, value):
        self.cfg = self.load()  # start from what's on disk, so nothing else in the file gets lost
        self.cfg[key] = value
        self.save(self.cfg)
        self.on_change()
        if isinstance(self.preview, Preview):
            self.preview.r.cfg_checked = 0

    def field(self, key, kind, opt):
        v = self.cfg.get(key)
        if kind in ("pct", "num", "int"):
            lo, hi = opt[0], opt[1]
            step = 1 if kind == "pct" else opt[2]
            fmt = (lambda x: f"{x:.0f}%") if kind == "pct" else (lambda x: f"{x:+d}ms") if kind == "int" \
                else (lambda x: f"{x:.2f}".rstrip("0").rstrip("."))
            val = (lambda i: int(lo + i * step)) if kind == "int" else (lambda i: round(lo + i * step, 3))
            w, s, num = QWidget(), QSlider(Qt.Horizontal), QLabel(objectName="value")
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(12)
            s.setFixedWidth(170)
            s.setRange(0, round((hi - lo) / step))
            s.setValue(round((float(v) - lo) / step))
            s.setCursor(Qt.PointingHandCursor)
            num.setFixedWidth(52)
            num.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            num.setText(fmt(val(s.value())))
            s.valueChanged.connect(lambda i: (num.setText(fmt(val(i))), self.set(key, val(i))))
            h.addWidget(s)
            h.addWidget(num)
            return w
        if kind == "bool":
            w = QCheckBox()
            w.setCursor(Qt.PointingHandCursor)
            w.setChecked(bool(v))
            w.toggled.connect(lambda x: self.set(key, x))
            return w
        if kind == "choice":
            cur = str(v).upper()
            opts = opt if cur in opt else opt + [cur]
            if len(opts) <= 4:  # few options: all visible, the chosen one underlined
                w = QWidget()
                h = QHBoxLayout(w)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(2)
                btns = []
                for o in opts:
                    b = QPushButton(pretty(o), objectName="opt", checkable=True, checked=o == cur)
                    b.setAutoExclusive(True)
                    b.setCursor(Qt.PointingHandCursor)
                    b.clicked.connect(lambda _=False, o=o: self.set(key, o))
                    btns.append(b)
                    h.addWidget(b)
                return w
            b = QPushButton(pretty(cur) + "   \u25be", objectName="drop")  # many: a menu
            b.setCursor(Qt.PointingHandCursor)
            m = QMenu(b)
            for o in opts:
                m.addAction(pretty(o), lambda o=o: (b.setText(pretty(o) + "   \u25be"), self.set(key, o)))
            b.clicked.connect(lambda: m.exec(b.mapToGlobal(b.rect().bottomLeft())))
            return b
        w = QWidget()  # colour: hex + square swatch
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        hexl, sw = QLabel(objectName="value"), QPushButton(objectName="swatch")
        sw.setCursor(Qt.PointingHandCursor)

        def paint(rgb):
            hexl.setText(f"#{int(rgb):06X}")
            sw.setStyleSheet(f"background: #{int(rgb):06X};")

        def pick():
            c = QColorDialog.getColor(QColor(f"#{int(self.load().get(key, 0)):06X}"), self, "Pick a colour")
            if c.isValid():
                rgb = (c.red() << 16) | (c.green() << 8) | c.blue()
                paint(rgb)
                self.set(key, rgb)
        paint(v or 0)
        sw.clicked.connect(pick)
        h.addWidget(hexl)
        h.addWidget(sw)
        return w

    # ---- behaviour
    def show_tab(self, i):
        for n, b in enumerate(self.tabs):
            b.setChecked(n == i)
        self.pages.setCurrentIndex(i)
        if isinstance(self.preview, Preview):
            self.preview.zones = TABS[i] == "Zones"

    def _follow(self):
        """Window accent and caption follow the song that's playing."""
        key, album = self.song() if self.song else (None, None)
        if isinstance(self.preview, Preview):
            self.preview.caption = f"{key[0]}  \u00b7  {key[1]}" if key else "Nothing playing: showing a sample"
        accent = f"#{album[1]:06X}" if album else "#e8e8e8"
        if accent != self.accent:
            self.accent = accent
            self.setStyleSheet(qss(accent))

    def _power(self, on):
        self.power.setText("On" if on else "Off")
        self.power_changed.emit(on)

    def _screen(self, on):
        self.screen_btn.setText("Hide zones from my screen" if on else "Show zones on my screen")
        self.on_zones(on)

    def hideEvent(self, e):
        self.screen_btn.setChecked(False)  # never leave the screen tinted with nobody looking at Settings
        self.poll.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        self._follow()
        self.poll.start()
        try:  # dark title bar to match (Windows 10 2004+ / 11)
            import ctypes
            on = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(int(self.winId()), 20, ctypes.byref(on), 4)
        except Exception:
            pass

    def bring_up(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()


def make_tray(app, settings, on_toggle):
    """Tray icon: left-click turns lyrics on/off; double-click or the menu opens Settings."""
    tray = QSystemTrayIcon(QIcon(make_icon()), app)
    menu = QMenu()
    menu.setStyleSheet(qss("#e8e8e8"))
    on = QAction("Lyrics on", menu, checkable=True, checked=True)

    def apply(x):
        on_toggle(x)
        tray.setToolTip(f"Lyric Overlay: {'on' if x else 'off'}")
        on.setChecked(x)
        settings.power.setChecked(x)
    on.toggled.connect(apply)
    settings.power_changed.connect(apply)
    menu.addAction(on)
    menu.addAction("Settings...", settings.bring_up)
    menu.addSeparator()
    menu.addAction("Quit", app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: on.toggle() if r == QSystemTrayIcon.Trigger
                           else settings.bring_up() if r == QSystemTrayIcon.DoubleClick else None)
    tray.setToolTip("Lyric Overlay: on")
    tray.show()
    tray.menu = menu  # keep a reference, or Qt drops the menu
    return tray
