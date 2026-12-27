"""Live loudness of the voice range in whatever the speakers are playing (WASAPI loopback, no microphone).

level: 0..1, how loud the vocal band is right now compared with the song's recent peaks.
hit:   0..1, a sudden jump (a belted note, an accent), decaying in ~0.15 s.
loud:  0..1, how loud the singing is against the last few *minutes*, not seconds: a whispered song stays low
       the whole way through, so it doesn't shake just because its quiet parts have quieter neighbours.
Both adapt to your volume and the song, so nothing needs tuning when you turn Windows up or down."""
import ctypes, threading, time, uuid

import numpy as np

BAND = (250, 3500)  # Hz: where most singing sits; filters out a lot of kick drum and cymbal


def default_output():
    """Windows' id for the current default speakers, or None. Asked of Windows itself (IMMDeviceEnumerator), because
    PortAudio reads the device list once when it starts and never notices a change."""
    ole, ptr = ctypes.windll.ole32, ctypes.c_void_p
    guid = lambda g: ctypes.create_string_buffer(uuid.UUID(g).bytes_le, 16)

    def call(obj, slot, types, *args):  # COM method number `slot` of obj
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ptr, *types)(table[slot])(obj, *args)
    ole.CoInitializeEx(None, 0)
    enum, dev, name = ptr(), ptr(), ptr()
    try:
        if ole.CoCreateInstance(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 23,
                                guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), ctypes.byref(enum)) < 0:
            return None
        # GetDefaultAudioEndpoint(render, multimedia), then GetId
        if call(enum, 4, (ctypes.c_int, ctypes.c_int, ptr), 0, 1, ctypes.byref(dev)) < 0 or \
                call(dev, 5, (ptr,), ctypes.byref(name)) < 0:
            return None
        return ctypes.wstring_at(name.value)
    finally:
        ole.CoTaskMemFree(name)
        for o in (dev, enum):
            if o:
                call(o, 2, ())  # Release
        ole.CoUninitialize()


class Meter(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.level, self.hit, self.loud = 0.0, 0.0, 0.0
        self._peak, self._avg, self._long = 1e-6, 1e-6, 1e-6
        self.tap = None  # tap(samples, rate) also gets everything that's heard (see align.py)

    def run(self):
        while True:  # the default output can change (headset unplugged): reopen whatever is default now
            try:
                self.listen()
            except Exception as e:
                print(f"[meter] {e}; retrying", flush=True)
            self.level = self.hit = self.loud = 0.0
            time.sleep(2)

    def listen(self):
        import pyaudiowpatch as pa
        output = default_output()
        p = pa.PyAudio()
        try:
            dev = p.get_default_wasapi_loopback()
            rate, ch, n = int(dev["defaultSampleRate"]), dev["maxInputChannels"], 1024
            freqs = np.fft.rfftfreq(n, 1 / rate)
            band = (freqs >= BAND[0]) & (freqs <= BAND[1])
            win = np.hanning(n).astype(np.float32)
            s = p.open(format=pa.paFloat32, channels=ch, rate=rate, input=True,
                       input_device_index=dev["index"], frames_per_buffer=n)
            print(f"[meter] listening to {dev['name']}", flush=True)
            checked = heard = time.time()
            while True:
                now = time.time()
                if now - checked > 2:
                    checked = now
                    if default_output() != output:
                        return  # default output changed: start over on the new one
                if s.get_read_available() < n:  # a silent device sends nothing, and read() would wait forever
                    if now - heard > 0.2:
                        self.level = self.hit = self.loud = 0.0
                    time.sleep(0.005)
                    continue
                heard = now
                x = np.frombuffer(s.read(n, exception_on_overflow=False), np.float32).reshape(-1, ch).mean(1)
                if (tap := self.tap):
                    tap(x, rate)
                self.feed(float(np.sqrt((np.abs(np.fft.rfft(x * win))[band] ** 2).mean())), n / rate)
        finally:
            p.terminate()

    def feed(self, e, dt):
        """One block's band energy -> level and hit. Separate from listen() so it can be tested."""
        self._peak = max(e, self._peak * (1 - dt / 6))           # loudest recently, forgets over ~6 s
        self._avg += (e - self._avg) * min(1.0, dt / 0.5)        # slow average, ~0.5 s
        target = min(1.0, e / max(self._peak, 1e-6)) ** 1.5      # quiet parts stay calm
        k = dt / 0.03 if target > self.level else dt / 0.18      # fast up, slower down
        self.level += (target - self.level) * min(1.0, k)
        jump = (e - self._avg * 1.6) / max(self._peak, 1e-6)     # well above the recent average = an accent
        self.hit = max(self.hit * (1 - dt / 0.15), min(1.0, max(0.0, jump * 2.0)))
        self._long = max(e, self._long * (1 - dt / 180))          # loudest over ~3 minutes, across songs
        self.loud += (min(1.0, e / self._long) - self.loud) * min(1.0, dt / 0.25)


def selftest():
    m, dt = Meter(), 1024 / 48000
    for _ in range(200):
        m.feed(1.0, dt)
    calm = m.level
    for _ in range(100):
        m.feed(0.1, dt)
    assert m.level < 0.1 < calm and m.hit < 0.05, (m.level, calm, m.hit)
    m.feed(1.0, dt)
    assert m.hit > 0.4 and m.loud > 0.05, (m.hit, m.loud)
    for _ in range(300):               # a soft song after a loud one: it still "hits", but it isn't loud
        m.feed(0.1, dt)
    m.feed(0.3, dt)
    assert m.loud < 0.15, m.loud
    print("meter ok")


if __name__ == "__main__":
    selftest()
