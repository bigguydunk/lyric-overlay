"""Finds a song's lyrics and turns every format into the same thing: [(start_ms, end_ms, [(ms, word), ...]), ...].

Word-timed lyrics win over line-timed ones. Nothing here is saved to disk.
"""
import json, re, urllib.error, urllib.parse, urllib.request

YRC_LINE = re.compile(r"^\[(\d+),(\d+)\](.*)$")
YRC_WORD = re.compile(r"\((\d+),\d+,\d+\)((?:(?!\(\d+,\d+,\d+\)).)*)")  # text runs to the next tag, (brackets) included
LRC_LINE = re.compile(r"^\[(\d+):(\d+(?:\.\d+)?)\](.*)$")
CREDITS = re.compile(r"作词|作曲|编曲|制作|混音|母带|和声|吉他|贝斯|录音|监制|出品|Lyricist|Composer|Producer|：|"
                     r"\b(?:Produced|Written|Composed|Arranged|Mixed|Mastered|Lyrics) by\b", re.I)


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u3005]")
KANA = re.compile(r"[\u3040-\u30ff]")
KANJI = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3005]")
FURI = {}       # Japanese word -> [(first char, end char, hiragana reading)] over its kanji
_tagger = []


def tagger():
    """fugashi + UniDic-lite (reads kanji in context: 君 is きみ, not くん), or None if not installed."""
    if not _tagger:
        try:
            import fugashi
            _tagger.append(fugashi.Tagger())
        except Exception as e:
            print(f"[furigana] off: {e}", flush=True)
            _tagger.append(None)
    return _tagger[0]


def hira(text):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def ruby_for(surface, kana):
    """[(i0, i1, reading)] over the kanji of one word, with the kana already written beside them trimmed off."""
    if not kana or not KANJI.search(surface):
        return []
    r, s, a, b = hira(kana), hira(surface), 0, len(surface)
    while a < b and not KANJI.match(surface[a]) and r[:1] == s[a]:
        r, a = r[1:], a + 1
    while b > a and not KANJI.match(surface[b - 1]) and r[-1:] == s[b - 1]:
        r, b = r[:-1], b - 1
    return [(a, b, r)] if r and a < b else []


def ja_words(words):
    """A Japanese line's timed pieces -> real words (each with its particles), noting furigana in FURI.
    Lines without kana (English, Chinese) are left alone."""
    text = "".join(w for _, w in words)
    tg = KANA.search(text) and tagger()
    if not tg:
        return words
    times = [t for t, w in words for _ in w]  # each character keeps its piece's time
    out, pos = [], 0
    for m in tg(text):
        i = text.find(m.surface, pos)
        if i < 0:
            continue
        pos = i + len(m.surface)
        rb = ruby_for(m.surface, getattr(m.feature, "kana", None))
        if out and getattr(m.feature, "pos1", "") in ("助詞", "助動詞", "接尾辞", "補助記号"):
            t0, w0, r0 = out[-1]
            out[-1] = (t0, w0 + m.surface, r0 + [(a + len(w0), b + len(w0), r) for a, b, r in rb])
        else:
            out.append((times[i], m.surface, rb))
    for _, w, rb in out:
        if rb:
            FURI[w] = rb
    return [(t, w) for t, w, _ in out]


def join_tokens(tokens):
    """[(ms, text)] timed pieces -> [(ms, word)]: pieces without a space between them (syllables) form one word.
    CJK pieces are never glued: Japanese gets real words from ja_words, Chinese stays a character each."""
    words, glue = [], False
    for t, w in tokens:
        if not w.strip():
            glue = False
            continue
        if glue and words and not CJK.search(w.strip()[0]) and not CJK.search(words[-1][1][-1]):
            words[-1] = (words[-1][0], words[-1][1] + w.strip())
        else:
            words.append((t, w.strip()))
        glue = not w[-1].isspace()
    return words


def parse_yrc(text):
    """[(start, end, [(ms, word)])] from NetEase yrc: '[24670,3330](24670,330,0)To (25000,270,0)all ...'"""
    lines = []
    for raw in text.splitlines():
        m = YRC_LINE.match(raw.strip())
        if not m:
            continue
        words = ja_words(join_tokens([(int(t), w) for t, w in YRC_WORD.findall(m[3] + " ")]))
        if words and not CREDITS.search(" ".join(w for _, w in words)):
            lines.append((int(m[1]), int(m[1]) + int(m[2]), words))
    return lines


KRC_WORD = re.compile(r"<(\d+),\d+,\d+>([^<]*)")
KRC_KEY = bytes([0x40, 0x47, 0x61, 0x77, 0x5e, 0x32, 0x74, 0x47, 0x51, 0x36, 0x31, 0x2d, 0xce, 0xd2, 0x6e, 0x69])


def decode_krc(b64):
    """Kugou's .krc download: base64 of 'krc1' + XOR-scrambled zlib text."""
    import base64, zlib
    raw = base64.b64decode(b64)[4:]
    return zlib.decompress(bytes(c ^ KRC_KEY[i % 16] for i, c in enumerate(raw))).decode("utf-8", "replace")


def parse_krc(text):
    """Kugou krc: '[13089,3705]<0,189,0>'Til <189,248,0>I ...' (word times relative to the line)."""
    lines = []
    for raw in text.splitlines():
        m = YRC_LINE.match(raw.strip())
        if not m:
            continue
        start = int(m[1])
        words = ja_words(join_tokens([(start + int(t), w) for t, w in KRC_WORD.findall(m[3] + " ")]))
        if words and not CREDITS.search(" ".join(w for _, w in words)):
            lines.append((start, start + int(m[2]), words))
    return lines


def parse_lrc(text):
    """Line-timed lrc; words spread over the first 80% of each line (the fallback)."""
    rows = []
    for raw in text.splitlines():
        m = LRC_LINE.match(raw.strip())
        if m and m[3].strip() and not CREDITS.search(m[3]) and \
                not (int(m[1]) == 0 and float(m[2]) < 1.5 and " - " in m[3]):  # "Title - Artist" header line
            rows.append((int(m[1]) * 60000 + round(float(m[2]) * 1000), [w for _, w in ja_words([(0, w) for w in m[3].split()])]))
    lines = []
    for i, (start, toks) in enumerate(rows):
        end = rows[i + 1][0] if i + 1 < len(rows) else start + 4000
        step = (end - start) * 0.8 / len(toks)
        lines.append((start, end, [(round(start + k * step), w) for k, w in enumerate(toks)]))
    return lines


def asides(words):
    """Which words sit inside (brackets), even when the brackets span several words."""
    out, depth = [], 0
    for _, w in words:
        depth += w.count("(") + w.count("\uff08")
        out.append(depth > 0)
        depth = max(0, depth - w.count(")") - w.count("\uff09"))
    return out


OPEN, SHUT = "(\uff08", ")\uff09"
SECTION = r"(intro|verse|(pre|post)[- ]?chorus|chorus|hook|bridge|refrain|break|interlude|instrumental|solo|drop|outro)\b"
SECTION = re.compile(rf"[\[【]\s*{SECTION}[^\]】]*[\]】]|{SECTION}[\s\d]*[:：]", re.I)  # "[Chorus: Someone]", "Verse 2:"
ROLE = re.compile(r"(?:[A-Z][\w-]*|&|and|[\u3400-\u9fff]+)(?:,? (?:[A-Z][\w-]*|&|and|[\u3400-\u9fff]+)){0,4}\s?[:：]")  # "Bass Guitar :"


def tidy(lines, title=""):
    """Lyrics sites leave a "Title - Artist" line, section names and credits among the lines, and write (backing
    vocals) in every way there is. Takes out the first three and leaves the brackets as whole words: "you(you),let" -> "you" "(you)," "let"."""
    text = lambda l: " ".join(w for _, w in l[2])
    lines = [l for l in lines if not SECTION.fullmatch(text(l).strip())]
    plain = lambda x: re.sub(r"[\W_]+", "", x.lower())
    if title and lines and " - " in text(lines[0]) and plain(bare_title(title)) in plain(text(lines[0])):
        lines = lines[1:]
    # credits come as a run of "Role : Name" lines before or after the song, sometimes with a copyright line or two
    roles = "".join("R" if ROLE.match(text(l)) else "." for l in lines)
    head, tail = re.match(r"R{2,}|", roles).end(), re.search(r"(R{2,}(\.?R)*|R{4,}(\.?R)*\.{1,2}|)$", roles).start()
    lines = lines[head:tail]
    out, opened = [], False
    for n, (start, end, words) in enumerate(lines):
        parts = []
        for k, (t, w) in enumerate(words):
            until = words[k + 1][0] if k + 1 < len(words) else max(end, t)
            for m in re.finditer(rf"[{OPEN}]*[^{OPEN}{SHUT}]*[{SHUT}]*[^\w{OPEN}{SHUT}]*", w):
                if m[0]:
                    parts.append((round(t + (until - t) * m.start() / len(w)), m[0]))
        new, inside, lead = [], opened, OPEN[0] if opened else ""
        for t, w in parts:
            if not re.search(r"[^\W_]|\*", w):  # a lone bracket or comma: goes with the word it touches
                if any(c in SHUT for c in w) and inside and new:
                    new[-1] = (new[-1][0], new[-1][1] + ")")
                    inside = False
                elif any(c in OPEN for c in w):
                    lead, inside = "(", True
                elif new and not inside:
                    new[-1] = (new[-1][0], new[-1][1] + w if CJK.search(new[-1][1]) else new[-1][1] + " " + w)
                continue
            if any(c in OPEN for c in w):
                inside = True
            if any(c in SHUT for c in w) and not inside:  # it was never opened
                w = re.sub(f"[{SHUT}]", "", w)
            new.append((t, lead + w))
            lead = ""
            if any(c in SHUT for c in w):
                inside = False
        # still open: it goes on in the next line if that one closes it, else it just wasn't closed
        after = text(lines[n + 1]) if n + 1 < len(lines) else ""
        opened = inside and bool(re.match(rf"[^{OPEN}{SHUT}]*[{SHUT}]", after))
        if new:
            out.append((start, end, new))
    return out


def borrow_asides(lines, other):
    """lines with (brackets) put round the backing vocals that another copy of the lyrics has in brackets."""
    from difflib import SequenceMatcher
    norm = lambda w: re.sub(r"[\W_]+", "", w.lower())
    mine = [(i, k, norm(w), f) for i, (_, _, ws) in enumerate(lines)
            for k, ((_, w), f) in enumerate(zip(ws, asides(ws))) if norm(w)]
    theirs = [(norm(w), f) for _, _, ws in other for (_, w), f in zip(ws, asides(ws)) if norm(w)]
    match = SequenceMatcher(None, [m[2] for m in mine], [w for w, _ in theirs], autojunk=False)
    if match.ratio() < 0.6:  # another song, or another language
        return lines
    at = {b + n: a + n for a, b, size in match.get_matching_blocks() for n in range(size)}
    lines = [(s, e, list(ws)) for s, e, ws in lines]
    b = 0
    while b < len(theirs):
        end = b
        while end < len(theirs) and theirs[end][1]:
            end += 1
        a = at.get(b)
        # only whole groups, right after the same word as in the other copy: "yeah" is everywhere
        if end > b and a is not None and not any(mine[n][3] for n in range(a, min(a + end - b, len(mine)))) and all(at.get(n) == a + n - b for n in range(b - (b > 0), end)):
            for i in dict.fromkeys(m[0] for m in mine[a:a + end - b]):  # brackets are per line
                ks = [m[1] for m in mine[a:a + end - b] if m[0] == i]
                ws = lines[i][2]
                ws[ks[0]] = (ws[ks[0]][0], "(" + ws[ks[0]][1])
                ws[ks[-1]] = (ws[ks[-1]][0], ws[ks[-1]][1] + ")")
        b = max(end, b + 1)
    return lines


def http_json(url, referer="https://music.163.com/"):
    return json.loads(http_get(url, {"User-Agent": "Mozilla/5.0", "Referer": referer}))


def http_get(url, headers={"User-Agent": "show-your-lyrics/1.0"}):  # lrcmux asks apps to say who they are
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=8).read()


def bare_title(title):
    """The title as you'd type it: no "(feat. X)" or "- Remastered 2013"."""
    return re.sub(r"[(\[（].*?[)\]）]|\s-\s.*$", "", title).strip() or title


VERSION_WORDS = re.compile(r"\b(live|remix|instrumental|cover|acoustic|sped|slowed|karaoke|demo|version)\b", re.I)


def same_song(title, cand, duration_ms, cand_ms):
    """True if a search hit is the song that's playing, not a live take, remix or cover of it."""
    norm = lambda x: re.sub(r"\W+", "", re.sub(r"[(\[（].*?[)\]）]|\s-\s.*$", "", x.lower()))
    if norm(title) != norm(cand) or (VERSION_WORDS.search(cand) and not VERSION_WORDS.search(title)):
        return False
    return not duration_ms or not cand_ms or abs(cand_ms - duration_ms) <= 8000


def same_artist(artist, names, gap_ms=None):
    """True if the playing artist is one of a hit's artists (so another band's song of the same name is out).
    Spotify romanises some Japanese artists (rourourourous = ルルルルズ), and the names can't be compared across
    scripts: then a length within 2 s of the playing song (gap_ms) has to vouch for it instead."""
    norm = lambda x: re.sub(r"\W+", "", x.lower())
    a = norm(artist)
    if bool(a) and any(n and (a in n or n in a) for n in map(norm, names)):
        return True
    # any name in the other script will do: a feat. artist in the same script (中塚武 + D'nessa) mustn't veto it
    cross = any(n and bool(CJK.search(n)) != bool(CJK.search(artist)) for n in names)
    return bool(cross) and gap_ms is not None and gap_ms <= 2000


def parse_mux(rows):
    """lrcmux's JSON lines -> (lines, True if they're word-timed)."""
    rows = [r for r in rows or [] if (r.get("text") or "").strip() and r.get("start") is not None and not CREDITS.search(r["text"])]
    if rows and all(r.get("words") for r in rows):
        lines = [(r["start"], r.get("end") or r["words"][-1]["end"],
                  ja_words(join_tokens([(w["start"], w["text"]) for w in r["words"]]))) for r in rows]
        return [l for l in lines if l[2]], True
    stamp = lambda ms: f"[{ms // 60000}:{ms % 60000 / 1000:06.3f}]"
    return parse_lrc("\n".join(stamp(r["start"]) + r["text"] for r in rows)), False


def mux_lyrics(artist, title, duration_ms):
    """(lines, word-timed?, whose) from lrcmux.dev, a free lyrics service that looks through Deezer and YouTube Music.
    Kugou is left out: we ask it ourselves."""
    q = {"artist": artist, "title": bare_title(title), "format": "json", "sources": "!kugou"}
    if duration_ms:
        q["duration"] = round(duration_ms / 1000)
    try:
        got = json.loads(http_get("https://api.lrcmux.dev/get?" + urllib.parse.urlencode(q)))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # its way of saying it has none
            return [], False, ""
        raise
    t = got["track"]
    ms = (t.get("duration") or 0) * 1000
    if not same_song(title, t.get("title") or "", duration_ms, ms) or \
            not same_artist(artist, [t.get("artist") or ""], abs(ms - duration_ms) if duration_ms else None):
        return [], False, ""
    return *parse_mux(got.get("lines")), ((got.get("meta") or {}).get("source") or {}).get("name") or "lrcmux"


def red_lyrics(artist, title, duration_ms):
    """lrc.red's lrc text for a song, or ""."""
    q = urllib.parse.urlencode({"q": f"{artist} {bare_title(title)}"})
    for h in json.loads(http_get("https://lrc.red/search.json?" + q)).get("hits") or []:
        ms = (h.get("duration") or 0) * 1000
        if same_song(title, h.get("title") or "", duration_ms, ms) and \
                same_artist(artist, [h.get("artist") or ""], abs(ms - duration_ms) if duration_ms else None):
            return http_get(f"https://lrc.red/s/{urllib.parse.quote(h['isrc'])}.lrc").decode("utf-8", "replace")
    return ""


def qq_lyrics(artist, title, duration_ms):
    """QQ Music's lrc text for a song, or "". Goes through its search box's suggestions (its old search now only
    answers with error 500), which leave out the length, so that comes from the song's own page."""
    ref = "https://y.qq.com/"
    plain = bare_title(title)
    tried = set()
    for key in (f"{artist} {plain}", plain):  # a romanised artist finds nothing, the title alone may
        found = http_json("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?" +
                          urllib.parse.urlencode({"key": key, "format": "json"}), ref)
        for hit in ((found.get("data") or {}).get("song") or {}).get("itemlist") or []:
            if hit["mid"] in tried or not same_song(title, hit.get("name") or "", None, None):
                continue
            tried.add(hit["mid"])
            mid = urllib.parse.urlencode({"songmid": hit["mid"], "format": "json", "nobase64": 1})
            for song in http_json("https://c.y.qq.com/v8/fcg-bin/fcg_play_single_song.fcg?" + mid, ref).get("data") or []:
                ms = (song.get("interval") or 0) * 1000
                if same_song(title, song.get("name") or "", duration_ms, ms) and \
                        same_artist(artist, [x.get("name") or "" for x in song.get("singer") or []],
                                    abs(ms - duration_ms) if duration_ms else None):
                    text = http_json("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?" + mid, ref).get("lyric")
                    if text:
                        return text
    return ""


def netease_lyrics(artist, title, duration_ms):
    """(word-timed lines, []) from NetEase (every matching copy, they differ), else ([], [its line-timed lrc texts])."""
    line_timed = []
    q = urllib.parse.urlencode({"s": f"{artist} {title}", "type": 1, "limit": 10})
    songs = http_json("https://music.163.com/api/search/get?" + q).get("result", {}).get("songs") or []
    for s in [s for s in songs if same_song(title, s["name"], duration_ms, s.get("duration"))
              and same_artist(artist, [a.get("name") or "" for a in s.get("artists") or []],
                              abs((s.get("duration") or 0) - (duration_ms or 0)) if duration_ms else None)][:5]:
        lyr = http_json(f"https://music.163.com/api/song/lyric?id={s['id']}&lv=1&yv=1")
        lines = parse_yrc((lyr.get("yrc") or {}).get("lyric") or "")
        if lines:
            return lines, []
        line_timed.append((lyr.get("lrc") or {}).get("lyric") or "")
    return [], line_timed


def kugou_lyrics(artist, title, duration_ms):
    """Kugou's word-timed lines, or []."""
    q = urllib.parse.urlencode({"ver": 1, "man": "yes", "client": "pc", "keyword": f"{artist} - {title}",
                                "duration": round(duration_ms or 0), "hash": ""})
    for c in (http_json("https://lyrics.kugou.com/search?" + q).get("candidates") or [])[:3]:
        if not same_song(title, c.get("song") or "", duration_ms, c.get("duration")) or \
                not same_artist(artist, re.split(r"[、,&/]", c.get("singer") or ""),
                                abs((c.get("duration") or 0) - (duration_ms or 0)) if duration_ms else None):
            continue
        dl = http_json(f"https://lyrics.kugou.com/download?ver=1&client=pc&id={c['id']}"
                       f"&accesskey={c['accesskey']}&fmt=krc&charset=utf8")
        lines = parse_krc(decode_krc(dl.get("content") or ""))
        if lines:
            return lines
    return []


def lrclib_lyrics(artist, title, duration_ms):
    """lrclib's lrc texts for a song, closest length first."""
    q = urllib.parse.urlencode({"artist_name": artist, "track_name": title})
    hits = [h for h in json.loads(http_get("https://lrclib.net/api/search?" + q)) or []
            if same_artist(artist, [h.get("artistName") or ""])]
    if duration_ms:
        hits.sort(key=lambda h: abs((h.get("duration") or 0) * 1000 - duration_ms))
    return [h.get("syncedLyrics") or "" for h in hits[:3]]


def fetch_lyrics(artist, title, duration_ms):
    """(lines, how), cleaned up. Some sites drop the brackets round backing vocals: lrclib's copy tells where they were."""
    lines, how = find_lyrics(artist, title, duration_ms)
    lines = tidy(lines, title)
    count = lambda ls: sum(any(asides(ws)) for _, _, ws in ls)
    if lines and count(lines) < 3:
        try:
            artist = re.split(r",|&| feat\.| ft\.", artist)[0].strip()
            for text in lrclib_lyrics(artist, title, duration_ms):
                other = tidy(parse_lrc(text), title)
                if count(other) > count(lines):
                    lines = borrow_asides(lines, other)
                    break
        except Exception as e:  # only a nicety
            print(f"[backing vocals] {e}", flush=True)
    return lines, how


def find_lyrics(artist, title, duration_ms):
    """(lines, how): word timing from the first site that has it, else line timing. A site that's down or blocked is
    skipped; only when none of them answers is that an error."""
    artist = re.split(r",|&| feat\.| ft\.", artist)[0].strip()  # first artist searches best
    failed = []

    def ask(name, fn, nothing):
        try:
            return fn(artist, title, duration_ms)
        except Exception as e:
            print(f"[{name}] {e}", flush=True)
            failed.append(name)
            return nothing
    lines, netease = ask("netease", netease_lyrics, ([], []))
    if lines:
        return lines, "word-timed (NetEase)"
    lines = ask("kugou", kugou_lyrics, [])
    if lines:
        return lines, "word-timed (Kugou)"
    mux, worded, whose = ask("lrcmux", mux_lyrics, ([], False, ""))
    if mux and worded:
        return mux, f"word-timed ({whose}, by lrcmux)"
    # line timing only from here on; QQ Music carries a lot of Japanese and Chinese songs the others lack
    found = [(parse_lrc(t), "NetEase") for t in netease]
    found.append((parse_lrc(ask("qq", qq_lyrics, "")), "QQ Music"))
    found += [(parse_lrc(t), "lrclib") for t in ask("lrclib", lrclib_lyrics, [])]
    found.append((mux, f"{whose}, by lrcmux"))
    if not any(lines for lines, _ in found):
        found.append((parse_lrc(ask("lrc.red", red_lyrics, "")), "lrc.red"))
        if len(failed) == 6:
            raise ConnectionError("no lyrics site answered")
    for lines, src in found:
        if lines:
            return ask("by-lyrics", lambda *_: by_lyrics(artist, duration_ms, lines), None) or (lines, f"line-timed ({src})")
    return [], "no lyrics found"


def lyric_text(lines):
    return re.sub(r"[\W_]+", "", "".join(w for _, _, ws in lines for _, w in ws).lower())[:300]


def by_lyrics(artist, duration_ms, ref_lines):
    """Spotify often lists a song under another title (Japanese songs under their English name), so the title search
    misses it. Look through the artist's songs of the same length instead, and take one whose words match the
    line-timed lyrics we already have."""
    from difflib import SequenceMatcher
    ref = lyric_text(ref_lines)
    if len(ref) < 20 or not duration_ms:
        return None
    alike = lambda lines: lines and SequenceMatcher(None, ref, lyric_text(lines)).ratio() >= 0.6
    q = urllib.parse.urlencode({"s": artist, "type": 1, "limit": 50})
    songs = http_json("https://music.163.com/api/search/get?" + q).get("result", {}).get("songs") or []
    names = []
    for s in [s for s in songs if abs((s.get("duration") or 0) - duration_ms) <= 3000
              and same_artist(artist, [a.get("name") or "" for a in s.get("artists") or []],
                              abs((s.get("duration") or 0) - duration_ms))][:4]:
        names.append(s["name"])
        lyr = http_json(f"https://music.163.com/api/song/lyric?id={s['id']}&lv=1&yv=1")
        lines = parse_yrc((lyr.get("yrc") or {}).get("lyric") or "")
        if alike(lines):
            return lines, f"word-timed (NetEase, as \"{s['name']}\")"
    for name in dict.fromkeys(names):  # Kugou needs a title: use the real ones NetEase just told us
        q = urllib.parse.urlencode({"ver": 1, "man": "yes", "client": "pc", "keyword": f"{artist} - {name}",
                                    "duration": round(duration_ms), "hash": ""})
        for c in (http_json("https://lyrics.kugou.com/search?" + q).get("candidates") or [])[:2]:
            if abs((c.get("duration") or 0) - duration_ms) > 3000 or \
                    not same_artist(artist, re.split(r"[、,&/]", c.get("singer") or ""),
                                abs((c.get("duration") or 0) - (duration_ms or 0)) if duration_ms else None):
                continue
            dl = http_json(f"https://lyrics.kugou.com/download?ver=1&client=pc&id={c['id']}"
                           f"&accesskey={c['accesskey']}&fmt=krc&charset=utf8")
            lines = parse_krc(decode_krc(dl.get("content") or ""))
            if alike(lines):
                return lines, f"word-timed (Kugou, as \"{c.get('song')}\")"
    return None
