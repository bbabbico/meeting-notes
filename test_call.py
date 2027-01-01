"""통화 패킷이 두 앱 사이를 오가는지. 실행: .venv\\Scripts\\python test_call.py"""
import asyncio, base64, os, tempfile, time
from pathlib import Path
from pycrdt import Map
from call import Calls
from sync import Hub, Peers, my_addresses

KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()


class App:
    def __init__(self, folder, node, seeds=()):
        self.hub, self.calls = Hub(Path(folder) / node), Calls(self, my_addresses)
        self.peers = Peers(self.hub, KEY, node, 0, seeds, host="127.0.0.1", beacon=False, on_call=self.calls.receive)
        self.task = asyncio.create_task(self.peers.run())


class Browser(asyncio.DatagramProtocol):
    def __init__(self): self.got = []
    def connection_made(self, t): self.t = t
    def datagram_received(self, d, a): self.got.append(d)


async def until(cond, what):
    end = time.time() + 10
    while not cond():
        assert time.time() < end, what
        await asyncio.sleep(.02)


async def main():
    loop = asyncio.get_running_loop()
    with tempfile.TemporaryDirectory() as d:
        a = App(d, "a")
        await until(lambda: a.peers.port, "listen")
        b = App(d, "b", [("127.0.0.1", a.peers.port)])
        await until(lambda: a.peers.links and b.peers.links, "연결")
        a.calls.switch(True)
        a.calls.signal("b", {"sdp": "x"})
        await asyncio.sleep(.5)
        signals = lambda x: x.hub.doc("local").get("signals", type=Map).to_py()
        assert not signals(b), "통화에 안 들어온 사람에게는 안 걸린다"
        b.calls.switch(True)
        a.calls.signal("b", {"sdp": "x"})
        await until(lambda: [s for s in signals(b).values() if s == {"from": "a", "data": {"sdp": "x"}}], "통화 걸기")
        ends = []
        for x, other in ((a, "b"), (b, "a")):
            at = await x.calls.open(other)
            _, w = await loop.create_datagram_endpoint(Browser, local_addr=(at["ip"], 0))
            w.to = (at["ip"], at["port"])
            ends.append(w)
        wa, wb = ends
        wb.t.sendto(b"hi", wb.to)  # 통로가 창의 주소를 배운다
        await asyncio.sleep(.3)
        for i in range(50):
            wa.t.sendto(bytes([i]) * 160, wa.to)
        await until(lambda: len(wb.got) == 50, f"목소리 {len(wb.got)}")
        b.calls.switch(False)
        n = len(wb.got)
        wa.t.sendto(b"late", wa.to)
        await asyncio.sleep(.3)
        assert len(wb.got) == n and not b.calls.tunnels
        for x in (a, b):
            x.calls.switch(False)
            x.task.cancel()
            await asyncio.gather(x.task, return_exceptions=True)
    print("call OK")

asyncio.run(main())
