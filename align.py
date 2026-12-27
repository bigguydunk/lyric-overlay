"""The machine learning extra: learns when each word is sung, for songs no lyrics site has word times for.

While such a song plays, it listens to what the speakers play (WASAPI loopback, no microphone). As soon as a line
has been sung, a speech model works out where in it each word started. Those times are kept in ./learned, so the
line lights up word by word whenever it comes round again. The sound itself only ever sits in memory: it is never
saved and never leaves the PC.

Works on the processor; an NVIDIA GPU is used if the installed PyTorch supports it.

  python align.py --test    self-check (needs no model)
"""
import importlib.util, json, os, re, sys, threading, time
from pathlib import Path

import numpy as np

from lyrics import KANA, hira, tagger

SR = 16000      # what the speech models listen at
FRAME_S = 0.02  # they give one prediction per 20 ms
BIAS_MS = -60   # added when times are handed out (./learned keeps raw times): negative = highlight a bit earlier
MODEL = "facebook/wav2vec2-base-960h"                         # ~360 MB, downloaded once
JA_MODEL = "jonatasgrosman/wav2vec2-large-xlsr-53-japanese"   # ~1.2 GB, only downloaded for a Japanese song
MAX_SONG_MS = 15 * 60000   # longer than this is a mix or a podcast
MAX_LINE_MS = 20000        # a line is searched for at most this long, however far away the next one is
MIN_SURE = -4.0  # a line the model fits worse than this was probably drowned out by other sound: not kept
IDLE_S = 90                # the model's process ends, freeing its memory, after this long without work
FROZEN = getattr(sys, "frozen", False)  # the installed .exe rather than this file
SAVED = Path(sys.executable if FROZEN else __file__).resolve().parent / "learned"


def available():
    return all(importlib.util.find_spec(m) for m in ("torch", "transformers"))


# ---------------------------------------------------------------- listening

class Recording:
    """The song as heard so far, laid out by song position, so pausing, seeking and replaying all just work."""
    SLOT = SR // 20  # which 50 ms pieces have been heard

    def __init__(self, duration_ms):
        self.pcm = np.zeros(int(duration_ms / 1000 * SR) + SR, np.float32)
        self.heard = np.zeros(len(self.pcm) // self.SLOT + 1, bool)
        self.at = None  # where the next chunk goes, in samples

    def feed(self, x, rate, now_ms):
        """x: mono samples that finished playing at song position now_ms."""
        n = len(x) * SR / rate
        start = now_ms / 1000 * SR - n
        if self.at is None or abs(start - self.at) > 0.08 * SR:
            self.at = start  # first chunk, or the song was paused or moved
        else:
            self.at = min(self.at, start)  # chunks can only arrive late, so the earliest estimate is the best one
        a, b = round(self.at), round(self.at + n)
        self.at += n
        if a < 0 or b > len(self.pcm) or b <= a:
            return
        total = np.concatenate(([0.0], np.cumsum(x, dtype=np.float64)))  # each output sample = the mean of its inputs
        edges = np.interp(np.linspace(0, len(x), b - a + 1), np.arange(len(x) + 1), total)
        self.pcm[a:b] = np.diff(edges) * (b - a) / len(x)
        self.heard[a // self.SLOT:b // self.SLOT + 1] = True

    def clip(self, start_ms, end_ms):
        """(samples, where they start in ms), or None if that part wasn't all heard or was silent."""
        a, b = max(0, int(start_ms / 1000 * SR)), min(len(self.pcm) - SR, int(end_ms / 1000 * SR))
        if b - a < SR // 2 or self.heard[a // self.SLOT:b // self.SLOT].mean() < 0.98:
            return None
        x = self.pcm[a:b].copy()
        return (x, a / SR * 1000) if np.sqrt((x ** 2).mean()) > 1e-4 else None


# ---------------------------------------------------------------- the model, in its own process

def ctc_align(log_probs, tokens):
    """Viterbi forced alignment: (first frame of each token, mean log-probability of the tokens where they were
    placed), for `tokens` (ids, no blanks) through log_probs [T, C]. None if they don't fit."""
    T, J = len(log_probs), len(tokens)
    if J == 0 or T < J:
        return None
    blank, emit = log_probs[:, 0], log_probs[:, tokens]
    trellis = np.full((T + 1, J + 1), -np.inf)
    trellis[1:, 0] = np.cumsum(blank)
    trellis[0, 0] = 0
    for t in range(T):
        trellis[t + 1, 1:] = np.maximum(trellis[t, 1:] + blank[t],   # keep holding token j (or a blank after it)
                                        trellis[t, :-1] + emit[t])   # step onto token j
    t, j, starts = T, J, [0] * J  # backtrack from the end: blanks may follow the last token
    while j > 0 and t > 0:
        if trellis[t - 1, j - 1] + emit[t - 1, j - 1] >= trellis[t - 1, j] + blank[t - 1]:
            starts[j - 1] = t - 1
            j -= 1
        t -= 1
    return (starts, float(np.mean([emit[s, k] for k, s in enumerate(starts)]))) if j == 0 else None


_models = {}


def model(name):
    if name not in _models:
        # the Japanese repo only ships a .bin, and loading one makes transformers quietly download a second,
        # converted 1.2 GB copy in the background
        os.environ["DISABLE_SAFETENSORS_CONVERSION"] = "1"
        if FROZEN:  # keep the models in the program's folder, so uninstalling removes them too
            os.environ["HF_HOME"] = str(SAVED.parent / "models")
        import torch
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        from transformers.utils import logging
        logging.set_verbosity_error()
        torch.set_num_threads(max(1, (os.cpu_count() or 4) // 4))
        _models[name] = (Wav2Vec2Processor.from_pretrained(name),
                         Wav2Vec2ForCTC.from_pretrained(name).eval().to("cuda" if torch.cuda.is_available() else "cpu"))
    return _models[name]


def align_clip(x, x_ms, start_ms, words):
    """([(ms, word)], how sure it is) for one line's words in a clip that starts at x_ms, or None."""
    import torch
    ja = any(KANA.search(w) for w in words) and tagger()
    proc, net = model(JA_MODEL if ja else MODEL)
    vocab = proc.tokenizer.get_vocab()
    tokens, first = [], []
    for w in words:
        heard = hira("".join(getattr(m.feature, "kana", None) or m.surface for m in ja(w))) if ja \
            else re.sub(r"[^A-Z']", "", w.upper())  # Japanese: its reading in hiragana, which that model hears
        chars = [vocab[c] for c in heard if c in vocab]
        first.append(len(tokens) if chars else None)
        tokens += chars + [vocab["|"]] if chars else []
    if not tokens:
        return None  # nothing the model can listen for (e.g. Korean): leave the line untimed, don't fake it
    with torch.inference_mode():
        inp = proc(x, sampling_rate=SR, return_tensors="pt").input_values.to(net.device)
        lp = torch.log_softmax(net(inp).logits[0].float(), -1).cpu().numpy()
    got = ctc_align(lp, tokens[:-1])
    if got is None:
        return None
    out, prev = [], start_ms
    for w, f in zip(words, first):
        prev = round(x_ms + got[0][f] * FRAME_S * 1000) if f is not None else prev
        out.append((prev, w))
    return out, got[1]


def _serve(conn):
    """The model's process: answers align_clip calls until it has been idle for a while."""
    if sys.stdout is None:  # started without a console: libraries that print would crash
        sys.stdout = sys.stderr = open(os.devnull, "w")
    if sys.platform == "win32":  # below normal priority: the overlay and whatever game is running come first
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    try:
        while conn.poll(IDLE_S):
            args = conn.recv()
            try:
                conn.send((align_clip(*args), None))
            except Exception as e:
                conn.send((None, f"{type(e).__name__}: {e}"))
    except (EOFError, OSError):  # the overlay is gone
        pass


class Worker:
    """Starts the model's process when it's first needed, and again if it went idle."""

    def __init__(self):
        self.lock, self.proc, self.conn = threading.Lock(), None, None

    def ask(self, *args):
        import multiprocessing as mp
        with self.lock:
            for attempt in range(2):
                if self.proc is None or not self.proc.is_alive():
                    ctx = mp.get_context("spawn")
                    self.conn, theirs = ctx.Pipe()
                    self.proc = ctx.Process(target=_serve, args=(theirs,), daemon=True)
                    self.proc.start()
                    theirs.close()
                try:
                    self.conn.send(args)
                    got, err = self.conn.recv()
                except (EOFError, OSError):  # it went idle at this very moment, or crashed
                    self.proc.join(5)
                    self.proc = None
                    continue
                if err:
                    raise RuntimeError(err)
                return got
            raise RuntimeError("the speech model's process keeps closing")


WORKER = Worker()


# ---------------------------------------------------------------- one song

class Learner(threading.Thread):
    """Gives one song's lines their word times: known ones at once, the rest as soon as they've been heard.

    now_ms(): the song position, None while it isn't playing. on_line(i, words): called for each line timed.
    still_wanted(): False once another song is on."""

    def __init__(self, key, duration_ms, lines, now_ms, meter, on_line, still_wanted):
        super().__init__(daemon=True)
        self.name_, self.dur, self.lines = f"{key[0]} - {key[1]}", duration_ms, list(lines)
        self.now_ms, self.meter, self.on_line, self.still_wanted = now_ms, meter, on_line, still_wanted
        self.path = SAVED / (re.sub(r"[^\w\- ]", "_", self.name_)[:120] + ".json")

    def heard(self, x, rate):
        pos = self.now_ms()
        if pos is not None:
            self.rec.feed(x, rate, pos)

    def clip(self, i):
        start = self.lines[i][0]
        end = self.lines[i + 1][0] if i + 1 < len(self.lines) else self.lines[i][1]
        return self.rec.clip(start - 300, min(end, start + MAX_LINE_MS) + 200)

    def run(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        todo = []
        for i, (start, _, words) in enumerate(self.lines):
            got = saved.get(str(start))
            if got and [w for _, w in got] == [w for _, w in words]:  # same lyrics as last time
                self.on_line(i, [(t + BIAS_MS, w) for t, w in got])
            else:
                todo.append(i)
        print(f"[learn] {self.name_}: {len(self.lines) - len(todo)} of {len(self.lines)} lines known", flush=True)
        if not todo or not self.dur or self.dur > MAX_SONG_MS:
            return
        self.rec = Recording(self.dur)
        self.meter.tap = self.heard
        try:
            self.learn(todo, saved)
        except Exception as e:
            print(f"[learn] {self.name_}: stopped: {e}", flush=True)
        finally:
            if self.meter.tap == self.heard:  # the next song may have taken over already
                self.meter.tap = None

    def learn(self, todo, saved):
        learned = 0
        while todo:
            ready = next(((i, c) for i in todo if (c := self.clip(i))), None)
            if not ready:
                if not self.still_wanted():
                    break
                time.sleep(0.5)
                continue
            i, (x, x_ms) = ready
            todo.remove(i)
            start, _, words = self.lines[i]
            got = WORKER.ask(x, x_ms, start, [w for _, w in words])
            if got and got[1] >= MIN_SURE:
                self.on_line(i, [(t + BIAS_MS, w) for t, w in got[0]])
                saved[str(start)] = got[0]
                learned += 1
                SAVED.mkdir(exist_ok=True)
                self.path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        print(f"[learn] {self.name_}: learned {learned} lines", flush=True)


def selftest():
    # a 440 Hz tone played as 48 kHz chunks that arrive a little late lands at the right place and pitch
    t = np.arange(48000 * 4) / 48000
    tone = np.sin(2 * np.pi * 440 * t).astype(np.float32)
    rec, late = Recording(6000), np.random.default_rng(1)
    for k in range(0, len(tone) - 1024, 1024):
        rec.feed(tone[k:k + 1024], 48000, 1000 + (k + 1024) / 48 + (0 if k == 0 else late.uniform(0, 30)))
    x, x_ms = rec.clip(1500, 4500)
    assert x_ms == 1500 and np.argmax(np.abs(np.fft.rfft(x))) == round(440 * len(x) / SR)
    want = np.sin(2 * np.pi * 440 * (np.arange(len(x)) / SR + 0.5))
    assert np.corrcoef(x, want)[0, 1] > 0.98, np.corrcoef(x, want)[0, 1]
    assert rec.clip(0, 2000) is None and rec.clip(4500, 5900) is None, "only what was heard"
    silent = Recording(6000)
    silent.feed(np.zeros(48000 * 3, np.float32), 48000, 3000)
    assert silent.clip(500, 2500) is None, "muted: nothing to learn from"
    # tokens 1, 2, 1 at frames 3, 6, 8
    lp = np.log(np.full((12, 3), 0.05) + np.eye(3)[[0, 0, 0, 1, 0, 0, 2, 0, 1, 0, 0, 0]] * 0.85)
    starts, sure = ctc_align(lp, [1, 2, 1])
    assert starts == [3, 6, 8] and sure > -0.2, (starts, sure)
    assert ctc_align(lp[:2], [1, 2, 1]) is None
    print("align ok")


def test_model(words):
    """Downloads the model for these words if needed and runs it on noise: checks that every part is installed."""
    noise = np.random.default_rng(1).normal(0, 0.05, SR * 3).astype(np.float32)
    got, sure = WORKER.ask(noise, 0, 0, words)
    assert [w for _, w in got] == words and np.isfinite(sure), (got, sure)
    print(f"model ok, {sure:.1f}")


if __name__ == "__main__":
    selftest()
