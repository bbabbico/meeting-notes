"""듣기. 내 마이크(mic)와 PC에서 나는 소리(pc)를 따로 모은다. 두 트랙의 위치는 같은 시계에 맞춘다.

받아쓰기가 끝났다는 확인(trim)이 올 때까지 갖고 있으므로, 받아쓰는 PC와 끊겨도 이어서 보낼 수 있다.
"""
import ctypes, logging, os, threading, time, wave

import numpy as np

log = logging.getLogger("capture")
SR = 16000
SLEPT, LOST = 30, 4  # 이만큼(초) 시간이 건너뛰면 절전이었던 것, 이만큼 소리가 안 오면 마이크가 빠진 것

_audio = threading.Lock()


class Capture:
    def __init__(self, tracks, on=("mic", "pc")):
        self.began, self.lock, self.stopping = time.time(), threading.Lock(), threading.Event()
        self.data = {t: bytearray() for t in tracks}  # int16
        self.base = dict.fromkeys(tracks, 0)
        self.peak, self.mic_from, self.errors, self.stream = 0.0, 0, {}, None
        self.on, self.turn = dict.fromkeys(tracks, False), dict.fromkeys(tracks, 0)
        self.seen, self.fed, self.woke = time.time(), time.monotonic(), False
        for t in tracks:
            self.switch(t, t in on)

    def switch(self, t, on: bool):
        """듣는 중에 끄고 켠다. 끄면 장치도 닫는다(Windows의 마이크 사용 표시도 꺼진다)."""
        if self.on[t] == on or self.stopping.is_set():
            return
        with self.lock:
            self.on[t] = on
            self.turn[t] += 1  # 전에 열던 스레드는 번호가 달라졌으니 스스로 멈춘다
            self.errors.pop(t, None)
            if t == "mic":
                self.peak, self.mic_from, self.fed = 0.0, self.total("mic"), time.monotonic()
        if not on:
            return self._close_mic() if t == "mic" else None
        self._open(t)

    def _open(self, t):
        fake = os.environ.get(f"MEETING_NOTES_FAKE_{t.upper()}")  # 테스트용 wav
        target, args = (self._fake, (t, self.turn[t], fake)) if fake else (self._mic if t == "mic" else self._pc, (self.turn[t],))
        threading.Thread(target=target, args=args, daemon=True).start()

    def _live(self, t, turn):
        return self.turn[t] == turn and not self.stopping.is_set()

    def _close_mic(self):
        stream, self.stream = self.stream, None
        if stream:
            try:
                stream.close()
            except Exception:
                log.exception("마이크 닫기 실패")

    def total(self, t):
        return self.base[t] + len(self.data[t]) // 2

    def _lag(self, t):
        return int((time.time() - self.began) * SR) - self.total(t)

    def _skip_sleep(self):
        """절전에서 깨어났으면 잠든 시간을 없던 셈 친다. 안 그러면 몇 시간치 침묵이 메모리에 쌓인다."""
        now = time.time()
        if now - self.seen > SLEPT:
            self.began += now - self.seen
            self.woke = True
        self.seen = now

    def reopen(self, *tracks):
        """장치를 다시 연다(절전 뒤나 뽑혔다 꽂힌 뒤)."""
        for t in tracks:
            with self.lock:
                if not self.on.get(t) or self.stopping.is_set():
                    continue
                self.turn[t] += 1
                self.fed = time.monotonic()
            self._open(t)

    def _push(self, t, turn, x):
        with self.lock:
            if not self._live(t, turn):
                return
            self._skip_sleep()
            if t == "mic":
                self.fed = time.monotonic()
                self.errors.pop("mic", None)
            gap = self._lag(t) - len(x)
            if gap > .3 * SR:  # 장치를 여는 동안이나 소리가 없던 동안은 침묵으로 채워 시각을 맞춘다
                self.data[t] += bytes(gap * 2)
            self.data[t] += (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
            if t == "mic":
                self.peak = max(self.peak, float(np.abs(x).max(initial=0)))

    def tick(self):
        """소리를 안 주는 장치가 있어도 두 트랙이 함께 나아가게 한다."""
        with self.lock:
            self._skip_sleep()
            lost = self.on.get("mic") and not self.stopping.is_set() and time.monotonic() - self.fed > LOST
            for t in self.data:
                keep = SR if self.on[t] else 0  # 켜진 장치의 소리는 조금 늦게 올 수 있다
                if not self.stopping.is_set() and self._lag(t) > keep * 1.5:
                    self.data[t] += bytes(int(self._lag(t) - keep) * 2)
        if lost and not _audio.locked():  # 여는 중이면 기다린다
            self.errors["mic"] = "마이크 소리가 끊겼어요. 연결을 확인해 주세요. 다시 연결하면 이어서 적어요."
            self.reopen("mic")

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
        self._close_mic()

    def _mic(self, turn):
        try:
            import sounddevice as sd
            with _audio:  # 목록을 새로 읽는 동안 다른 스레드가 장치를 열고 있으면 죽는다
                if not self._live("mic", turn):
                    return
                self._close_mic()
                if turn > 1:  # 처음이 아니면 장치 목록을 새로 읽는다. 안 그러면 새로 꽂은 마이크를 모른다
                    sd._terminate()
                    sd._initialize()
                stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=SR // 10,
                                        callback=lambda data, *_: self._push("mic", turn, data[:, 0]))
                self.stream = stream
                stream.start()
                if not self._live("mic", turn):  # 여는 사이에 껐다
                    stream.close()
        except Exception:
            log.exception("마이크 열기 실패")
            if self._live("mic", turn) and "mic" not in self.errors:
                self.errors["mic"] = "마이크를 열 수 없어요. 연결과 Windows 마이크 권한을 확인해 주세요."

    def _pc(self, turn):
        while self._live("pc", turn):
            try:
                import soundcard as sc  # 처음 불러올 때 스스로 COM을 켠다. 먼저 켜 두면 오류로 여기므로 순서를 지킬 것
                ctypes.windll.ole32.CoInitializeEx(None, 0)  # 두 번째 받아쓰기부터는 새 스레드라 여기서 켠다
                speaker = sc.default_speaker()
                with sc.get_microphone(speaker.id, include_loopback=True).recorder(SR, channels=1, blocksize=SR // 4) as r:
                    self.errors.pop("pc", None)
                    checked = time.monotonic()
                    while self._live("pc", turn):
                        self._push("pc", turn, r.record(SR // 10)[:, 0])
                        if time.monotonic() - checked > 2:  # 회의 중에 이어폰을 꽂으면 그쪽으로 옮겨 듣는다
                            checked = time.monotonic()
                            if sc.default_speaker().id != speaker.id:
                                break
            except Exception:
                log.exception("PC 소리 열기 실패")
                self.errors["pc"] = "PC에서 나는 소리를 들을 수 없어요. 스피커나 이어폰 연결을 확인해 주세요."
                self.stopping.wait(2)

    def _fake(self, t, turn, path):
        with wave.open(path) as w:
            w.setpos(min(w.getnframes(), self.total(t)))  # 꺼 둔 동안에도 시간은 흐른다
            at = time.time()
            while (b := w.readframes(SR // 10)) and self._live(t, turn):
                self._push(t, turn, np.frombuffer(b, np.int16).astype(np.float32) / 32768)
                at += .1
                time.sleep(max(0, at - time.time()))
