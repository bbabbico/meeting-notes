"""마이크 -> 말이 끊기는 곳에서 자르기 -> Whisper -> on_text(시각, 문장). 소리는 이 PC 밖으로 안 나간다."""
import logging, os, queue, sys, threading, time, types, wave
from pathlib import Path

import numpy as np

# faster-whisper는 음성 "파일"을 열 때만 PyAV를 쓰는데 우리는 마이크 데이터를 바로 넘긴다.
# PyAV에는 GPL 코덱(x264/x265)이 들어 있어 설치 파일에서 빼고 빈 모듈로 대신한다.
sys.modules.setdefault("av", types.ModuleType("av"))

log = logging.getLogger("recorder")
SR = 16000
# Whisper는 몇 초짜리든 30초 분량의 계산을 한다. 그래서 너무 잘게 자르면 느린 PC가 못 따라간다.
# 느린 PC에서 밀리면 MIN_SEC을 올리거나 WHISPER_MODEL=small 로.
MIN_SEC, MAX_SEC = 7, 16
GAP = int(.2 * SR)
MODEL = os.environ.get("WHISPER_MODEL", "turbo")
REPOS = {"turbo": ("dropbox-dash/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf", 1547 * 2**20),
         "small": ("Systran/faster-whisper-small", "main", 464 * 2**20)}


def find_cut(speech: list[dict], n: int, final: bool) -> tuple[int, bool]:
    """(여기까지 잘라라, 말소리가 들어 있나). 0이면 더 기다린다."""
    limit = MAX_SEC * SR
    if not speech:
        return (n if final else max(0, n - SR)), False  # 말이 막 시작됐을 수 있으니 1초는 남긴다
    if final and n <= limit:
        return n, True
    ends = [s["end"] for s in speech]
    starts = [s["start"] for s in speech[1:]] + [n]
    pauses = [(e + min(s - e, GAP), s - e) for e, s in zip(ends, starts) if s - e >= GAP and e <= limit]
    good = [cut for cut, gap in pauses if cut - speech[0]["start"] >= MIN_SEC * SR or gap >= 1.5 * SR]
    if good:
        return good[-1], True
    if n > limit:
        return (max(pauses, key=lambda p: p[1])[0] if pauses else limit), True
    return 0, True


class Recorder:
    def __init__(self, models_dir, on_text, on_state):
        self.models_dir, self.on_text, self.on_state = models_dir, on_text, on_state
        self.model, self.thread, self.stopping = None, None, threading.Event()
        self.lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.models_dir / MODEL

    def download(self, on_percent):
        """모델을 옆 폴더에 다 받은 뒤 이름을 바꾼다. 중간에 끊겨도 반쪽짜리를 쓰지 않게."""
        os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"  # 창 모드에는 출력할 콘솔이 없다
        from huggingface_hub import snapshot_download
        repo, revision, size = REPOS[MODEL]
        part, done = self.path.with_suffix(".part"), threading.Event()

        def watch():
            while not done.wait(.5):
                got = 0
                for f in part.rglob("*"):
                    try:
                        got += f.stat().st_size
                    except OSError:
                        pass
                on_percent(min(99, got * 100 // size))
        threading.Thread(target=watch, daemon=True).start()
        try:
            snapshot_download(repo, revision=revision, local_dir=part)
        finally:
            done.set()
        os.replace(part, self.path)

    def load(self):
        with self.lock:
            if self.model is None:
                from faster_whisper import WhisperModel
                self.model = WhisperModel(str(self.path), device="cpu", compute_type="int8",
                                          cpu_threads=max(1, (os.cpu_count() or 4) // 2))
        return self.model

    @property
    def active(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, page):
        if self.active:
            raise RuntimeError("이미 받아쓰는 중이에요")
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, args=(page,), daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()

    def _source(self, q):
        fake = os.environ.get("MEETING_NOTES_FAKE_MIC")  # 테스트용: wav 파일을 마이크처럼 실시간으로 흘린다
        if not fake:
            import sounddevice as sd
            stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=SR // 10,
                                    callback=lambda data, *_: q.put(data[:, 0].copy()))
            stream.start()
            return stream.close

        def feed():
            with wave.open(fake) as w:
                t = time.time()
                while (b := w.readframes(SR // 10)) and not self.stopping.is_set():
                    q.put(np.frombuffer(b, np.int16).astype(np.float32) / 32768)
                    t += .1
                    time.sleep(max(0, t - time.time()))
        threading.Thread(target=feed, daemon=True).start()
        return lambda: None

    def _run(self, page):
        close = None
        try:
            self.on_state(page, "recording", None)
            q, began = queue.Queue(), time.time()
            close = self._source(q)  # 모델을 읽는 동안의 말도 놓치지 않게 마이크부터 연다
            model = self.load()
            self._loop(page, q, began, model, lambda: close())
            self.on_state(page, None, None)
        except Exception as e:
            log.exception("받아쓰기 중단")
            self.on_state(page, None, "마이크를 열 수 없어요. 연결과 Windows 마이크 권한을 확인해 주세요."
                          if close is None else f"받아쓰기가 멈췄어요: {e}")
        finally:
            if close:
                close()

    def _loop(self, page, q, began, model, close):
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        vad = VadOptions(min_silence_duration_ms=200, speech_pad_ms=60)
        buf, offset, total, heard, warned, final = np.zeros(0, np.float32), 0, 0, 0.0, False, False
        while True:
            if self.stopping.is_set() and not final:
                final = True
                close()
                self.on_state(page, "finishing", None)
            time.sleep(0 if final else .4)
            new = []
            while not q.empty():
                new.append(q.get())
            if new:
                new = np.concatenate(new)
                total += len(new)
                heard = max(heard, float(np.abs(new).max()))
                buf = np.concatenate([buf, new])
            silent = not final and total == 0 and time.time() - began > 5 or total > 8 * SR and heard < .002
            if silent != warned and not final:
                warned = silent
                self.on_state(page, "recording", "마이크 소리가 안 들려요. 음소거인지 확인해 주세요." if silent else None)
            if len(buf) < SR and not final:
                continue
            if not len(buf):
                return
            window = buf[:(MAX_SEC + 3) * SR]  # 밀려 있어도 한 번에 한 조각만 본다
            last = final and len(window) == len(buf)
            cut, speech = find_cut(get_speech_timestamps(window, vad), len(window), last)
            if speech and cut:
                segs, _ = model.transcribe(buf[:cut], language="ko", beam_size=1, condition_on_previous_text=False)
                text = " ".join(s.text.strip() for s in segs if not (s.no_speech_prob > .6 and s.avg_logprob < -.8)).strip()
                if text:
                    self.on_text(page, began + offset / SR, text)
            buf, offset = buf[cut:], offset + cut


if __name__ == "__main__":
    s = lambda a, b: {"start": int(a * SR), "end": int(b * SR)}
    assert find_cut([], 5 * SR, False) == (4 * SR, False)
    assert find_cut([], 5 * SR, True) == (5 * SR, False)
    assert find_cut([s(0, 3)], 4 * SR, False) == (0, True)               # 짧으면 더 모은다
    assert find_cut([s(0, 3)], 5 * SR, False) == (int(3.2 * SR), True)   # 1.5초 쉬면 바로 적는다
    assert find_cut([s(0, 8), s(9, 10)], 10 * SR, False) == (int(8.2 * SR), True)
    assert find_cut([s(0, 17)], 17 * SR, False) == (16 * SR, True)       # 쉼 없이 말하면 강제로 자른다
    assert find_cut([s(0, 2), s(3, 17)], 17 * SR, False) == (int(2.2 * SR), True)
    assert find_cut([s(0, 3)], 4 * SR, True) == (4 * SR, True)
    print("recorder OK")
