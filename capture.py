"""듣기. 내 마이크(mic)와 PC에서 나는 소리(pc)를 따로 모은다. 두 트랙의 위치는 같은 시계에 맞춘다.

받아쓰기가 끝났다는 확인(trim)이 올 때까지 갖고 있으므로, 받아쓰는 PC와 끊겨도 이어서 보낼 수 있다.
"""
import ctypes, logging, os, threading, time, wave

import numpy as np

log = logging.getLogger("capture")
SR = 16000


class Capture:
    def __init__(self, tracks):
        self.began, self.lock, self.stopping = time.time(), threading.Lock(), threading.Event()
        self.data = {t: bytearray() for t in tracks}  # int16
        self.base = dict.fromkeys(tracks, 0)
        self.peak, self.errors, self.closers = 0.0, {}, []
        for t in tracks:
            fake = os.environ.get(f"MEETING_NOTES_FAKE_{t.upper()}")  # 테스트용 wav
            target, args = (self._fake, (t, fake)) if fake else (self._mic if t == "mic" else self._pc, ())
            threading.Thread(target=target, args=args, daemon=True).start()

    def total(self, t):
        return self.base[t] + len(self.data[t]) // 2

    def _lag(self, t):
        return int((time.time() - self.began) * SR) - self.total(t)

    def _push(self, t, x):
        with self.lock:
            if self.stopping.is_set():
                return
            gap = self._lag(t) - len(x)
            if gap > .3 * SR:  # 장치를 여는 동안이나 소리가 없던 동안은 침묵으로 채워 시각을 맞춘다
                self.data[t] += bytes(gap * 2)
            self.data[t] += (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
            if t == "mic":
                self.peak = max(self.peak, float(np.abs(x).max(initial=0)))

    def tick(self):
        """소리를 안 주는 장치가 있어도 두 트랙이 함께 나아가게 한다."""
        with self.lock:
            for t in self.data:
                if not self.stopping.is_set() and self._lag(t) > 1.5 * SR:
                    self.data[t] += bytes(int(self._lag(t) - SR) * 2)

    def read(self, t, start, n) -> bytes:
        with self.lock:
            i = (start - self.base[t]) * 2
            return bytes(self.data[t][i:i + n * 2])

    def trim(self, t, upto):
        with self.lock:
            n = max(0, min(upto, self.total(t)) - self.base[t])
            del self.data[t][:n * 2]
            self.base[t] += n

    def stop(self):
        self.stopping.set()
        for close in self.closers:
            try:
                close()
            except Exception:
                log.exception("장치 닫기 실패")

    def _mic(self):
        try:
            import sounddevice as sd
            stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=SR // 10,
                                    callback=lambda data, *_: self._push("mic", data[:, 0]))
            self.closers.append(stream.close)
            stream.start()
        except Exception:
            log.exception("마이크 열기 실패")
            self.errors["mic"] = "마이크를 열 수 없어요. 연결과 Windows 마이크 권한을 확인해 주세요."

    def _pc(self):
        while not self.stopping.is_set():
            try:
                import soundcard as sc  # 처음 불러올 때 스스로 COM을 켠다. 먼저 켜 두면 오류로 여기므로 순서를 지킬 것
                ctypes.windll.ole32.CoInitializeEx(None, 0)  # 두 번째 받아쓰기부터는 새 스레드라 여기서 켠다
                speaker = sc.default_speaker()
                with sc.get_microphone(speaker.id, include_loopback=True).recorder(SR, channels=1, blocksize=SR // 4) as r:
                    self.errors.pop("pc", None)
                    checked = time.monotonic()
                    while not self.stopping.is_set():
                        self._push("pc", r.record(SR // 10)[:, 0])
                        if time.monotonic() - checked > 2:  # 회의 중에 이어폰을 꽂으면 그쪽으로 옮겨 듣는다
                            checked = time.monotonic()
                            if sc.default_speaker().id != speaker.id:
                                break
            except Exception:
                log.exception("PC 소리 열기 실패")
                self.errors["pc"] = "PC에서 나는 소리를 들을 수 없어요. 스피커나 이어폰 연결을 확인해 주세요."
                self.stopping.wait(2)

    def _fake(self, t, path):
        with wave.open(path) as w:
            at = time.time()
            while (b := w.readframes(SR // 10)) and not self.stopping.is_set():
                self._push(t, np.frombuffer(b, np.int16).astype(np.float32) / 32768)
                at += .1
                time.sleep(max(0, at - time.time()))
