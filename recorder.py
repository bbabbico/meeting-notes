"""받아쓰기. 받은 소리를 말이 끊기는 곳에서 잘라 모델에 넣는다. 소리는 이 PC나 팀원의 것일 수 있다."""
import ctypes, json, logging, os, queue, sys, threading, types
from pathlib import Path

import numpy as np

from capture import SR

# faster-whisper는 음성 "파일"을 열 때만 PyAV를 쓰는데 우리는 소리 데이터를 바로 넘긴다.
# PyAV에는 GPL 코덱(x264/x265)이 들어 있어 설치 파일에서 빼고 빈 모듈로 대신한다.
sys.modules.setdefault("av", types.ModuleType("av"))

log = logging.getLogger("recorder")
GAP = int(.2 * SR)
MODEL = os.environ.get("WHISPER_MODEL", "turbo")
REPOS = {"turbo": ("dropbox-dash/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf", 1547 * 2**20),
         "small": ("Systran/faster-whisper-small", "main", 464 * 2**20)}


def find_cut(speech: list[dict], n: int, final: bool, min_sec=7, max_sec=16, pause=1.5) -> tuple[int, bool]:
    """(여기까지 잘라라, 말소리가 들어 있나). 0이면 더 기다린다.
    min_sec만큼 모였으면 짧은 숨에서도, 덜 모였으면 pause초 이상 쉴 때 자른다."""
    limit = max_sec * SR
    if not speech:
        return (n if final else max(0, n - SR)), False  # 말이 막 시작됐을 수 있으니 1초는 남긴다
    if final and n <= limit:
        return n, True
    ends = [s["end"] for s in speech]
    starts = [s["start"] for s in speech[1:]] + [n]
    pauses = [(e + min(s - e, GAP), s - e) for e, s in zip(ends, starts) if s - e >= GAP and e <= limit]
    good = [cut for cut, gap in pauses if cut - speech[0]["start"] >= min_sec * SR or gap >= pause * SR]
    if good:
        return good[-1], True
    if n > limit:
        return (max(pauses, key=lambda p: p[1])[0] if pauses else limit), True
    return 0, True


FRAME, STEP, SPAN, LAG = SR // 20, 10, 50, 10  # 50ms 단위: 0.5초마다, 2.5초를 보고, 0.5초까지 밀어 본다


def loudness(x):
    x = x[:len(x) // FRAME * FRAME].reshape(-1, FRAME)
    return np.sqrt((x ** 2).mean(axis=1))


def remove_echo(mic, pc):
    """스피커 소리가 마이크로 되돌아온 구간을 지운다. pc는 mic보다 LAG 프레임 앞에서 시작한다.

    ponytail: 음량이 오르내리는 모양만 비교한다. 둘이 동시에 말한 구간은 남긴다. 중복이 많이 보이면 진짜 AEC로.
    """
    m, p, out = loudness(mic), loudness(pc), mic.copy()
    for i in range(0, max(1, len(m)), STEP):
        a = max(0, min(i + STEP // 2 - SPAN // 2, len(m) - SPAN))
        x = m[a:a + SPAN]
        if len(x) < 10 or x.std() == 0:
            continue
        best = 0
        for lag in range(LAG + 1):
            y = p[a + LAG - lag:][:len(x)]
            if len(y) == len(x) and y.max() > .003:
                best = max(best, np.corrcoef(x, y)[0, 1])
        if best > .75:
            out[i * FRAME:(i + STEP) * FRAME] = 0
    return out


class Tiny:
    """TinyASR(36MB, 한국어 전용). 앱에 들어 있다. 말 길이만큼만 계산하므로 문장마다 바로 처리한다.

    라이브러리의 실시간 모드는 말하는 동안 계속 다시 계산해 CPU를 20배쯤 더 쓰므로, 잘라서 file 모드에 넣는다.
    """
    cut = dict(min_sec=5, max_sec=20, pause=.7)

    def __init__(self, folder: Path):
        self.folder, self.model, self.lock = folder, None, threading.Lock()

    def load(self):
        with self.lock:
            if self.model is None:
                L, c, p, n = ctypes.CDLL(str(self.folder / "tinyasr.dll")), ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t
                for name, res, *args in [("load", p, c, n, c, n, c, n), ("set_threads", None, p, ctypes.c_uint32),
                                         ("file_new", p, p, c, ctypes.c_uint32, c, n), ("file_push", None, p, p, n),
                                         ("file_finish", None, p), ("file_next", c, p), ("file_free", None, p)]:
                    f = getattr(L, "tinyasr_" + name)
                    f.restype, f.argtypes = res, args
                # 파일 경로로 열면 한글 경로에서 실패할 수 있어 메모리로 넘긴다
                asr, vad = ((self.folder / f).read_bytes() for f in ("ko.tzf", "silero_vad.onnx"))
                err = ctypes.create_string_buffer(512)
                model = L.tinyasr_load(asr, len(asr), vad, len(vad), err, 512)
                if not model:
                    raise RuntimeError("TinyASR을 열 수 없어요: " + err.value.decode("utf-8", "replace"))
                L.tinyasr_set_threads(model, min(4, max(1, (os.cpu_count() or 4) // 2)))
                self.lib, self.model = L, model
        return self

    def text(self, audio) -> str:
        audio, err, out = np.ascontiguousarray(audio, np.float32), ctypes.create_string_buffer(512), ""
        with self.lock:
            f = self.lib.tinyasr_file_new(self.model, b"ko", 0, err, 512)
            if not f:
                raise RuntimeError(err.value.decode("utf-8", "replace"))
            try:
                self.lib.tinyasr_file_push(f, audio.ctypes.data, len(audio))
                self.lib.tinyasr_file_finish(f)
                while (words := self.lib.tinyasr_file_next(f)) is not None:
                    for w in json.loads(words):
                        out += ("" if w.get("join") or not out else " ") + w["text"]
            finally:
                self.lib.tinyasr_file_free(f)
        return out.strip()


class Whisper:
    """Whisper large-v3-turbo(1.5GB). 골라서 설치한다.
    몇 초짜리든 30초 분량을 계산하므로 너무 잘게 자르면 느린 PC가 못 따라간다."""
    cut = dict(min_sec=7, max_sec=16, pause=1.5)

    def __init__(self, models_dir: Path):
        self.path, self.whisper, self.lock = models_dir / MODEL, None, threading.Lock()

    def load(self):
        with self.lock:
            if self.whisper is None:
                from faster_whisper import WhisperModel
                self.whisper = WhisperModel(str(self.path), device="cpu", compute_type="int8", cpu_threads=max(1, (os.cpu_count() or 4) // 2))
        return self

    def text(self, audio) -> str:
        segs, _ = self.whisper.transcribe(audio, language="ko", beam_size=1, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segs if not (s.no_speech_prob > .6 and s.avg_logprob < -.8)).strip()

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


class Transcriber(threading.Thread):
    """회의 하나를 받아쓴다. emit("text", track, start, 말시작, 말끝, 크기, text) / ("ack", track, upto) / ("done",) / ("error", 이유)"""

    def __init__(self, model, offsets: dict[str, int], emit):
        super().__init__(daemon=True)
        self.model, self.emit, self.q, self.cancelled = model, emit, queue.Queue(), False
        self.at = dict(offsets)
        self.buf = {t: np.zeros(0, np.float32) for t in offsets}
        self.pc, self.pc_at = np.zeros(0, np.float32), self.at.get("pc", 0)  # 되울림 비교용 최근 PC 소리
        self.final, self.heard_pc, self.quiet = False, False, set()  # quiet: 되울림 비교에만 쓰고 적지 않는 트랙

    def feed(self, track, pcm: bytes):
        self.q.put((track, np.frombuffer(pcm, "<i2").astype(np.float32) / 32768))

    def finish(self):
        self.q.put(None)

    def run(self):
        try:
            self._loop(self.model.load())
        except Exception as e:
            log.exception("받아쓰기 중단")
            self.emit("error", f"받아쓰기가 멈췄어요: {e}")

    def _take(self, block):
        new, block = {}, block and not self.final
        while True:
            try:
                item = self.q.get(timeout=.5) if block else self.q.get_nowait()
            except queue.Empty:
                break
            block = False
            if item is None:
                self.final = True
            else:
                new.setdefault(item[0], []).append(item[1])
        for t, parts in new.items():
            self.buf[t] = np.concatenate([self.buf[t], *parts])
            if t == "pc":
                self.heard_pc = self.heard_pc or "pc" not in self.quiet and any(p.any() for p in parts)
                self.pc = np.concatenate([self.pc, *parts])
                extra = max(0, len(self.pc) - 120 * SR)
                self.pc, self.pc_at = self.pc[extra:], self.pc_at + extra
        return bool(new)

    def _ready(self, t, vad):
        from faster_whisper.vad import get_speech_timestamps
        buf = self.buf[t]
        if not len(buf) or len(buf) < SR and not self.final:
            return None
        window = buf[:(self.model.cut["max_sec"] + 3) * SR]  # 밀려 있어도 한 번에 한 조각만 본다
        speech = get_speech_timestamps(window, vad)
        cut, spoken = find_cut(speech, len(window), self.final and len(window) == len(buf), **self.model.cut)
        if not cut or t == "mic" and "pc" in self.at and not self.final and self.pc_at + len(self.pc) < self.at[t] + cut:
            return None  # 아직이거나, 비교할 PC 소리가 덜 왔다
        return self.at[t], t, cut, [s for s in speech if s["start"] < cut] if spoken and t not in self.quiet else []

    def _loop(self, model):
        from faster_whisper.vad import VadOptions
        vad, busy = VadOptions(min_silence_duration_ms=200, speech_pad_ms=60), False
        while not self.cancelled:
            fresh = self._take(block=not busy)
            if not (fresh or busy or self.final):
                continue
            ready = [r for t in self.buf if (r := self._ready(t, vad))]
            busy = bool(ready)
            if not ready:
                if self.final:
                    return self.emit("done")
                continue
            start, t, cut, speech = min(ready)
            audio = self.buf[t][:cut]
            if speech and t == "mic" and "pc" in self.at:
                a = start - LAG * FRAME - self.pc_at
                ref = np.concatenate([np.zeros(max(0, -a), np.float32), self.pc[max(0, a):max(0, a + cut + LAG * FRAME)]])
                audio = remove_echo(audio, ref)
                left = sum(int((audio[s["start"]:min(s["end"], cut)] != 0).sum()) for s in speech)
                speech = speech if left > .4 * SR else []
            if speech:
                text = model.text(audio)
                if text and not self.cancelled:
                    loud = np.concatenate([audio[s["start"]:s["end"]] for s in speech])
                    self.emit("text", t, start, start + speech[0]["start"], start + min(cut, speech[-1]["end"]), float(np.sqrt((loud ** 2).mean())), text)
            self.buf[t], self.at[t] = self.buf[t][cut:], start + cut
            self.emit("ack", t, start + cut)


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

    # 말소리처럼 음량이 들쭉날쭉한 소리 둘: 되울림은 지우고 내 말은 남긴다
    rng = np.random.default_rng(1)
    voice = lambda: (np.repeat(rng.gamma(1, .05, 12 * 8), SR // 8) * rng.standard_normal(12 * SR)).astype(np.float32)
    theirs, mine, pad = voice(), voice(), np.zeros(LAG * FRAME, np.float32)
    echo = np.concatenate([np.zeros(int(.2 * SR), np.float32), theirs])[:12 * SR] * .3 + rng.standard_normal(12 * SR).astype(np.float32) * .002
    kept = lambda mic: float((remove_echo(mic, np.concatenate([pad, theirs])) != 0).mean())
    assert kept(echo) < .05 and kept(mine) > .95 and kept(mine + echo) > .7, (kept(echo), kept(mine), kept(mine + echo))
    print("recorder OK")
