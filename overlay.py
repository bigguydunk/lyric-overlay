"""Shows the lyrics of the current song (whatever Windows reports as playing) on top of other windows.

Lines are placed at free positions around the centre of the screen, and the current word is highlighted.

  python overlay.py                 run it (tray icon > Quit to stop)
  python overlay.py --test          self-check
  python overlay.py --preview F.png render a few frames of a sample song to an image, no window
"""
import asyncio, colorsys, json, math, random, re, sys, threading, time
from pathlib import Path

from lyrics import (CJK, FURI, asides, bare_title, borrow_asides, fetch_lyrics, join_tokens, parse_krc, parse_lrc, parse_mux, parse_yrc,
                    ruby_for, same_artist, same_song, tagger, tidy)

HERE = Path(__file__).resolve().parent
DATA = Path(sys.executable).parent if getattr(sys, "frozen", False) else HERE  # next to the .exe, or to this file
SETTINGS = DATA / "settings.json"  # changed in tray > Settings
BASE_PX = 30        # text height at size 1.0
CENTER = (0.36, 0.4) # middle box (fraction of screen width, height) kept clear: set from settings.json
EDGE = (0.13, 0.13)  # outer band (fraction of screen width, height) kept clear: set from settings.json
TRAIL_MS, TRAIL_ALPHA = 560, 0.2   # faint smoke from the last line to the next one: how long, how visible
RECENT_S = 2.0      # a new line also avoids where lines were in the last 2 s, so it never lands on a fading one
LINE_LEAD_MS = 600  # a line shows up this long before its first word, so you can read ahead a little
CJK_LEAD_MS = 1500  # ...and this long for Japanese/Chinese, which take longer to read
DIM_RGB = 0xEDEDED  # colour of every word that isn't being sung right now
HL_LEAD_MS = 120    # the highlight lands this much before the sung time: on time to the eye, not late
VOICE_FX = 1.0      # how hard the sung word reacts to the music (0 = off): set from settings.json "voiceShake"
HL_MS = 90          # how fast a word brightens / dims as it becomes / stops being the current one
SLIDE_MS = 160      # how long the glow behind the lyrics takes to slide to the next word
LINGER_MS = 1200    # a line stays this long after its last word when the next line is far away
IN_MS, OUT_MS = 260, 380  # appear / disappear length at length 1.0

DEFAULTS = {
    "layoutMode": "STACK", "appearAnimation": "POP", "disappearAnimation": "FADE", "idleAnimation": "FLOAT",
    "idleSpeed": 1.0, "idleStrength": 0.8, "appearLength": 1.0, "disappearLength": 1.0,
    "lyricsFont": "POPPINS", "lyricsFontScale": 1.25, "lyricsUppercase": False, "boldActiveLyric": True,
    "colorMode": "ALBUM", "lyricsColorHex": 0xFF8000, "secondColorHex": 0xF2B33D, "colorFlowSpeed": 1.0,
    "lyricsOutlineColorHex": 0x101014, "outlineThickness": 1.0, "glowMode": "STRONG", "glowColor": "MATCH",
    "glowColorHex": 0xFFFFFF, "lyricsDropShadow": True, "lyricsBgAlpha": 0.0, "lineTilt": 6.0,
    "lineTiltRandom": False, "lineTiltRange": 15.0, "letterSpacing": 0.0, "lineSpacing": 0.0,
    "lyricsWrapWidth": 110, "timeOffsetMs": 0, "stackStyle": "AROUND", "scatterVariety": 1.0,
    "middleWidth": 36, "middleHeight": 40, "edgeX": 13, "edgeY": 13,  # kept clear, in % of the screen
    "voiceShake": 1.0,
    "monitor": "FOLLOW_MOUSE",  # or BOTH_SAME, BOTH_ACROSS, MONITOR_1 (the main one), MONITOR_2...
    "learnWords": True,         # with the machine learning extra: learn word times by listening (see align.py)
}
FONT_FILES = {"MONTSERRAT": "montserrat", "POPPINS": "poppins", "BEBAS": "bebas", "RIGHTEOUS": "righteous",
              "PLAYFAIR": "playfair", "LOBSTER": "lobster", "PACIFICO": "pacifico", "PRESS_START": "press_start",
              "COMIC_RELIEF": "comic_relief", "EAGLE_LAKE": "eagle_lake"}
FALLBACK_FONT = "Segoe UI"

RUBY_K = 0.5    # furigana size, relative to the word under it
CJK_SCALE = 1.3  # Japanese/Chinese lines are drawn this much bigger: dense characters need it to be readable

def leave_ms(lines, i):
    """When line i starts leaving: when the next line starts, or LINGER_MS after its last word if that's sooner."""
    _, end, words = lines[i]
    stay = max(end, words[-1][0] + 400) + LINGER_MS
    return min(lines[i + 1][0], stay) if i + 1 < len(lines) else stay


def visible(lines, pos, out_ms):
    """Indices of lines on screen at pos: from their start until their disappear animation has finished."""
    return [i for i, (start, _, ws) in enumerate(lines) if start - lead_ms(ws) <= pos < leave_ms(lines, i) + out_ms]


def lead_ms(words):
    return CJK_LEAD_MS if any(CJK.search(w) for _, w in words) else LINE_LEAD_MS


# ---------------------------------------------------------------- settings

def load_config():
    global CENTER, EDGE, VOICE_FX
    cfg = dict(DEFAULTS)
    if SETTINGS.exists():
        try:
            cfg.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
        except Exception as e:
            print(f"[config] {SETTINGS.name} unreadable, using defaults: {e}", flush=True)
    CENTER = (float(cfg["middleWidth"]) / 100, float(cfg["middleHeight"]) / 100)
    EDGE = (float(cfg["edgeX"]) / 100, float(cfg["edgeY"]) / 100)
    VOICE_FX = float(cfg["voiceShake"])
    for k in ("layoutMode", "appearAnimation", "disappearAnimation", "idleAnimation", "lyricsFont", "colorMode",
              "glowMode", "glowColor", "stackStyle", "monitor"):
        cfg[k] = str(cfg[k]).upper()
    return cfg


def save_config(cfg):
    tmp = SETTINGS.with_suffix(".tmp")  # write then swap, so the overlay never reads half a file
    tmp.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS)


def qcolor(rgb, alpha=1.0):
    from PySide6.QtGui import QColor
    c = QColor((int(rgb) >> 16) & 255, (int(rgb) >> 8) & 255, int(rgb) & 255)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def mix_rgb(a, b, k):
    return sum(round(((a >> sh) & 255) * (1 - k) + ((b >> sh) & 255) * k) << sh for sh in (16, 8, 0))


def album_colors(data):
    """(text_rgb, glow_rgb) from cover-art bytes: the cover's most common vivid hue (lightened for the text) and
    its second most common one for the glow. None for a grey/black-and-white cover."""
    from PySide6.QtGui import QImage, QColor
    img = QImage()
    if not data or not img.loadFromData(bytes(data)):
        return None
    img = img.scaled(48, 48)
    bins = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            h, sat, val = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
            if h < 0 or sat < 0.25 or val < 0.3:
                continue
            w = sat * val
            b = bins.setdefault(int(h * 18) % 18, [0.0, 0.0, 0.0, 0.0])
            b[0] += w
            b[1] += c.red() * w
            b[2] += c.green() * w
            b[3] += c.blue() * w
    ranked = sorted(bins.items(), key=lambda kv: -kv[1][0])
    if not ranked or ranked[0][1][0] < 8:  # under ~1% vivid pixels: call it grey
        return None

    def tone(entry, sat_min, sat_max):
        w, r, g, b = entry
        c = QColor(round(r / w), round(g / w), round(b / w))
        c = QColor.fromHsvF(max(0.0, c.hsvHueF()), min(sat_max, max(sat_min, c.hsvSaturationF())), 1.0)
        return (c.red() << 16) | (c.green() << 8) | c.blue()

    main = ranked[0]
    other = next((kv for kv in ranked[1:] if min(abs(kv[0] - main[0]), 18 - abs(kv[0] - main[0])) >= 2
                  and kv[1][0] >= main[1][0] * 0.15), main)
    return tone(main[1], 0.25, 0.45), tone(other[1], 0.7, 1.0)


STOPWORDS = set("a an the to of and or but in on at by for with from as is am are was were be been it its i you he "
                "she we they me my your his her our their this that so if do did not no oh".split())
MIN_K, MAX_K = 0.8, 1.9  # smallest / biggest a stacked word may be, times the base size


def emphasis(text, words, k):
    """Size factor for word k: little words smaller, long words and held notes bigger."""
    w = re.sub(r"[^\w']", "", text.lower())
    dur = words[k + 1][0] - words[k][0] if k + 1 < len(words) else 800
    f = 0.82 if w in STOPWORDS else 1.0
    if len(w) >= 6:
        f += 0.1
    if dur >= 1200:
        f += 0.4
    elif dur >= 700:
        f += 0.22
    return f


def ease_out(p):
    return 1 - (1 - p) ** 3


def back_out(p):  # overshoots a little, then settles
    c = 1.9
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2


# ---------------------------------------------------------------- animation (pure, per letter)

def appear_fx(kind, el, i, n, word_i, size, length):
    """(dx, dy, scale, alpha) for letter i of n, el ms after its word was sung."""
    dur = IN_MS * max(0.1, length)
    if kind == "NONE":
        return 0, 0, 1, 1.0 if el >= 0 else 0
    if kind == "TYPEWRITER":
        return 0, 0, 1, 1.0 if el >= i * 38 * length else 0
    if kind in ("WAVE", "WAVE_DOWN"):
        p = clamp01((el - i * 32 * length) / dur)
        return 0, (1 - ease_out(p)) * size * 0.55 * (1 if kind == "WAVE" else -1), 1, p
    p = clamp01(el / dur)
    if kind == "FADE":
        return 0, 0, 1, p
    if kind == "DROP":
        return 0, -(1 - ease_out(p)) * size * 1.1, 1, clamp01(p * 2)
    if kind == "RISE":
        return 0, (1 - ease_out(p)) * size * 1.1, 1, clamp01(p * 2)
    if kind == "WORDS":
        return 0, 0, 0.75 + 0.25 * ease_out(p), clamp01(p * 2)
    return 0, 0, max(0.05, 0.35 + 0.65 * back_out(p)), clamp01(p * 2.5)  # POP (default)


def disappear_fx(kind, el, i, n, word_i, words, size, length):
    """(dx, dy, scale, alpha) for letter i, el ms after the line started leaving (el < 0: not leaving)."""
    if el < 0:
        return 0, 0, 1, 1
    dur = OUT_MS * max(0.1, length)
    if kind == "NONE":
        return 0, 0, 1, 0
    if kind == "TYPEWRITER":  # backspace: last letter of the last word goes first
        order = (words - 1 - word_i) * 6 + (n - 1 - i)
        return 0, 0, 1, 0.0 if el >= order * 22 * length else 1
    if kind == "WORDS":  # word by word from the end, each dropping
        p = clamp01((el - (words - 1 - word_i) * 70 * length) / (dur * 0.7))
        return 0, p * p * size, 1, 1 - p
    if kind in ("WAVE", "WAVE_DOWN"):
        p = clamp01((el - i * 26 * length) / (dur * 0.7))
        return 0, -p * size * 0.8 * (1 if kind == "WAVE" else -1), 1, 1 - p
    p = clamp01(el / dur)
    if kind == "DROP":
        return 0, p * p * size * 1.6, 1, 1 - p
    if kind == "RISE":
        return 0, -p * p * size * 1.6, 1, 1 - p
    if kind == "POP":  # shrink
        return 0, 0, 1 - p, 1 - p * p
    if kind == "DRIFT":
        return ease_out(p) * size * 2.2, -p * size * 0.4, 1, 1 - p
    return 0, 0, 1, 1 - p  # FADE (default)


def idle_fx(kind, now_s, word_i, size, speed, strength):
    """(dx, dy, scale, rotation) while a word just sits there."""
    ph, w = word_i * 0.7, now_s * speed
    if kind == "FLOAT":
        return 0, math.sin(w * 1.7 + ph * 0.3) * size * 0.07 * strength, 1, 0
    if kind == "WAVE":
        return 0, math.sin(w * 4 + ph) * size * 0.08 * strength, 1, 0
    if kind == "BOUNCE":
        return 0, -abs(math.sin(w * 3.2 + ph * 0.5)) * size * 0.09 * strength, 1, 0
    if kind == "SHAKE":
        return math.sin(w * 41 + ph * 9) * 1.6 * strength, math.cos(w * 37 + ph * 5) * 1.6 * strength, 1, 0
    if kind == "PULSE":
        return 0, 0, 1 + math.sin(w * 3.4) * 0.045 * strength, 0
    if kind == "SWAY":
        return 0, 0, 1, math.sin(w * 2.1 + ph * 0.3) * 4 * strength
    return 0, 0, 1, 0


# ---------------------------------------------------------------- layout

class Piece:
    __slots__ = ("text", "word_i", "t", "size", "x", "y", "rot", "w", "h", "aside", "under")

    def __init__(self, text, word_i, t, size):
        self.text, self.word_i, self.t, self.size = text, word_i, t, size
        self.aside = False  # backing vocal from (brackets): drawn small, dimmer, hanging off the line
        self.under = None   # scatter only: the word this backing vocal hangs off; x and y are relative to it until placed
        self.x = self.y = self.rot = 0.0
        self.w = self.h = 0.0


class Block:
    """One lyric line laid out: pieces relative to (x, y) on screen, unless `free` (scatter: pieces are absolute)."""

    def __init__(self, idx, pieces, w, h, rot=0.0, free=False):
        self.idx, self.pieces, self.w, self.h, self.rot, self.free = idx, pieces, w, h, rot, free
        self.x = self.y = 0.0


def flow(pieces, max_w, gap_k, line_k, center=True):
    """Lays pieces out left-to-right in rows no wider than max_w; returns (w, h)."""
    rows, row, x = [], [], 0.0
    for p in pieces:
        gap = p.size * gap_k if row else 0
        if row and x + gap + p.w > max_w:
            rows.append(row)
            row, x, gap = [], 0.0, 0
        row.append((p, x + gap))
        x += gap + p.w
    if row:
        rows.append(row)
    width = max((r[-1][1] + r[-1][0].w for r in rows), default=0)
    y = 0.0
    for r in rows:
        rw = r[-1][1] + r[-1][0].w
        rh = max(p.h for p, _ in r)
        off = (width - rw) / 2 if center else 0
        for p, px in r:
            p.x, p.y = off + px, y + (rh - p.h) * 0.8  # bottoms roughly line up
        y += rh * line_k
    return width, y


ASIDE_K = 0.5  # (backing vocals) are this size of the main words


def join_asides(lines):
    """Lyrics often give (backing vocals) a line of their own: joins it to the line before while that one is still on
    screen, so they show up beside it instead of somewhere else."""
    out = []
    for start, end, words in lines:
        if out and all(asides(words)):
            s0, e0, w0 = out[-1]
            small = asides(w0)
            if not all(small) and sum(small) + len(words) <= 8 and start - max(e0, w0[-1][0]) <= LINGER_MS:
                out[-1] = (s0, max(e0, end), w0 + words)
                continue
        out.append((start, end, words))
    return out


def layout_line(idx, words, cfg, measure, rng, screen_w=1e9):
    """Block for one line, with any (backing vocals) small and hung below its right end."""
    flags = asides(words)
    if not any(flags):
        return _layout(idx, words, cfg, measure, rng, screen_w)
    strip = lambda w: re.sub(r"[()\uff08\uff09]", "", w).rstrip(",\uff0c") or w
    if all(flags):  # the whole line is backing vocals: small, and in plain rows, as the other layouts enlarge words
        b = _layout(idx, [(t, strip(w)) for t, w in words],
                    dict(cfg, lyricsFontScale=float(cfg["lyricsFontScale"]) * ASIDE_K,
                         layoutMode="SINGLE" if cfg["layoutMode"] == "SINGLE" else "LINES"),
                    measure, rng, screen_w)
        for p in b.pieces:
            p.aside = True
        return b
    keep = [k for k, f in enumerate(flags) if not f]
    b = _layout(idx, [words[k] for k in keep], cfg, measure, rng, screen_w)
    for p in b.pieces:
        p.word_i = keep[p.word_i]  # back to the line's own word numbers, which timing goes by
    base = BASE_PX * max(0.2, float(cfg["lyricsFontScale"])) * ASIDE_K * (CJK_SCALE if any(CJK.search(w) for _, w in words) else 1)
    small = []
    for k, f in enumerate(flags):
        if f:
            t, w = words[k]
            p = Piece(strip(w.upper() if cfg["lyricsUppercase"] else w), k, t, base)
            p.w, p.h = measure(p.text, base)
            p.aside = True
            small.append(p)
    if b.free:  # scatter: they hang off the word before them, or the first one if the line starts with them
        for m in b.pieces:
            own = [p for p in small if max((q.word_i for q in b.pieces if q.word_i < p.word_i),
                                           default=b.pieces[0].word_i) == m.word_i]
            flow(own, max(m.w, base * 8), 0.3, 1.0, center=False)
            for p in own:
                p.x, p.y, p.rot, p.under = p.x + m.w * 0.6, p.y + m.h * 0.95, -5.0, m
        b.pieces = sorted(b.pieces + small, key=lambda p: p.word_i)
        return b
    aw = ah = 0.0
    for p in small:  # each (group) starts a row of its own
        if flags[p.word_i - 1] and p is not small[0]:
            continue
        end = next((k for k in range(p.word_i, len(flags)) if not flags[k]), len(flags))
        group = [q for q in small if p.word_i <= q.word_i < end]
        w, h = flow(group, max(b.w, base * 8), 0.3, 1.0, center=False)
        for q in group:
            q.y += ah
        aw, ah = max(aw, w), ah + h
    ox, oy = max(0.0, b.w * 0.92 - aw * 0.4), b.h - ah * 0.1  # hangs off the bottom right, tucked in a little
    for p in small:
        p.x, p.y, p.rot = p.x + ox, p.y + oy, -5.0
    b.pieces = sorted(b.pieces + small, key=lambda p: p.word_i)
    b.w, b.h = max(b.w, ox + aw), oy + ah
    return b


def _layout(idx, words, cfg, measure, rng, screen_w=1e9):
    """Block for one line. measure(text, px) -> (w, h). Rows wrap before they'd run off a screen_w-wide screen."""
    mode, base = cfg["layoutMode"], BASE_PX * max(0.2, float(cfg["lyricsFontScale"]))
    if any(CJK.search(w) for _, w in words):
        base *= CJK_SCALE
    upper = cfg["lyricsUppercase"]
    line_k = 1.05 + 0.1 * float(cfg["lineSpacing"])
    max_w = min(base * max(8.0, float(cfg["lyricsWrapWidth"]) / 7.5), screen_w * (1 - CENTER[0] - 2 * EDGE[0]) / 2)
    tilt = float(cfg["lineTiltRange"] if cfg["lineTiltRandom"] else cfg["lineTilt"])
    pieces = []
    for k, (t, w) in enumerate(words):
        size = base
        if mode == "WORDS":
            size = base * (1.7 if k == 0 else 1.0)
        elif mode == "WORDS_TILTED":
            size = base * (rng.uniform(1.35, 1.85) if k == 0 else rng.uniform(0.75, 1.45))
        elif mode == "SCATTER":
            v = float(cfg["scatterVariety"])
            size = base * rng.uniform(1 - 0.35 * v, 1 + 0.6 * v)
        p = Piece(w.upper() if upper else w, k, t, size)
        p.w, p.h = measure(p.text, size)
        pieces.append(p)
    if mode in ("LINES", "SINGLE"):
        for p in pieces:
            p.t = words[0][0]  # whole line at once
    if mode == "SCATTER":
        for p in pieces:
            p.rot = rng.uniform(-tilt, tilt) * float(cfg["scatterVariety"])
        return Block(idx, pieces, 0, 0, free=True)
    if mode == "STACK":  # rows of 1-3 words, sized by emphasis, rows nudged (not forced) to a similar width
        target = base * 6.5
        for p in pieces:
            p.size = base * emphasis(p.text, words, p.word_i)
            p.w, p.h = measure(p.text, p.size)
        rows, i = [], 0
        while i < len(pieces):
            n = min(len(pieces) - i, rng.choice((1, 2, 2, 3)))
            rows.append(pieces[i:i + n])
            i += n
        y = 0.0
        for r_i, r in enumerate(rows):
            natural = sum(p.w for p in r) + base * 0.25 * (len(r) - 1)
            k = max(0.9, min(1.25, target / max(1, natural)))  # gentle: emphasis decides most of the size
            x = 0.0
            for p in r:
                p.size = max(base * MIN_K, min(base * MAX_K, p.size * k))
                p.w, p.h = measure(p.text, p.size)
                p.x, p.y = x, y
                if cfg["stackStyle"] == "AROUND":
                    p.rot = (-1) ** r_i * 2.5
                x += p.w + p.size * 0.25
            y += max(p.h for p in r) * 0.92
        w = max(p.x + p.w for p in pieces)
        for r in rows:  # centre each row
            rw = r[-1].x + r[-1].w
            for p in r:
                p.x += (w - rw) / 2
        return Block(idx, pieces, w, y)
    if mode == "SINGLE":
        w, h = flow(pieces, 1e9, 0.3, line_k)
        return Block(idx, pieces, w, h, rot=rng.uniform(-tilt, tilt) if cfg["lineTiltRandom"] else -tilt)
    if mode == "WORDS_TILTED":
        for p in pieces:
            p.rot = rng.uniform(-tilt, tilt)
    if mode in ("WORDS", "WORDS_TILTED"):  # first word on its own row, the rest under it
        first, rest = pieces[:1], pieces[1:]
        w1, h1 = flow(first, max_w, 0.3, line_k)
        w2, h2 = flow(rest, max_w, 0.3, line_k) if rest else (0, 0)
        w = max(w1, w2)
        for p in first:
            p.x += (w - w1) / 2
        for p in rest:
            p.x += (w - w2) / 2
            p.y += h1
            if mode == "WORDS_TILTED":
                p.y += rng.uniform(-0.12, 0.12) * p.size
        return Block(idx, pieces, w, h1 + h2)
    w, h = flow(pieces, max_w, 0.3, line_k)  # LINES
    return Block(idx, pieces, w, h)


def clash(x, y, w, h, screen_w, screen_h, taken):
    """How much a w*h box at (x, y) covers the boxes in `taken`, or (far worse) the middle box. 0 = a free spot."""
    hit = sum(max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b)) for a, b, c, d in taken)
    cw, ch = screen_w * CENTER[0], screen_h * CENTER[1]
    cx, cy = (screen_w - cw) / 2, (screen_h - ch) / 2
    return hit + 1000 * max(0, min(x + w, cx + cw) - max(x, cx)) * max(0, min(y + h, cy + ch) - max(y, cy))


def place(w, h, screen_w, screen_h, taken, rng, tries=60):
    """Top-left for a w*h box on a free spot: a random one, or if luck doesn't find any, one pushed up against the
    edges of what's in the way (if there is a free spot at all, one of those is). Else the least covered one."""
    mx, my = screen_w * EDGE[0], screen_h * EDGE[1]
    x1, y1 = max(mx, screen_w - mx - w), max(my, screen_h - my - h)
    cost = lambda at: clash(*at, w, h, screen_w, screen_h, taken)
    for _ in range(tries):
        at = (rng.uniform(mx, x1), rng.uniform(my, y1))
        if cost(at) == 0:
            return at
    walls = [*taken, (screen_w * (1 - CENTER[0]) / 2, screen_h * (1 - CENTER[1]) / 2, screen_w * CENTER[0], screen_h * CENTER[1])]
    xs = {mx, x1, *(v for a, _, c, _ in walls for v in (a - w, a + c) if mx <= v <= x1)}
    ys = {my, y1, *(v for _, b, _, d in walls for v in (b - h, b + d) if my <= v <= y1)}
    spots = [(x, y) for x in sorted(xs) for y in sorted(ys)]
    rng.shuffle(spots)
    return min(spots, key=cost)


def screen_plan(mode, screens, mouse):
    """Where lyrics go. screens: each monitor's (x, y, w, h), main one first; mouse: which one the mouse is on.
    -> (areas, views): the areas lines may be placed in, and per monitor how its window shows them, as (scale, dx, dy),
    or None for a monitor without lyrics."""
    if mode == "BOTH_ACROSS":  # each line sits whole on one monitor, so none is cut in half by the gap between them
        return list(screens), [(1.0, -x, -y) for x, y, _, _ in screens]
    if mode == "BOTH_SAME":  # laid out once for the main monitor, scaled to fit the others
        _, _, w, h = screens[0]
        fit = [min(sw / w, sh / h) for _, _, sw, sh in screens]
        return [(0, 0, w, h)], [(k, (sw - w * k) / 2, (sh - h * k) / 2) for k, (_, _, sw, sh) in zip(fit, screens)]
    n = int(mode[8:]) - 1 if re.fullmatch(r"MONITOR_\d+", mode) else mouse
    n = n if 0 <= n < len(screens) else 0  # that monitor is unplugged: use the main one
    x, y, _, _ = screens[n]
    return [screens[n]], [(1.0, -x, -y) if i == n else None for i in range(len(screens))]


# ---------------------------------------------------------------- drawing

def block_center(b):
    if b.free:
        return (sum(p.x + p.w / 2 for p in b.pieces) / len(b.pieces), sum(p.y + p.h / 2 for p in b.pieces) / len(b.pieces))
    return (b.x + b.w / 2, b.y + b.h / 2)


def word_point(b, first):
    """Screen spot of the line's first or last word: where its glow starts or where it ended."""
    p = (min if first else max)(b.pieces, key=lambda p: p.word_i)
    x, y = p.x + p.w / 2, p.y + p.h / 2
    if b.free:
        return (x, y)
    x, y = x - b.w / 2, y - b.h / 2  # pieces are block-local: rotate them the way the block is drawn
    r = math.radians(b.rot)
    return (b.x + b.w / 2 + x * math.cos(r) - y * math.sin(r), b.y + b.h / 2 + x * math.sin(r) + y * math.cos(r))


def trail_point(a, z, u):
    """Point u (0..1) along a gentle curve from a to z (bowed sideways by 15% of the distance)."""
    mx, my = (a[0] + z[0]) / 2, (a[1] + z[1]) / 2
    dx, dy = z[0] - a[0], z[1] - a[1]
    cx, cy = mx - dy * 0.15, my + dx * 0.15
    return ((1 - u) ** 2 * a[0] + 2 * (1 - u) * u * cx + u * u * z[0],
            (1 - u) ** 2 * a[1] + 2 * (1 - u) * u * cy + u * u * z[1])


def draw_trail(painter, a, z, p, rgb):
    """Faint puffs: the head travels a -> z while p goes 0 -> 1, the puffs behind it spread and thin out, and the
    whole trail fades away over the next p 1 -> 2."""
    from PySide6.QtGui import QRadialGradient, QBrush
    from PySide6.QtCore import Qt, QPointF, QRectF
    if p <= 0 or p >= 2:
        return
    head = ease_out(min(1.0, p))
    fade = 1.0 if p <= 1 else 1 - (p - 1)
    painter.save()
    painter.setPen(Qt.NoPen)
    n = 30  # dense enough that the puffs blur into one wisp
    for k in range(n):
        age = k / (n - 1)                 # 0 at the head, 1 at the tail
        u = head - age * 0.45
        if u < 0:
            break
        x, y = trail_point(a, z, u)
        wob = math.sin(k * 1.7 + p * 6) * (4 + 10 * age)  # smoke drifts a little as it ages
        r = 16 + 26 * age + 10 * max(0.0, p - 1)
        al = TRAIL_ALPHA * 0.6 * (1 - age) * fade  # more puffs overlapping, so each is fainter
        g = QRadialGradient(QPointF(x + wob, y - wob * 0.5), r)
        g.setColorAt(0, qcolor(rgb, al))
        g.setColorAt(1, qcolor(rgb, 0))
        painter.setBrush(QBrush(g))
        painter.drawEllipse(QRectF(x + wob - r, y - wob * 0.5 - r, 2 * r, 2 * r))
    if p < 1.15:  # a brighter ember at the head, so the eye has something to follow
        x, y = trail_point(a, z, head)
        e = TRAIL_ALPHA * 2.2 * (1 if p <= 1 else 1 - (p - 1) / 0.15)
        r = 13 + 9 * head  # swells as it arrives at the next glow
        g = QRadialGradient(QPointF(x, y), r)
        g.setColorAt(0, qcolor(mix_rgb(rgb, 0xFFFFFF, 0.35), min(1.0, e)))
        g.setColorAt(0.4, qcolor(rgb, min(1.0, e * 0.5)))
        g.setColorAt(1, qcolor(rgb, 0))
        painter.setBrush(QBrush(g))
        painter.drawEllipse(QRectF(x - r, y - r, 2 * r, 2 * r))
    painter.restore()


class Renderer:
    def __init__(self, width, height):
        from PySide6.QtGui import QFontDatabase
        self.areas = [(0, 0, width, height)]  # where lines may go: one per monitor in use (see screen_plan)
        self.cfg, self.cfg_mtime, self.cfg_checked = load_config(), 0.0, 0.0
        self.families = {}
        for key, stem in FONT_FILES.items():
            ids = [QFontDatabase.addApplicationFont(str(f)) for f in  # where there's no bold file, Qt thickens the plain one
                   (HERE / "fonts" / f"{stem}.ttf", HERE / "fonts" / f"{stem}_bold.ttf") if f.exists()]
            fams = QFontDatabase.applicationFontFamilies(ids[0]) if ids and ids[0] >= 0 else []
            if fams:
                self.families[key] = fams[0]
        for f in ("YuGothB.ttc", "meiryob.ttc"):  # CJK fallback, loaded directly so it's there even without a font db
            if Path("C:/Windows/Fonts", f).exists():
                QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{f}")
        self.fonts, self.paths, self.blocks, self.trails, self.last_center = {}, {}, {}, {}, None
        self.imgs = {}  # letter -> pre-drawn shadow + outline + fill (see letter_image)
        self.pos, self.vis = 0.0, []
        self.avoid = []   # boxes to keep clear besides those: the settings sidebar while it's open
        self.seed = random.random()
        self.recent = []  # (box, song ms) of lines that just left: kept clear for RECENT_S
        self.meter = None  # meter.Meter, when it's running: live loudness of what the speakers play
        self.lines, self.timed, self.rng, self.album = [], set(), random.Random(), None

    def reload_config(self):
        now = time.time()
        if now - self.cfg_checked < 1:
            return
        self.cfg_checked = now
        try:
            m = SETTINGS.stat().st_mtime
        except OSError:
            return
        if m != self.cfg_mtime:
            self.cfg_mtime, self.cfg = m, load_config()
            self.blocks, self.trails, self.recent = {}, {}, []  # re-lay out with the new look...
            self.rng = random.Random(self.seed)                 # ...in about the same spots

    def set_areas(self, areas):
        if areas != self.areas:  # lines on screen are laid out again in their new home
            self.areas = areas
            self.blocks, self.trails, self.last_center, self.recent, self.vis = {}, {}, None, [], []

    def set_lines(self, lines, timed=None):
        """timed: indices of lines with real word times (default all). Other lines show whole, with no word
        highlight, since their word times are only guesses. The set may grow later (audio alignment)."""
        timed = set(range(len(lines))) if timed is None else timed
        self.lines, self.blocks, self.timed, self.trails, self.last_center = lines, {}, timed, {}, None
        self.recent, self.vis = [], []

    def font(self, px):
        from PySide6.QtGui import QFont
        key = (self.cfg["lyricsFont"], bool(self.cfg["boldActiveLyric"]), round(px))
        f = self.fonts.get(key)
        if f is None:
            f = QFont(self.families.get(self.cfg["lyricsFont"], FALLBACK_FONT))
            # the pack fonts are Latin only: Japanese and Chinese fall through to Windows' own fonts
            f.setFamilies([f.family(), "Yu Gothic UI", "Yu Gothic", "Meiryo", "Microsoft YaHei UI", "Malgun Gothic"])
            f.setPixelSize(max(4, round(px)))
            f.setHintingPreference(QFont.PreferNoHinting)  # hinted widths don't shrink evenly, so words would drift
            f.setBold(bool(self.cfg["boldActiveLyric"]) or self.cfg["lyricsFont"] not in self.families)
            f.setLetterSpacing(QFont.AbsoluteSpacing, float(self.cfg["letterSpacing"]) * px / 16)
            self.fonts[key] = f
        return f

    def measure(self, text, px):
        from PySide6.QtGui import QFontMetricsF
        fm = QFontMetricsF(self.font(px))
        return fm.horizontalAdvance(text), fm.height() + self.ruby_h(text, px)

    @staticmethod
    def ruby_h(text, px):
        """Room above a word for its furigana (0 for words without any)."""
        return px * RUBY_K * 1.1 if FURI.get(text) else 0.0

    def letters(self, text, px):
        """[(x, path)] per letter, cached; paths drawn at baseline y = ascent."""
        from PySide6.QtGui import QFontMetricsF, QPainterPath
        from PySide6.QtCore import QPointF
        key = (text, round(px), self.cfg["lyricsFont"], self.cfg["boldActiveLyric"], self.cfg["letterSpacing"])
        out = self.paths.get(key)
        if out is None:
            f = self.font(px)
            fm = QFontMetricsF(f)
            out = []
            for i, ch in enumerate(text):
                path = QPainterPath()
                path.addText(QPointF(0, fm.ascent()), f, ch)
                out.append((fm.horizontalAdvance(text[:i]), fm.horizontalAdvance(ch), path))
            self.paths[key] = out
        return out

    def letter_image(self, path, key, size, text_rgb):
        """(image, top-left) of one letter's drop shadow, outline and fill, drawn once at 2x and then just stamped:
        a cached image is far cheaper to draw every frame than stroking and filling the glyph's path again."""
        from PySide6.QtGui import QImage, QPainter, QPen, QBrush
        from PySide6.QtCore import Qt
        c = self.cfg
        outline = float(c["outlineThickness"]) * size * 0.075
        k = (key, round(size), text_rgb, int(c["lyricsOutlineColorHex"]), round(outline, 1), bool(c["lyricsDropShadow"]))
        hit = self.imgs.get(k)
        if hit:
            return hit
        if len(self.imgs) > 4000:  # album colours and sizes change per song: don't grow forever
            self.imgs.clear()
        pad = outline / 2 + 2
        r = path.boundingRect().adjusted(-pad, -pad, pad + size * 0.05, pad + size * 0.06)
        ss = 2  # supersampled, so it stays crisp when rotated or scaled by the animations
        img = QImage(max(1, math.ceil(r.width() * ss)), max(1, math.ceil(r.height() * ss)), QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        img.setDevicePixelRatio(ss)
        qp = QPainter(img)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.translate(-r.left(), -r.top())
        if c["lyricsDropShadow"]:  # same three layers, in the same order, as the path drawing in draw()
            qp.save()
            qp.translate(size * 0.05, size * 0.06)
            qp.fillPath(path, QBrush(qcolor(0, 0.5)))
            qp.restore()
        if outline > 0.2:
            qp.strokePath(path, QPen(qcolor(int(c["lyricsOutlineColorHex"])), outline, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        qp.fillPath(path, QBrush(qcolor(text_rgb)))
        qp.end()
        self.imgs[k] = (img, r.topLeft())
        return self.imgs[k]

    def shrink(self, b, k):
        for p in b.pieces:
            p.x, p.y, p.size = p.x * k, p.y * k, p.size * k
            p.w, p.h = self.measure(p.text, p.size)
        b.w, b.h = b.w * k, b.h * k

    def block(self, i):
        b = self.blocks.get(i)
        if b is None:
            rng = random.Random(hash((i, self.lines[i][0])))
            used = [(x + w / 2, y + h / 2) for o in self.blocks.values() for x, y, w, h in o.boxes]
            ax, ay, aw, ah = min(self.areas, key=lambda a: (  # the emptiest monitor
                sum(a[0] <= x < a[0] + a[2] and a[1] <= y < a[1] + a[3] for x, y in used), self.rng.random()))
            b = layout_line(i, self.lines[i][2], self.cfg, self.measure, rng, aw)
            side_w = aw * (1 - CENTER[0] - 2 * EDGE[0]) / 2  # room beside the middle box
            fit = min(1.0, ah * (1 - 2 * EDGE[1]) * 0.9 / max(1, b.h), side_w * 0.95 / max(1, b.w))
            if fit < 1 and not b.free:  # too big to sit beside the centre box: shrink the whole block
                self.shrink(b, fit)
            # avoid every line on screen, and for a moment also the spots lines just left (they're still fading)
            now = self.pos  # song time, so pausing or seeking doesn't strand old spots
            self.recent = [(r, t) for r, t in self.recent if 0 <= now - t < RECENT_S * 1000]
            local = lambda boxes: [(x - ax, y - ay, w, h) for x, y, w, h in boxes]  # place() works within one monitor
            shown = local(self.avoid) + local(r for o in self.blocks.values() for r in o.boxes)
            taken = shown + local(r for r, _ in self.recent)
            b.boxes = []
            gap = BASE_PX * 0.5  # breathing room, plus space for the sung word to swell and shake
            if b.free:
                for m in [p for p in b.pieces if not p.under]:
                    own = [m] + [p for p in b.pieces if p.under is m]
                    w, h = (max(p.x + p.w for p in own) + 2 * gap, max(p.y + p.h for p in own) + 2 * gap)
                    x, y = place(w, h, aw, ah, taken, self.rng)
                    taken.append((x, y, w, h))
                    b.boxes.append((ax + x, ay + y, w, h))
                    for p in own:
                        p.x, p.y = ax + x + gap + p.x, ay + y + gap + p.y
            else:
                for step in range(6):  # no room left: up to 5 times 10% smaller, rather than on top of another line
                    if step:
                        self.shrink(b, 0.9)
                    pad = max(b.w, b.h) * abs(math.sin(math.radians(b.rot))) + gap  # room for tilt and float
                    size = b.w + 2 * pad, b.h + 2 * pad
                    b.x, b.y = place(*size, aw, ah, taken, self.rng)
                    if not clash(b.x, b.y, *size, aw, ah, taken):
                        break
                else:  # still none: a spot that was just left is better than a line still on screen
                    b.x, b.y = place(*size, aw, ah, shown, self.rng)
                b.x, b.y = ax + b.x, ay + b.y
                b.boxes.append((b.x, b.y, b.w + 2 * pad, b.h + 2 * pad))
                b.x += pad
                b.y += pad
            src = next((word_point(self.blocks[n], False) for n in sorted(self.blocks, reverse=True) if n < i),
                       self.last_center)
            if src is not None:  # smoke from the last glow to where the next one will light up
                # the orb lands exactly as the first word's glow lights up (song time), however early the line appeared
                self.trails[i] = (src, word_point(b, True), self.lines[i][2][0][0] - HL_LEAD_MS - TRAIL_MS)
            self.blocks[i] = b
        return b

    def fill_color(self, x, line_i, now_s):
        c = self.cfg
        mode = c["colorMode"]
        left = min(a[0] for a in self.areas)
        x = (x - left) / max(1, max(a[0] + a[2] for a in self.areas) - left)  # 0..1 across every monitor in use
        if mode == "GRADIENT":
            k = clamp01(x)
            a, b = int(c["lyricsColorHex"]), int(c["secondColorHex"])
            mix = [round(((a >> s) & 255) * (1 - k) + ((b >> s) & 255) * k) for s in (16, 8, 0)]
            return (mix[0] << 16) | (mix[1] << 8) | mix[2]
        if mode in ("RAINBOW_FLOW", "RAINBOW_LINES"):
            hue = (x + now_s * 0.15 * float(c["colorFlowSpeed"])) % 1 if mode == "RAINBOW_FLOW" \
                else (line_i * 0.13) % 1
            r, g, b = colorsys.hsv_to_rgb(hue, 0.6, 1)
            return (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)
        return int(c["lyricsColorHex"])

    def draw(self, painter, pos):
        self.prepare(pos)
        self.paint(painter)
        return bool(self.vis)

    def prepare(self, pos):
        """Moves to song time pos: lays out lines coming on screen, drops the ones that left. paint() then draws it."""
        out_ms = OUT_MS * float(self.cfg["disappearLength"]) + 30 * 12  # room for staggered exits
        vis = visible(self.lines, pos, out_ms)
        self.pos = pos
        for i in [i for i in self.blocks if i not in vis]:
            gone = self.blocks.pop(i)
            self.last_center = word_point(gone, False)  # the trail to the next line starts here
            self.recent += [(r, pos) for r in gone.boxes]
        for i in vis:
            self.block(i)
        for i, (a, z, t0) in list(self.trails.items()):
            if pos - t0 > TRAIL_MS * 2:
                del self.trails[i]
        self.vis = vis
        return vis

    def dirty_rects(self):
        """What the current frame can draw into (generous: animations, glow and swelling reach past a line's box),
        as [(left, top, right, bottom)]."""
        rects = []
        for i in self.vis:
            b = self.blocks.get(i)
            if b is None or not b.pieces:
                continue
            m = 3 * max(p.size for p in b.pieces) + 0.35 * max(p.w for p in b.pieces) + 20
            rects += [(x - m, y - m, x + w + m, y + h + m) for x, y, w, h in b.boxes]
        for a, z, _ in self.trails.values():
            m = 0.1 * math.hypot(z[0] - a[0], z[1] - a[1]) + 90  # puff size + wobble + the curve's bow
            rects.append((min(a[0], z[0]) - m, min(a[1], z[1]) - m, max(a[0], z[0]) + m, max(a[1], z[1]) + m))
        return rects

    def paint(self, painter):
        from PySide6.QtGui import QPen, QBrush, QPainter
        from PySide6.QtCore import Qt, QRectF
        c, now_s, pos, vis = self.cfg, time.time(), self.pos, self.vis
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        base_opacity = painter.opacity()
        glow = {"SOFT": ((0.22, 0.10), (0.12, 0.16)), "STRONG": ((0.42, 0.08), (0.26, 0.13), (0.13, 0.22))}.get(c["glowMode"], ())
        album = self.album if c["colorMode"] == "ALBUM" else None
        for i, (a, z, t0) in list(self.trails.items()):
            draw_trail(painter, a, z, (pos - t0) / TRAIL_MS, album[1] if album else self.fill_color(z[0], i, now_s))
        for i in vis:
            b = self.block(i)
            leaving = pos - leave_ms(self.lines, i)
            n_words = len(b.pieces)
            if float(c["lyricsBgAlpha"]) > 0 and not b.free:
                painter.save()
                painter.translate(b.x + b.w / 2, b.y + b.h / 2)
                painter.rotate(b.rot)
                painter.setPen(Qt.NoPen)
                painter.setBrush(qcolor(0, float(c["lyricsBgAlpha"]) * clamp01(1 - max(0, leaving) / OUT_MS)))
                painter.drawRoundedRect(QRectF(-b.w / 2 - 16, -b.h / 2 - 10, b.w + 32, b.h + 20), 14, 14)
                painter.restore()
            line_start, line_end, words = self.lines[i]
            el = pos - line_start + lead_ms(self.lines[i][2])  # the whole line comes in together, before it's sung
            album = self.album if c["colorMode"] == "ALBUM" else None
            if i in self.timed:
                self.draw_glow(painter, b, words, line_end, pos + HL_LEAD_MS, el, leaving,
                               album[1] if album else self.fill_color(b.x, i, now_s))
            for p in b.pieces:
                ws = words[p.word_i][0]  # this word is "current" from its start to the next word's start
                we = words[p.word_i + 1][0] if p.word_i + 1 < len(words) else max(line_end, ws + 400)
                hp = pos + HL_LEAD_MS
                h = min(clamp01((hp - ws) / HL_MS), clamp01((we - hp) / HL_MS)) if i in self.timed else 0.0
                ix, iy, iscale, irot = idle_fx(c["idleAnimation"], now_s, p.word_i, p.size,
                                              float(c["idleSpeed"]), float(c["idleStrength"]))
                letters = self.letters(p.text, p.size)
                fill = album[1] if album else self.fill_color((b.x if not b.free else 0) + p.x, i, now_s)
                glow_rgb = fill if album or c["glowColor"] in ("MATCH", "STANDARD") else 0xFFFFFF \
                    if c["glowColor"] == "WHITE" else 0x000000 if c["glowColor"] == "BLACK" else int(c["glowColorHex"])
                text_rgb = album[0] if album else DIM_RGB
                outline = float(c["outlineThickness"]) * p.size * 0.075
                painter.save()
                if b.free:
                    painter.translate(p.x + p.w / 2, p.y + p.h / 2)
                else:
                    painter.translate(b.x + b.w / 2, b.y + b.h / 2)
                    painter.rotate(b.rot)
                    painter.translate(p.x - b.w / 2 + p.w / 2, p.y - b.h / 2 + p.h / 2)
                lv, hit = self.voice()
                lv, hit = lv * h, hit * h  # only the word being sung reacts
                sh = hit * p.size * 0.035  # shake: a short tremble, gone in a moment
                painter.translate(ix + sh * math.sin(now_s * 31 + p.word_i), iy + sh * math.cos(now_s * 27 + p.word_i))
                painter.rotate(p.rot + irot + hit * 2.5 * math.sin(now_s * 35 + p.word_i))
                sw = iscale * (1 + 0.1 * h + 0.08 * lv + 0.05 * hit)  # swells with the singing
                painter.scale(sw, sw)
                rh = self.ruby_h(p.text, p.size)
                ruby = {}
                for i0, i1, reading in FURI.get(p.text, ()):
                    ruby.setdefault(i0, []).append((i0, i1, reading))
                # a backing vocal that comes long after its line started waits until it's nearly its turn
                p_el = min(el, pos - ws + CJK_LEAD_MS) if p.aside else el
                for li, (lx, lw, path) in enumerate(letters):
                    ax, ay, a_s, a_a = appear_fx(c["appearAnimation"], p_el, li, len(letters), p.word_i, p.size,
                                                 float(c["appearLength"]))
                    dx, dy, d_s, d_a = disappear_fx(c["disappearAnimation"], leaving, li, len(letters), p.word_i,
                                                    n_words, p.size, float(c["disappearLength"]))
                    alpha = a_a * d_a * (0.72 if p.aside else 1.0)
                    if alpha <= 0.01:
                        continue
                    s = a_s * d_s
                    if h <= 0 and li not in ruby:  # not being sung: stamp the cached letter (same look, far cheaper)
                        img, tl = self.letter_image(path, (p.text[li], round(p.size), c["lyricsFont"], c["boldActiveLyric"],
                                                           c["letterSpacing"]), p.size, text_rgb)
                        painter.save()
                        painter.translate(lx + lw / 2 - p.w / 2 + ax + dx, ay + dy)
                        painter.scale(s, s)
                        painter.translate(-lw / 2, -p.h / 2 + rh)
                        painter.setOpacity(base_opacity * alpha)
                        painter.drawImage(tl, img)
                        painter.restore()
                        continue
                    painter.save()
                    # letter centre, relative to the word centre, then its own animation
                    painter.translate(lx + lw / 2 - p.w / 2 + ax + dx, ay + dy)
                    painter.scale(s, s)
                    painter.translate(-lw / 2, -p.h / 2 + rh)
                    for i0, i1, reading in ruby.get(li, ()):  # furigana, riding on its kanji's first letter
                        rp = self.letters(reading, p.size * RUBY_K)
                        rw = rp[-1][0] + rp[-1][1]
                        span = letters[i1 - 1][0] + letters[i1 - 1][1] - lx
                        painter.save()
                        painter.translate(span / 2 - rw / 2, -rh * 0.95)
                        for rx_, _, rpath in rp:
                            painter.save()
                            painter.translate(rx_, 0)
                            if outline > 0.2:
                                painter.strokePath(rpath, QPen(qcolor(int(c["lyricsOutlineColorHex"]), alpha),
                                                               outline * 0.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                            painter.fillPath(rpath, QBrush(qcolor(mix_rgb(text_rgb, 0xFFFFFF, 0.6 * h), alpha)))
                            painter.restore()
                        painter.restore()
                    if c["lyricsDropShadow"]:
                        painter.save()
                        painter.translate(p.size * 0.05, p.size * 0.06)
                        painter.fillPath(path, QBrush(qcolor(0, 0.5 * alpha)))
                        painter.restore()
                    if outline > 0.2:
                        painter.strokePath(path, QPen(qcolor(int(c["lyricsOutlineColorHex"]), alpha), outline,
                                                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    if h > 0:
                        for width_k, a in glow:
                            painter.strokePath(path, QPen(qcolor(glow_rgb, a * alpha * h), p.size * width_k,
                                                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    painter.fillPath(path, QBrush(qcolor(mix_rgb(text_rgb, 0xFFFFFF, 0.6 * h), alpha)))
                    painter.restore()
                painter.restore()

    def voice(self):
        m = self.meter
        if not m:
            return 0.0, 0.0
        # shake only as hard as the singing is actually loud: belted lines shake, soft ones barely move
        return m.level * m.loud * VOICE_FX, m.hit * m.loud ** 2 * VOICE_FX

    def draw_glow(self, painter, b, words, line_end, pos, el, leaving, rgb):
        """Soft bright light behind the word being sung, sliding from word to word."""
        from PySide6.QtGui import QRadialGradient, QBrush
        from PySide6.QtCore import Qt, QRectF, QPointF
        c = self.cfg
        k = max((n for n, (t, _) in enumerate(words) if t <= pos), default=-1)
        if k < 0:
            return
        ends = [words[n + 1][0] if n + 1 < len(words) else max(line_end, words[n][0] + 400) for n in range(len(words))]
        fade = min(clamp01((pos - words[0][0]) / SLIDE_MS), clamp01((ends[-1] + 150 - pos) / 300))
        fade *= appear_fx(c["appearAnimation"], el, 0, 1, 0, 40, float(c["appearLength"]))[3]
        fade *= disappear_fx(c["disappearAnimation"], leaving, 0, 1, 0, 1, 40, float(c["disappearLength"]))[3]
        if fade <= 0.01:
            return
        by_word = {p.word_i: p for p in b.pieces}
        cur, prev = by_word.get(k), by_word.get(k - 1, by_word.get(k))
        if cur is None:
            return
        t = ease_out(clamp01((pos - words[k][0]) / SLIDE_MS))
        lerp = lambda a, z: a + (z - a) * t
        cx, cy = lerp(prev.x + prev.w / 2, cur.x + cur.w / 2), lerp(prev.y + prev.h / 2, cur.y + cur.h / 2)
        rx, ry = lerp(prev.w / 2 + prev.size * 0.8, cur.w / 2 + cur.size * 0.8), lerp(prev.h * 0.75, cur.h * 0.75)
        painter.save()
        if not b.free:
            painter.translate(b.x + b.w / 2, b.y + b.h / 2)
            painter.rotate(b.rot)
            painter.translate(-b.w / 2, -b.h / 2)
        lv, hit = self.voice()
        flare = 1 + 0.3 * lv + 0.35 * hit  # the glow breathes with the voice and flares on accents
        painter.translate(cx, cy)
        painter.scale(rx * flare, ry * flare)
        g = QRadialGradient(QPointF(0, 0), 1.0)
        g.setColorAt(0.0, qcolor(rgb, min(1.0, (0.75 + 0.25 * lv + 0.2 * hit)) * fade))
        g.setColorAt(0.45, qcolor(rgb, min(1.0, 0.4 + 0.15 * lv + 0.2 * hit) * fade))
        g.setColorAt(1.0, qcolor(rgb, 0.0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(g))
        painter.drawEllipse(QRectF(-1, -1, 2, 2))
        painter.restore()


# ---------------------------------------------------------------- now playing + window

async def read_stream(ref):
    from winrt.windows.storage.streams import DataReader
    stream = await ref.open_read_async()
    reader = DataReader(stream)
    await reader.load_async(stream.size)
    buf = bytearray(stream.size)
    reader.read_bytes(buf)
    return bytes(buf)


class NowPlaying:
    """Polls Windows' media session in a background thread."""

    def __init__(self):
        self.key, self.duration, self.pos, self.stamp, self.playing = None, 0, 0.0, 0.0, False
        self.art = (None, None)  # (key, cover image bytes)
        threading.Thread(target=lambda: asyncio.run(self.loop()), daemon=True).start()

    async def loop(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
        mgr = await M.request_async()
        while True:
            try:
                s = mgr.get_current_session()
                if s:
                    p = await s.try_get_media_properties_async()
                    t = s.get_timeline_properties()
                    # Spotify only re-stamps position on play/seek; now_ms carries it forward from the stamp
                    self.key, self.duration = (p.artist, p.title), t.end_time.total_seconds() * 1000
                    self.pos, self.stamp = t.position.total_seconds() * 1000, t.last_updated_time.timestamp()
                    self.playing = s.get_playback_info().playback_status == 4
                    if self.art[0] != self.key and p.thumbnail:
                        self.art = (self.key, await read_stream(p.thumbnail))
                else:
                    self.key = None
            except Exception as e:
                print("[media]", e, flush=True)
            await asyncio.sleep(0.25)

    def now_ms(self):
        return self.pos + ((time.time() - self.stamp) * 1000 if self.playing else 0)


def run():
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtGui import QPainter, QPainterPath, QColor, QCursor
    from PySide6.QtCore import Qt, QTimer, QRectF, QRect
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    import signal, align, meter, tray

    if sys.platform != "win32":
        sys.exit("Show Your Lyrics reads what's playing from Windows, so it only runs on Windows 10 and 11.")
    if sys.stdout is None:  # started windowless (pythonw): keep the log in a file instead
        sys.stdout = sys.stderr = open(DATA / "overlay.log", "w", encoding="utf-8", buffering=1)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # closing Settings mustn't quit; the tray's Quit does
    other = QLocalSocket()
    other.connectToServer("lyric-overlay")  # the name before 1.3.0, so an old copy and a new one don't run together
    if other.waitForConnected(300):  # already running: open its Settings instead of starting a second one
        other.write(b"settings")
        other.waitForBytesWritten(300)
        return
    QLocalServer.removeServer("lyric-overlay")
    server = QLocalServer()
    server.listen("lyric-overlay")
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C in the console quits
    geo = app.primaryScreen().geometry()
    first_run = not SETTINGS.exists()
    renderer, np = Renderer(geo.width(), geo.height()), NowPlaying()
    renderer.meter = meter.Meter()
    renderer.meter.start()
    lyrics, timed, state = {}, {}, {"key": None, "vis": 0.0, "on": True, "zones": False}
    sample, no_lines = parse_yrc(SAMPLE), []

    def load(key, duration):
        try:
            lines, how = fetch_lyrics(key[0], key[1], duration)
        except Exception as e:
            print(f"[lyrics] {key[0]} - {key[1]}: lookup failed: {e}", flush=True)
            time.sleep(30)  # offline, probably: forget it was looked up, so it's tried again
            lyrics.pop(key, None)
            return
        lines = join_asides(lines)
        timed[key] = set(range(len(lines))) if how.startswith("word") else set()
        lyrics[key] = lines
        print(f"[lyrics] {key[0]} - {key[1]}: {how}", flush=True)
        if lines and not timed[key] and renderer.cfg["learnWords"] and align.available():
            def on_line(i, words, lines=lines, done=timed[key]):
                lines[i] = (lines[i][0], lines[i][1], words)
                done.add(i)
            seen = [time.time()]

            def still_wanted():  # Spotify flickers the old title while switching tracks: only quit once it's
                if np.key == key:  # been a different song for a good while
                    seen[0] = time.time()
                return time.time() - seen[0] < 15
            align.Learner(key, duration, lines, lambda: np.now_ms() if np.playing and np.key == key else None,
                          renderer.meter, on_line, still_wanted).start()

    class Overlay(QWidget):
        def paintEvent(self, _):
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.transparent)  # wipe last frame completely
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            if not self.view:  # no lyrics on this monitor right now
                p.end()
                return
            if state["zones"]:  # Settings is open: show where lyrics may not go
                W, H = self.width(), self.height()
                dead = QPainterPath()
                dead.addRect(QRectF(0, 0, W, H))
                free = QPainterPath()
                free.addRect(QRectF(W * EDGE[0], H * EDGE[1], W * (1 - 2 * EDGE[0]), H * (1 - 2 * EDGE[1])))
                dead = dead.subtracted(free)
                dead.addRect(QRectF(W * (1 - CENTER[0]) / 2, H * (1 - CENTER[1]) / 2, W * CENTER[0], H * CENTER[1]))
                p.fillPath(dead, QColor(255, 40, 60, 55))
            p.setOpacity(state["vis"])
            if state["vis"] > 0:
                scale, dx, dy = self.view
                p.translate(dx, dy)
                p.scale(scale, scale)
                renderer.paint(p)  # at the song time tick() prepared, so the frame matches its dirty rect
            p.end()

    windows, mouse = [], {"on": 0, "at": 0, "since": 0.0}

    def follow_screens():
        """One window per monitor (they can differ in scaling, which one big window can't), showing what "monitor"
        in the settings asks for."""
        screens = app.screens()
        geos = [s.geometry().getRect() for s in screens]
        if [w.geo for w in windows] != geos:  # first run, or a monitor was plugged in, unplugged or moved
            for w in windows:
                w.close()
                w.deleteLater()
            windows.clear()
            for s, geo in zip(screens, geos):
                w = Overlay()
                w.geo, w.view, w.last = geo, None, QRect()
                w.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput)
                w.setAttribute(Qt.WA_TranslucentBackground)
                w.setAttribute(Qt.WA_ShowWithoutActivating)
                w.setScreen(s)
                w.setGeometry(s.geometry())
                w.show()
                windows.append(w)
        at = app.screenAt(QCursor.pos())
        at = screens.index(at) if at in screens else mouse["at"]
        if at != mouse["at"]:
            mouse["at"], mouse["since"] = at, time.time()
        elif time.time() - mouse["since"] > 0.25:  # it has settled there, not just brushed past the edge
            mouse["on"] = at
        areas, views = screen_plan(renderer.cfg["monitor"], geos, mouse["on"])
        renderer.set_areas(areas)
        for w, view in zip(windows, views):
            w.view = view

    def tick():
        renderer.reload_config()
        key, vis = np.key, state["vis"]
        demo = settings.open_ and not (np.playing and lyrics.get(key))  # settings need something to show on
        shown = (np.playing or demo) and state["on"]  # paused or switched off in the tray: gone in 0.25 s
        state["vis"] = min(1.0, vis + 16 / 150) if shown else max(0.0, vis - 16 / 250)
        if np.art[0] == key and state.get("art") is not np.art:
            state["art"] = np.art
            renderer.album = album_colors(np.art[1])
            print("[cover] colours", [f"#{v:06x}" for v in renderer.album] if renderer.album else "none (grey cover)", flush=True)
        if key and key[1] and key not in lyrics:
            lyrics[key] = None
            threading.Thread(target=load, args=(key, np.duration), daemon=True).start()
        lines = sample if demo else lyrics.get(key) or no_lines
        if key != state["key"] or lines is not renderer.lines:
            state["key"] = key
            renderer.set_lines(lines, None if demo else timed.get(key, set()))
        follow_screens()
        avoid = [settings.home()] if settings.open_ else []
        if avoid != renderer.avoid:  # the sidebar opened or closed: lines move out from under it
            renderer.avoid = avoid
            renderer.blocks.clear()
        if state["vis"] > 0:
            pos = 23500 + time.time() * 1000 % 18500 if demo else np.now_ms()
            renderer.prepare(pos - float(renderer.cfg["timeOffsetMs"]))  # positive: later
        # repaint only where lyrics are now plus where they were last frame (to wipe it): a full-screen
        # see-through window costs a lot to repaint, and most of it is empty
        rects = renderer.dirty_rects() if state["vis"] > 0 else []
        for w in windows:
            now = QRect()
            if w.view and state["zones"]:
                now = w.rect()
            elif w.view:
                k, dx, dy = w.view
                for x0, y0, x1, y1 in rects:
                    now = now.united(QRectF(x0 * k + dx, y0 * k + dy, (x1 - x0) * k, (y1 - y0) * k).toAlignedRect() & w.rect())
            area, w.last = now.united(w.last), now
            if not area.isEmpty():
                w.update(area)

    def changed():
        renderer.cfg_checked = 0  # re-read settings.json on the next frame, not up to a second later

    def song():
        """(title, artist, cover, status) for the sidebar."""
        key = np.key
        if not key or not key[1]:
            return "", "", None, "Showing a sample song"
        lines, done = lyrics.get(key), len(timed.get(key, ()))
        status = "Looking for lyrics" if lines is None else "No lyrics found" if not lines else \
            "Synced word by word" if done >= len(lines) else f"Learning words, {done} of {len(lines)} lines" \
            if renderer.cfg["learnWords"] and align.available() else "Synced line by line"
        if renderer.lines is sample:
            status = f"{'Paused' if lines else status}, showing a sample"
        return key[1], key[0], np.art[1] if np.art[0] == key else None, status
    settings = tray.Settings(load_config, save_config, DEFAULTS, changed, lambda v: state.update(zones=v),
                             lambda v: state.update(on=v), song, align.available(), renderer.families)
    icon = tray.make_tray(app, settings)
    if first_run:  # otherwise nothing shows that it started until a song plays
        save_config(renderer.cfg)
        settings.bring_up()
    server.newConnection.connect(lambda: (server.nextPendingConnection(), settings.bring_up()))
    timer = QTimer(interval=16, timeout=tick)
    timer.setTimerType(Qt.PreciseTimer)  # Windows' coarse timers tick every 15.6 ms, so 16 ms often became ~31
    timer.start()
    print("overlay running; tray icon > Quit to stop", flush=True)
    app.exec()


# ---------------------------------------------------------------- checks

SAMPLE = ("[0,1000](0,1000,0)作词 : Someone\n"
          "[24670,3330](24670,330,0)Past (25000,270,0)all (25270,180,0)the (25450,690,0)lights (26140,150,0)we "
          "(26290,270,0)drove (26560,1440,0)together\n"
          "[31090,2970](31090,300,0)Past (31390,300,0)all (31690,150,0)the (31840,690,0)signs (32530,150,0)we "
          "(32680,300,0)never (32980,1080,0)read\n"
          "[37690,4000](37690,330,0)And (38020,360,0)somehow (38380,450,0)we're (38830,3000,0)home")


def selftest():
    global SETTINGS
    import os
    SETTINGS = DATA / "no-such-settings.json"  # the defaults, whatever yours are
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.instance() or QGuiApplication(sys.argv)
    lines = parse_yrc(SAMPLE)
    assert [len(l[2]) for l in lines] == [7, 7, 4] and lines[0][2][1] == (25000, "all"), lines
    assert leave_ms(lines, 0) == 29200 and leave_ms(lines, 1) == 35260, (leave_ms(lines, 0), leave_ms(lines, 1))
    assert visible(lines, 24000, 400) == [] and visible(lines, 24100, 400) == [0], "line shows LINE_LEAD_MS early"
    assert visible(lines, 30500, 400) == [1]
    assert visible(lines, 30200, 400) == [] and mix_rgb(0x000000, 0xFF8000, 1) == 0xFF8000
    assert visible(lines, 29400, 400) == [0] and visible(lines, 29700, 400) == [], "line 0 must be gone after its exit"
    assert visible(lines, 31200, 400) == [1]
    assert parse_lrc("[00:10.00]a b c d\n[00:14.00]e")[0][2][1] == (10800, "b")
    # animations start hidden-ish, end fully shown, and exits end invisible
    for kind in ("POP", "FADE", "DROP", "RISE", "WORDS", "WAVE", "WAVE_DOWN", "TYPEWRITER", "NONE"):
        assert appear_fx(kind, 5000, 2, 5, 0, 50, 1)[3] == 1, kind
        assert abs(appear_fx(kind, 5000, 2, 5, 0, 50, 1)[2] - 1) < 1e-6, kind
    for kind in ("FADE", "DROP", "RISE", "POP", "WORDS", "WAVE", "WAVE_DOWN", "TYPEWRITER", "DRIFT", "NONE"):
        assert disappear_fx(kind, -1, 0, 5, 0, 3, 50, 1)[3] == 1, kind
        assert disappear_fx(kind, 5000, 0, 5, 0, 3, 50, 1)[3] == 0, kind
    # (backing vocals) are small, keep their timing, and hang below the main words
    assert asides([(0, "I"), (1, "(oh"), (2, "no)"), (3, "go")]) == [False, True, True, False]
    assert [w for _, w in parse_yrc("[0,900](0,300,0)go (300,300,0)(go (600,300,0)go)")[0][2]] == ["go", "(go", "go)"]
    pl = parse_lrc("[00:10.00]Hold me (hold me) tight")
    bk = layout_line(0, pl[0][2], dict(load_config(), layoutMode="LINES"), lambda t, px: (len(t) * px * 0.5, px),
                     random.Random(1))
    main = [p for p in bk.pieces if not p.aside]
    side = [p for p in bk.pieces if p.aside]
    assert [p.text for p in side] == ["hold", "me"] and [p.word_i for p in side] == [2, 3], [(p.text, p.word_i) for p in side]
    assert all(s.size <= m.size * 0.6 and s.y > m.y for s in side for m in main), "smaller and below"
    # what lyrics sites do to them: no spaces, stray commas, brackets that close on the next line or never opened
    row = lambda t, text: (t, t + 800, [(t + k * 100, w) for k, w in enumerate(text.split())])
    words_of = lambda ls: [" ".join(w for _, w in ws) for *_, ws in ls]
    assert words_of(tidy([row(0, "hold me(hold me),tight"), row(1000, "go ( go )"), row(2000, "one (two"), row(3000, "three) four"),
                          row(4000, "stay) here")])) == ["hold me (hold me), tight", "go (go)", "one (two", "(three) four", "stay here"]
    # title, section names and credits aren't lyrics, but a line with a colon can be
    assert words_of(tidy([row(0, "My Song (Live) - Someone"), row(1000, "[Chorus: Someone]"), row(2000, "And then: nothing"),
                          row(3000, "Bass Guitar : A"), row(4000, "Drums: B")], "My Song")) == ["And then: nothing"]
    # a copy without brackets gets them from one that has them, but only round the same words in the same place
    bare = [row(0, "keep the light on for me for me"), row(1000, "for me I would wait"), row(2000, "all day all day")]
    full = [row(0, "Keep the light on for me (for me)"), row(1000, "For me I would wait"), row(2000, "All day"), row(2500, "(All day)")]
    assert words_of(borrow_asides(bare, full)) == ["keep the light on for me (for me)", "for me I would wait", "all day (all day)"]
    assert borrow_asides(bare, [row(0, "something else (for me)")]) == bare
    # on a line of their own they join the line before, unless that one is long gone
    ln = [(0, 900, [(0, "go")]), (1000, 1500, [(1000, "(go"), (1200, "on)")]), (2000, 2500, [(2000, "stay")]),
          (9000, 9500, [(9000, "(stay)")])]
    assert join_asides(ln) == [(0, 1500, [(0, "go"), (1000, "(go"), (1200, "on)")]), ln[2], ln[3]]
    # scatter keeps them next to the word they follow
    r = Renderer(1920, 1080)
    r.cfg = dict(load_config(), layoutMode="SCATTER")
    r.set_lines([(0, 2000, [(0, "Hold"), (300, "(hold"), (600, "on)"), (900, "tight")])])
    hold, *side, _ = r.block(0).pieces
    assert [p.text for p in side] == ["hold", "on"] and len(r.block(0).boxes) == 2
    assert all(0 < p.x - hold.x < hold.w + 8 * p.size and 0 < p.y - hold.y < 2 * hold.h for p in side)
    # every layout fits its block and doesn't stack words on each other
    r = Renderer(1920, 1080)
    for mode in ("LINES", "WORDS", "WORDS_TILTED", "SINGLE", "STACK", "SCATTER"):
        r.cfg = dict(load_config(), layoutMode=mode, lyricsFontScale=1.0)  # small enough not to be shrunk to fit
        r.set_lines(lines)
        b = r.block(0)
        if mode == "STACK":
            base = BASE_PX * float(r.cfg["lyricsFontScale"])
            assert all(base * MIN_K - 0.01 <= p.size <= base * MAX_K + 0.01 for p in b.pieces), [p.size for p in b.pieces]
            sz = {p.text.lower(): p.size for p in b.pieces}
            assert sz.get("the", 0) < sz.get("together", 1e9), sz  # stopword smaller than the held long word
        if not b.free:
            assert b.w <= 1920 * (1 - CENTER[0] - 2 * EDGE[0]) / 2 and b.h <= 1080 * (1 - 2 * EDGE[1]), (mode, b.w, b.h)
        for p in b.pieces:
            assert p.w > 0 and p.h > 0, (mode, p.text)
            if not b.free:
                assert -1 <= p.x and p.x + p.w <= b.w * 1.02 + 1 and -1 <= p.y <= b.h, (mode, p.text, p.x, p.y, b.w, b.h)
            else:
                mx, my = 1920 * EDGE[0], 1080 * EDGE[1]
                assert mx - 1 <= p.x <= 1920 - mx and my - 1 <= p.y <= 1080 - my, (mode, p.text)
    rng, taken = random.Random(1), []
    cx, cy, cw, ch = 1920 * (1 - CENTER[0]) / 2, 1080 * (1 - CENTER[1]) / 2, 1920 * CENTER[0], 1080 * CENTER[1]
    for _ in range(6):
        x, y = place(300, 120, 1920, 1080, taken, rng)
        assert x + 300 <= cx or cx + cw <= x or y + 120 <= cy or cy + ch <= y, "in the centre"
        assert 1920 * EDGE[0] <= x <= 1920 * (1 - EDGE[0]) - 300 and 1080 * EDGE[1] <= y <= 1080 * (1 - EDGE[1]) - 120, "in the edge band"
        assert all(x + 300 <= a or a + c <= x or y + 120 <= b or b + d <= y for a, b, c, d in taken), "overlap"
        taken.append((x, y, 300, 120))
    # one free slot among four, too snug for random tries to hit: it must still be found
    hw, hh = (cx - 1920 * EDGE[0]), 1080 * (1 - 2 * EDGE[1]) / 2
    slots = [(x, y, hw, hh) for x in (1920 * EDGE[0], cx + cw) for y in (1080 * EDGE[1], 540)]
    for free in slots:
        at = place(hw - 1, hh - 1, 1920, 1080, [q for q in slots if q != free], random.Random(3))
        assert clash(*at, hw - 1, hh - 1, 1920, 1080, [q for q in slots if q != free]) < 1e-6, (free, at)
    # monitors: a small main one and a bigger one to its right
    two = [(0, 0, 1707, 960), (2560, 174, 1920, 1080)]
    assert screen_plan("FOLLOW_MOUSE", two, 1) == ([two[1]], [None, (1.0, -2560, -174)])
    assert screen_plan("MONITOR_1", two, 1) == screen_plan("MONITOR_9", two, 1) == ([two[0]], [(1.0, 0, 0), None])
    same, views = screen_plan("BOTH_SAME", two, 1)
    assert same == [(0, 0, 1707, 960)] and views[0] == (1, 0, 0) and abs(views[1][0] - 1920 / 1707) < 1e-3, views
    r.cfg = dict(load_config(), layoutMode="STACK")
    for areas in ([two[1]], two):
        r.set_areas(areas)
        r.set_lines([(k * 1000, k * 1000 + 900, [(k * 1000, "never"), (k * 1000 + 300, "together")]) for k in range(20)])
        homes = set()
        for k in range(20):
            r.prepare(k * 1000)
            x, y, w, h = r.blocks[k].boxes[0]
            homes.add(next(n for n, a in enumerate(areas) if a[0] <= x and x + w <= a[0] + a[2] and a[1] <= y and y + h <= a[1] + a[3]))
        assert len(homes) == len(areas), "a line is off its monitor, or one monitor never got any"
    r.set_areas([(0, 0, 1920, 1080)])
    # cover colours: a mostly-blue cover with some red gives a light blue text and a vivid red glow
    from PySide6.QtGui import QImage, QColor, QPainter as QP
    from PySide6.QtCore import QBuffer, QByteArray
    img = QImage(60, 60, QImage.Format_RGB32)
    img.fill(QColor(30, 60, 200))
    qp = QP(img)
    qp.fillRect(0, 0, 60, 15, QColor(220, 30, 30))
    qp.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "PNG")
    text_rgb, glow_rgb = album_colors(bytes(ba))
    assert (text_rgb & 0xFF) == 255 and (text_rgb >> 16) > 120, hex(text_rgb)   # light, bluish
    assert (glow_rgb >> 16) == 255 and (glow_rgb & 0xFF) < 90, hex(glow_rgb)    # vivid red
    grey = QImage(20, 20, QImage.Format_RGB32)
    grey.fill(QColor(120, 120, 120))
    ba2 = QByteArray()
    b2 = QBuffer(ba2)
    b2.open(QBuffer.WriteOnly)
    grey.save(b2, "PNG")
    assert album_colors(bytes(ba2)) is None and album_colors(b"") is None
    r.album = (text_rgb, glow_rgb)
    r.cfg = dict(load_config(), layoutMode="STACK")
    r.set_lines(lines)
    from PySide6.QtGui import QImage as QI
    canvas = QI(1920, 1080, QI.Format_ARGB32)
    canvas.fill(0)
    qp = QP(canvas)
    assert r.draw(qp, 25100) and r.draw(qp, 31500)  # glow + album path draws without errors
    qp.end()
    r2 = Renderer(1920, 1080)
    r2.set_lines(lines, set())
    assert r2.timed == set()
    r2.set_lines(lines)
    assert r2.timed == {0, 1, 2}
    assert join_tokens([(0, "sum"), (100, "mer "), (300, "rain")]) == [(0, "summer"), (300, "rain")]
    krc = parse_krc("[13089,3705]<0,189,0>'Til <189,248,0>I <437,483,0>rot\n[3955,42]<0,14,0>Produced <14,14,0>by：<28,14,0>X")
    assert krc == [(13089, 16794, [(13089, "'Til"), (13278, "I"), (13526, "rot")])], krc
    w = lambda *ws: [{"text": t, "start": a, "end": a + 100} for t, a in ws]
    assert parse_mux([{"text": "To all", "start": 1000, "end": 2000, "words": w(("To ", 1000), ("all", 1300))}, {"text": ""}]) == \
        ([(1000, 2000, [(1000, "To"), (1300, "all")])], True)
    assert parse_mux([{"text": "a b", "start": 61500, "end": 9}, {"text": "c", "start": 63500}])[0][0] == (61500, 63500, [(61500, "a"), (62300, "b")])
    assert parse_mux([{"text": "no times"}]) == ([], False) and parse_mux(None) == ([], False)
    assert bare_title("Everyday - Remastered 2013") == "Everyday" and bare_title("(intro)") == "(intro)"
    assert same_song("Blinding Lights", "Blinding Lights", 200040, 200000)
    assert not same_song("Blinding Lights", "Blinding Lights (Live)", 200040, 200000)
    assert not same_song("Blinding Lights", "Blinding Lights", 200040, 253400)
    assert same_song("Hello again", "Hello again - Remastered 2020", 253900, 253910)
    assert trail_point((0, 0), (100, 0), 0) == (0, 0) and trail_point((0, 0), (100, 0), 1) == (100, 0)
    rt = Renderer(1920, 1080)
    rt.cfg = dict(load_config(), layoutMode="STACK")
    rt.set_lines(lines)
    rt.draw(qp2 := QP(canvas), 25000)
    rt.draw(qp2, 30700)  # line 1 appears while line 0 is still up: a trail from 0 to 1
    qp2.end()
    assert 1 in rt.trails and rt.trails[1][2] == lines[1][2][0][0] - HL_LEAD_MS - TRAIL_MS, rt.trails
    ro = Renderer(1920, 1080)  # long run of lines: nothing on screen (or just gone) may overlap the next one
    ro.cfg = dict(load_config(), layoutMode="STACK")
    long = [(k * 2500, k * 2500 + 2400, [(k * 2500 + j * 300, w) for j, w in enumerate("we were never meant to be".split())])
            for k in range(40)]
    ro.set_lines(long)
    for k in range(40):
        t = k * 2500 - LINE_LEAD_MS + 1
        before = [r for o in ro.blocks.values() for r in o.boxes] + [r for r, t0 in ro.recent if t - t0 < RECENT_S * 1000]
        ro.draw(qp3 := QP(canvas), t)
        qp3.end()
        for x, y, w, h in ro.blocks[k].boxes:
            assert all(x + w <= a or a + c <= x or y + h <= b2 or b2 + d <= y for a, b2, c, d in before), ("overlap", k)
    assert same_artist("risy", ["Risy"]) and not same_artist("risy", ["HIM"])
    assert same_artist("rourourourous", ["ルルルルズ"], 832) and not same_artist("rourourourous", ["ルルルルズ"], 5000)
    assert not same_artist("risy", ["ルルルルズ"]) and not same_artist("ルルルルズ", ["HIM"], 9000)
    assert same_artist("Ebony Loren", ["Ebony Loren", "x"]) and same_artist("Lauv", ["Lauv & LANY"])
    assert same_artist("Takeshi Nakatsuka", ["中塚武", "D'nessa"], 500), "feat. artist vetoed the romanised match"
    assert not same_artist("Takeshi Nakatsuka", ["中塚武", "D'nessa"], 5000)
    assert tagger(), "fugashi or its dictionary is missing"
    jl = parse_yrc("[1000,3000](1000,300,0)君(1300,300,0)の(1600,300,0)手(1900,300,0)を(2200,300,0)離(2500,300,0)さ(2800,200,0)な(3000,200,0)い")
    assert [w for _, w in jl[0][2]] == ["君の", "手を", "離さない"], jl
    assert [t for t, _ in jl[0][2]] == [1000, 1600, 2200], jl
    assert FURI["君の"] == [(0, 1, "きみ")] and FURI["離さない"] == [(0, 1, "はな")], FURI
    assert ruby_for("駆ける", "カケル") == [(0, 1, "か")] and ruby_for("ない", "ナイ") == []
    assert parse_yrc("[0,900](0,300,0)我(300,300,0)爱(600,300,0)你")[0][2] == [(0, "我"), (300, "爱"), (600, "你")]
    jp = [(5000, 7000, [(5000, "君の")])]
    assert visible(jp, 5000 - CJK_LEAD_MS - 1, 400) == [] and visible(jp, 5000 - CJK_LEAD_MS, 400) == [0]
    print("selftest ok")


def preview(out):
    """Renders the sample at a few moments, side by side, on a dark background."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor
    QGuiApplication.instance() or QGuiApplication(sys.argv)
    moments = [25100, 25600, 26900, 29350, 31700, 38900]
    W, H = 960, 540
    sheet = QImage(W * 3, H * 2, QImage.Format_ARGB32)
    sheet.fill(QColor(40, 44, 52))
    r = Renderer(W, H)
    r.rng = random.Random(7)
    r.set_lines(parse_yrc(SAMPLE))
    r.album = (0xB3C8FF, 0xFF4FA3)  # pretend cover: light blue text, pink glow
    p = QPainter(sheet)
    for n, ms in enumerate(moments):
        p.save()
        p.translate((n % 3) * W, (n // 3) * H)
        p.setClipRect(0, 0, W, H)
        p.setPen(QColor(120, 120, 130))
        p.drawRect(0, 0, W - 1, H - 1)
        p.drawText(10, 20, f"{ms / 1000:.1f}s  layout={r.cfg['layoutMode']} in={r.cfg['appearAnimation']} out={r.cfg['disappearAnimation']}")
        r.draw(p, ms)
        p.restore()
    p.end()
    sheet.save(out)
    print("wrote", out)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # in the .exe, the speech model's process starts here
    import align
    if "--test" in sys.argv:
        selftest()
        align.selftest()
    elif "--test-model" in sys.argv:
        align.test_model(sys.argv[sys.argv.index("--test-model") + 1].split())
    elif "--preview" in sys.argv:
        preview(sys.argv[sys.argv.index("--preview") + 1])
    else:
        run()
