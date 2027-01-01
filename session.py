"""듣는 PC와 받아쓰는 PC를 잇는다. 보통은 둘이 같은 PC지만, Whisper는 팀원 PC에 맡길 수도 있다.

듣는 쪽(Listen) -> start/audio/stop/cancel -> 받아쓰는 쪽(Work) -> ack/done/no
글은 메시지로 안 보내고 받아쓰는 쪽이 문서에 바로 적는다(동기화는 sync.py가 한다).
끊기면 마지막 확인(ack) 위치부터 다시 보내므로 말이 빠지지 않는다.
"""
import asyncio, json, logging, secrets, time

from pycrdt import Array, Map

from capture import SR, Capture
import clean
from lines import duplicates
from recorder import Transcriber
from sync import ROOM

log = logging.getLogger("session")
AHEAD = 60 * SR  # 확인 안 된 소리는 1분까지만 보내 둔다. 느린 망에서 문서 편집이 밀리지 않게


def pack(head, body=b""):
    return json.dumps(head).encode() + b"\n" + body


def unpack(msg):
    head, _, body = msg.partition(b"\n")
    return json.loads(head), body


class Listen:
    """이 PC에서 듣고 있는 회의."""

    def __init__(self, app, page, names, engine, worker, mic=True, pc=True):
        self.app, self.page, self.names, self.engine, self.worker = app, page, names, engine, worker
        self.id, self.cap = secrets.token_hex(4), Capture(list(names), ["mic"] * mic + ["pc"] * (pc or app.calls.on))
        self.pc = pc  # 외부 사람 말을 적나. 통화 중에는 안 적더라도 되울림을 지우려고 PC 소리를 듣는다
        self.acked = dict.fromkeys(names, 0)
        self.sent, self.link, self.stop_sent, self.problem, self.over = {}, None, False, None, False
        self.task = asyncio.create_task(self._run())

    def stop(self):
        self.cap.stop()

    def switch(self, track, on):
        """받아쓰는 중에 마이크나 외부 소리를 끄고 켠다. 스레드에서 불린다(장치를 여닫느라 잠깐 걸린다)."""
        if track == "pc":
            self.pc = on
        self.cap.switch(track, on or track == "pc" and self.app.calls.on)

    def move(self, engine, worker):
        if self.link:
            self._send({"t": "cancel"})
        self.engine, self.worker, self.link, self.problem = engine, worker, None, None

    def _send(self, head, body=b""):
        self.app.send_audio(self.worker, pack({**head, "s": self.id}, body))

    def on_message(self, node, m):
        if node != self.worker or m["s"] != self.id:
            return
        if m["t"] == "ack" and m["track"] in self.acked:
            self.acked[m["track"]] = max(self.acked[m["track"]], int(m["upto"]))
            self.cap.trim(m["track"], self.acked[m["track"]])
        elif m["t"] == "done" and self.stop_sent:
            self.over = True
        elif m["t"] == "no":
            self.problem = str(m["why"])[:200]

    def _tidy(self):
        """다른 PC가 더 잘 들은 말이면 내 줄을 숨긴다. 최근 1분만 본다."""
        doc = self.app.hub.doc(self.page)
        lines, hidden = doc.get("transcript", type=Array), doc.get("hidden", type=Map)
        recent, n = [], len(lines)
        while n and len(recent) < 200:
            n -= 1
            l = next(iter(clean.lines([lines[n]])), None)  # 팀원의 앱이 잘못 적은 줄 때문에 내 받아쓰기가 멎지 않게
            if not l or not l["k"]:
                continue
            if l["end"] < (time.time() - 60) * 1000:
                break
            if l["k"] not in hidden:
                recent.append(l)
        for k in duplicates(self.id, recent):
            hidden[k] = True

    def _warning(self):
        if self.problem:
            return self.problem + " 다른 모델을 골라 주세요. 지금까지의 소리는 모아 두고 있어요."
        if not self.link:
            return "받아쓰는 PC와 끊겼어요. 소리는 모아 두고 있으니, 다시 연결되면 이어서 적어요. 급하면 다른 모델을 골라 주세요."
        for e in self.cap.errors.values():
            return e
        if self.cap.on["mic"] and not self.cap.stopping.is_set() and self.cap.total("mic") - self.cap.mic_from > 8 * SR and self.cap.peak < .002:
            return "마이크 소리가 안 들려요. 음소거인지 확인해 주세요."

    async def _run(self):
        quiet = None
        try:
            while not self.over:
                self.cap.tick()
                if self.cap.woke:  # 시각이 바뀌었으니 받아쓰는 쪽에도 새로 알린다
                    self.cap.woke = False
                    await asyncio.to_thread(self.cap.reopen, "mic", "pc")
                    if self.link:
                        self._send({"t": "cancel"})
                    self.link = None
                link = self.app.link_to(self.worker)
                if link is not self.link:
                    self.link = link
                    if link:
                        self.problem, self.stop_sent, self.sent = None, False, dict(self.acked)
                        self._send({"t": "start", "engine": self.engine, "page": self.page, "began": self.cap.began, "offsets": self.acked, "names": self.names})
                        quiet = None
                if link and not self.problem:
                    if quiet != (not self.pc):
                        quiet = not self.pc
                        self._send({"t": "quiet", "on": quiet})
                    for t in self.sent:
                        while (n := min(self.cap.total(t) - self.sent[t], SR)) > 0 and self.sent[t] - self.acked[t] < AHEAD:
                            self._send({"t": "audio", "track": t}, self.cap.read(t, self.sent[t], n))
                            self.sent[t] += n
                    if self.cap.stopping.is_set() and not self.stop_sent and all(self.sent[t] >= self.cap.total(t) for t in self.sent):
                        self.stop_sent = True
                        self._send({"t": "stop"})
                self.app.show(rec={"page": self.page, "state": "finishing" if self.cap.stopping.is_set() else "recording",
                                   "warning": self._warning(), "engine": self.engine, "worker": self.worker, "mic": self.cap.on["mic"], "pc": self.pc})
                self._tidy()
                await asyncio.sleep(.2)
        except Exception:
            log.exception("받아쓰기 연결 오류")
            raise
        finally:
            self.cap.stop()
            self.app.show(rec=None)
            asyncio.get_running_loop().call_later(3, self._tidy)  # 남들의 마지막 줄이 늦게 올 수 있다


class Work:
    """이 PC의 모델로 받아쓰고 있는 회의(남의 소리일 수 있다)."""

    def __init__(self, app, node, head):
        if not ROOM.fullmatch(head["page"]) or not set(head["offsets"]) <= {"mic", "pc"} or head["engine"] not in app.engines:
            raise ValueError("bad session")
        self.app, self.node, self.id, self.page, self.began = app, node, head["s"], head["page"], float(head["began"])
        self.names = {t: str(head["names"].get(t, ""))[:20] for t in head["offsets"]}
        self.shared, loop = False, asyncio.get_running_loop()
        self.tr = Transcriber(app.engines[head["engine"]], {t: int(v) for t, v in head["offsets"].items()},
                              lambda *e: loop.call_soon_threadsafe(self._event, *e))
        self.tr.start()
        app.show(work={"page": self.page, "node": node})

    def _event(self, kind, *a):
        if self.app.work is not self:
            return  # 그사이 끊겼다. 상대가 다시 보낼 것이므로 늦게 나온 결과는 버린다
        reply = lambda head: self.app.send_audio(self.node, pack({**head, "s": self.id}))
        if kind == "text":
            track, start, first, last, level, text = a
            who = self.names[track]
            self.shared = self.shared or self.app.listeners(self.page) > 1
            if track == "mic" and not self.tr.heard_pc and not self.shared:
                who = ""  # 처음부터 혼자 마이크만 켰으면 여럿의 말일 수 있으니 이름을 붙이지 않는다
            ms = lambda i: int((self.began + i / SR) * 1000)
            self._write({"at": ms(first), "end": ms(last), "text": text, "who": who, "src": track, "lv": round(level, 4), "k": f"{self.id}:{track}:{start}"})
        elif kind == "ack":
            reply({"t": "ack", "track": a[0], "upto": a[1]})
        else:
            self.close()
            reply({"t": "done"} if kind == "done" else {"t": "no", "why": a[0]})

    def _write(self, line):
        lines = self.app.hub.doc(self.page).get("transcript", type=Array)
        i, at = len(lines), lambda l: clean.number(l.get("at"), -1) if isinstance(l, dict) else -1
        while i and at(lines[i - 1]) > line["at"]:  # 두 트랙이 엇갈려 끝나도 말한 순서대로
            i -= 1
        lines.insert(i, line)

    def close(self):
        self.tr.cancelled = True
        if self.app.work is self:
            self.app.work = None
            self.app.show(work=None)


def receive(app, node, msg):
    """다른 앱(또는 이 앱)에서 온 받아쓰기 메시지."""
    m, body = unpack(msg)
    t = m["t"]
    if t in ("ack", "done", "no"):
        if app.listen:
            app.listen.on_message(node, m)
        return
    mine = app.work and app.work.node == node and app.work.id == m["s"]
    if t == "start":
        why = "그 PC에는 Whisper가 없어요." if m["engine"] != "tiny" and app.model["state"] != "ready" else \
              "그 PC는 지금 다른 사람 것을 받아쓰고 있어요." if app.work and not mine else None
        if why:
            return app.send_audio(node, pack({"t": "no", "s": m["s"], "why": why}))
        if mine:
            app.work.close()
        app.work = Work(app, node, m)
    elif mine and t == "audio" and m["track"] in app.work.tr.at:
        app.work.tr.feed(m["track"], body)
    elif mine and t == "quiet":
        app.work.tr.quiet = {"pc"} if m["on"] else set()
    elif mine and t == "stop":
        app.work.tr.finish()
    elif mine and t == "cancel":
        app.work.close()
