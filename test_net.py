"""서로의 주소를 모르는 앱끼리 인터넷으로 이어지는지 확인(인터넷 필요). 실행: .venv\\Scripts\\python test_net.py"""
import asyncio, base64, os, tempfile, time
from pathlib import Path
from pycrdt import Map, Text
from net import NEAR, Internet
from sync import Hub, Peers

key = lambda: base64.urlsafe_b64encode(os.urandom(32)).decode()
KEY, P = key(), "abcdefabcdef"


class App:
    def __init__(self, folder, node, k=KEY, relay=None, net_seeds=()):
        self.hub, self.net = Hub(Path(folder) / node), Internet(Internet.new_secret(), relay)
        # host를 못 쓰는 주소로 알려 같은 네트워크 길을 막는다
        self.peers = Peers(self.hub, k, node, 0, host="127.0.0.1", beacon=False, net=self.net, net_seeds=net_seeds)
        self.peers._dial_loop = lambda nodes: asyncio.sleep(1e6)
        self.task = asyncio.create_task(self.peers.run())
        self.text = self.hub.doc(P).get("t", type=Text)

    async def stop(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


async def until(cond, what, t=60):
    end = time.time() + t
    while not cond():
        assert time.time() < end, what
        await asyncio.sleep(.1)


async def main():
    with tempfile.TemporaryDirectory() as d:
        a = App(d, "aaa")
        a.text.insert(0, "안녕")
        await until(lambda: a.net.relay, "중계 서버에 붙기")
        assert a.net.relay == NEAR[0], a.net.relay
        t = time.time()
        # b는 일부러 다른 중계 서버를 쓴다. 서버가 서로 달라도 이어져야 한다
        b = App(d, "bbb", relay="https://usw1-1.relay.n0.iroh.link./", net_seeds=[a.net.id])
        await until(lambda: str(b.text) == "안녕", "초대 코드의 id만으로 연결")
        print(f"연결까지 {time.time() - t:.1f}초, 길: {a.peers.routes()}")
        # c는 b만 안다. a는 공유 목록에서 알아낸다
        c = App(d, "ccc", net_seeds=[b.net.id])
        await until(lambda: len(a.peers.links) == len(b.peers.links) == len(c.peers.links) == 2, "셋이 서로 연결", 90)
        big = "가" * 300_000
        a.text.insert(0, big)
        await until(lambda: len(str(c.text)) == len(big) + 2, "큰 문서")
        assert a.net.id in {n.get("net") for n in c.hub.doc("workspace").get("nodes", type=Map).to_py().values()}

        # 팀 키가 없으면 id를 알아도 못 들어온다
        bad = App(d, "zzz", k=key(), net_seeds=[a.net.id])
        await until(lambda: bad.net.relay, "중계 서버에 붙기")
        await asyncio.sleep(8)
        assert not bad.peers.links and str(bad.text) == "" and "zzz" not in a.peers.links

        # 상대가 꺼지면 알아채고, 나머지는 계속된다
        await b.stop()
        await until(lambda: "bbb" not in a.peers.links, "끊김 알아채기")
        c.text.insert(0, "x")
        await until(lambda: str(a.text).startswith("x"), "남은 둘은 계속")
        for x in (a, c, bad):
            await x.stop()
    print("net OK")

asyncio.run(main())
