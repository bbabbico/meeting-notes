"""듣는 PC와 받아쓰는 PC가 끊기거나 바뀌어도 소리가 빠지거나 겹치지 않는지 확인. 실행: .venv\\Scripts\\python test_session.py"""
import asyncio, os, tempfile, wave
from pathlib import Path

import numpy as np
from pycrdt import Array

P, tmp = "abcdefabcdef", tempfile.mkdtemp()
for t in ("MIC", "PC"):
    path = os.environ[f"MEETING_NOTES_FAKE_{t}"] = str(Path(tmp) / f"{t}.wav")
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((np.random.default_rng(0).standard_normal(16000 * 30) * 3000).astype("<i2").tobytes())

import recorder, session
from sync import Hub


class FakeWhisper:
    def load(self): return self

    def text(self, audio):
        import time
        time.sleep(.05)
        return str(len(audio))


def ready(self, t, vad):  # 말소리 판정 대신 1초마다 자른다
    n = min(len(self.buf[t]), 16000)
    return (self.at[t], t, n, [{"start": 0, "end": n}]) if n == 16000 or n and self.final else None


recorder.Transcriber._ready = ready
recorder.remove_echo = lambda mic, pc: mic


class PC:
    """app.App에서 session.py가 쓰는 부분만"""
    def __init__(self, net, node, model="ready"):
        self.net, self.node, self.model = net, node, {"state": model}
        self.engines = {"tiny": FakeWhisper(), "whisper": FakeWhisper()}
        self.calls = type("C", (), {"on": False})()
        self.hub, self.listen, self.work, self.state = Hub(Path(tmp) / node), None, None, {}
        net[node] = self
    def show(self, **v): self.state.update(v)
    people = 2
    def listeners(self, page): return self.people
    def link_to(self, node): return self.net["links"].get(frozenset((self.node, node)))
    def send_audio(self, node, msg):
        if self.link_to(node):
            asyncio.get_running_loop().call_soon(session.receive, self.net[node], self.node, msg)
    def lines(self): return [l for l in self.hub.doc(P).get("transcript", type=Array).to_py() if isinstance(l, dict) and "k" in l]


async def until(cond, what, t=20):
    for _ in range(t * 20):
        if cond():
            return
        await asyncio.sleep(.05)
    raise AssertionError(what)


async def main():
    net = {"links": {}}
    a, b, c = PC(net, "a"), PC(net, "b"), PC(net, "c", model="missing")
    links = net["links"]
    for x in "abc":
        links[frozenset(("a", x))] = object()
    a.listen = s = session.Listen(a, P, {"mic": "도현", "pc": "외부"}, "whisper", "b")
    await until(lambda: len(b.lines()) >= 4, "b가 받아쓰기")
    assert b.state["work"] == {"page": P, "node": "a"} and not a.lines()

    del links[frozenset("ab")]           # 끊김
    b.work.close()                       # app.on_links가 하는 일
    await until(lambda: "끊겼어요" in (a.state["rec"]["warning"] or ""), "끊김 안내")
    await asyncio.sleep(1)
    links[frozenset("ab")] = object()    # 다시 연결
    n = len(b.lines())
    await until(lambda: len(b.lines()) >= n + 4 and not a.state["rec"]["warning"], "이어서 받아쓰기")

    s.move("whisper", "c")                          # 모델이 없는 PC
    await until(lambda: "Whisper가 없어요" in (a.state["rec"]["warning"] or ""), "모델 없음 안내")
    assert b.work is None
    s.move("tiny", "a")                          # 내 PC로
    await until(lambda: len(a.lines()) >= 4, "내 PC로 옮기기")
    PC.people = 1                        # 상대가 나가도 내 이름은 그대로
    for bad in ("x", None, {"at": "x"}, {"text": "k 없음", "at": 9e12, "end": 9e12}):  # 팀원의 앱이 잘못 적어도 이어서 받아쓴다
        a.hub.doc(P).get("transcript", type=Array).append(bad)
    n = len(a.lines())
    await until(lambda: len(a.lines()) >= n + 2, "혼자 계속")
    assert all(l["who"] for l in a.lines())
    s.stop()
    await until(lambda: s.task.done(), "끝내기")
    assert a.state["rec"] is None and a.work is None

    for track, who in (("mic", "도현"), ("pc", "외부")):
        once = {l["k"]: l for l in b.lines() + a.lines() if l["who"] == who}
        at = 0
        for start, n in sorted((int(k.split(":")[2]), int(l["text"])) for k, l in once.items()):
            assert start == at, f"{track} 빠지거나 겹침: {start} != {at}"
            at += n
        assert 0 <= s.cap.total(track) - at <= .4 * 16000, (track, at, s.cap.total(track))  # 0.4초 미만 꼬리는 말로 안 친다
    assert [l["at"] for l in a.lines()] == sorted(l["at"] for l in a.lines())
    print("session OK")

asyncio.run(main())
