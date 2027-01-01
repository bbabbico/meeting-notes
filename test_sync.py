"""앱 여러 개를 띄워 P2P 동기화를 확인. 실행: .venv\\Scripts\\python test_sync.py"""
import asyncio, base64, json, os, tempfile
from pathlib import Path
from pycrdt import Map, Text
from websockets.asyncio.client import connect
from sync import Conn, Hub, Peers, make_invite, read_invite

KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
P = "abcdefabcdef"


class App:
    def __init__(self, folder, node, key=KEY, seeds=()):
        self.hub = Hub(Path(folder) / node)
        self.peers = Peers(self.hub, key, node, 0, seeds, host="127.0.0.1", beacon=False)
        self.task = asyncio.create_task(self.peers.run())

    async def stop(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.hub.save()

    def text(self):
        return self.hub.doc(P).get("t", type=Text)


async def until(cond, what, t=15):
    for _ in range(t * 20):
        if cond():
            return
        await asyncio.sleep(.05)
    raise AssertionError(what)


async def main():
    with tempfile.TemporaryDirectory() as d:
        a = App(d, "aaa")
        await until(lambda: a.peers.port, "listen")
        seed = [("127.0.0.1", a.peers.port)]
        a.text().insert(0, "처음")
        a.hub.aware["workspace"].set_local_state({"user": "도현"})
        b, c = App(d, "bbb", seeds=seed), App(d, "ccc", seeds=seed)
        await until(lambda: str(b.text()) == str(c.text()) == "처음", "켜질 때 기존 내용 받기")
        await until(lambda: all(len(x.peers.links) == 2 for x in (a, b, c)), "B와 C도 서로 찾아 연결")
        await asyncio.sleep(2)  # 양쪽이 동시에 걸어 연결을 갈아탄 뒤에도 접속 표시가 남아 있어야 한다
        for x in (b, c):
            assert [s for s in x.hub.aware["workspace"].states.values() if s.get("user") == "도현"], "접속 표시 유지"

        # 동시에 고치면 셋 다 같은 결과
        a.text().insert(0, "A"); b.text().insert(0, "B"); c.text().insert(2, "C")
        await until(lambda: str(a.text()) == str(b.text()) == str(c.text()) and len(str(a.text())) == 5, "동시 편집")

        # 맨 처음 켠 사람이 꺼져도 나머지는 계속된다 + 꺼진 동안의 편집은 다시 켜면 합쳐진다
        await a.stop()
        b.text().insert(0, "x")
        await until(lambda: str(c.text()).startswith("x"), "첫 앱이 꺼져도 동기화")
        offline = Hub(Path(d) / "aaa")
        offline.doc(P).get("t", type=Text).insert(0, "오프라인")
        offline.save()
        a = App(d, "aaa")
        await until(lambda: "오프라인" in str(c.text()) and str(a.text()) == str(b.text()) == str(c.text())
                    and "x" in str(a.text()), "오프라인 편집 합치기")

        # 접속 표시는 다른 앱에 보이고, 그 앱이 꺼지면 사라진다
        b.hub.aware["workspace"].set_local_state({"user": "민수"})
        seen = lambda: [s for s in c.hub.aware["workspace"].states.values() if s.get("user") == "민수"]
        await until(seen, "접속 표시")
        # 조용할 때 메시지가 핑퐁으로 돌지 않는다
        sent = []
        for conn in c.hub.conns:
            put = conn.put
            conn.put = lambda *m, put=put: (sent.append(m), put(*m))
        await asyncio.sleep(1)
        assert not sent, f"핑퐁 {len(sent)}"
        await b.stop()
        await until(lambda: not seen(), "접속 표시 제거")

        # 키가 다르면 아무것도 못 받는다
        bad = App(d, "zzz", key=base64.urlsafe_b64encode(os.urandom(32)).decode(), seeds=[("127.0.0.1", a.peers.port)])
        await asyncio.sleep(1.5)
        assert not bad.peers.links and str(bad.text()) == ""
        assert "zzz" not in a.hub.doc("workspace").get("nodes", type=Map).to_py()
        # 팀 키로 만든 인사를 엿들어 다시 보내는 것만으로는 팀원이 못 된다. 확인 전에는 큰 메시지도 안 받는다
        async with connect(f"ws://127.0.0.1:{a.peers.port}") as ws:
            n = os.urandom(12)
            await ws.send(n + a.peers.hello.encrypt(n, json.dumps({"node": "replay", "v": 2, "nonce": "00" * 32}).encode(), None))
            await asyncio.sleep(.5)
            assert "replay" not in a.peers.links
            await ws.send(b"x" * 10000)
            await asyncio.wait_for(ws.wait_closed(), 5)
        # 팀원의 앱이 주소록을 잘못 적어도 연결 기능은 계속된다
        a.hub.doc("workspace").get("nodes", type=Map).update({"evil": {"addrs": 5}, "evil2": None})
        await asyncio.sleep(2.5)
        assert "ccc" in a.peers.links and not a.task.done()
        # local 방은 밖으로 안 나간다
        a.hub.doc("local").get("s", type=Map)["secret"] = 1
        await asyncio.sleep(.5)
        assert "secret" not in c.hub.doc("local").get("s", type=Map).to_py()
        for x in (a, c, bad):
            await x.stop()

    code = make_invite(KEY, "우리 팀", ["10.0.0.2"], 47600)
    assert read_invite(f" {code[:20]}\n{code[20:]} ") == {"key": KEY, "name": "우리 팀", "addrs": [["10.0.0.2", 47600]], "net": None}
    assert read_invite(make_invite(KEY, "팀", [], 1, "abc"))["net"] == "abc"
    for junk in ("", "hello", "MN1-abc", code[:-30]):
        try:
            read_invite(junk)
        except ValueError:
            continue
        raise AssertionError(junk)
    print("sync OK")

asyncio.run(main())
