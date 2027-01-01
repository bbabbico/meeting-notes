"""음성 통화. 소리를 다루는 일(마이크, 에코/잡음 제거, 끊김 보정)은 앱 창의 WebRTC가 하고, 여기서는 그 패킷을 나른다.

창의 WebRTC <-> 이 PC의 UDP 통로 <-> 앱끼리의 연결(sync/net) <-> 상대 PC의 통로 <-> 상대 창의 WebRTC
이미 이어진 길을 쓰므로 통화용 서버(STUN/TURN)가 필요 없다. 소리는 WebRTC가 양 끝에서 암호화한다.
"""
import asyncio, json, logging, secrets

from pycrdt import Map

log = logging.getLogger("call")
SIGNAL, VOICE = b"S", b"V"


class Tunnel(asyncio.DatagramProtocol):
    def __init__(self, ip, send):
        self.ip, self.send, self.browser = ip, send, None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if addr[0] == self.ip:  # 이 PC의 창에서 온 것만
            self.browser = addr
            self.send(data)

    def deliver(self, data):
        if self.browser and not self.transport.is_closing():
            self.transport.sendto(data, self.browser)


class Calls:
    def __init__(self, app, my_ip):
        self.app, self.my_ip, self.on, self.tunnels = app, my_ip, False, {}

    async def open(self, node) -> dict:
        """node와 통화할 통로를 (새로) 연다. 창은 이 주소를 상대방 주소로 안다."""
        self.close(node)
        ip = next(iter(self.my_ip()), None)
        if not ip:
            raise ValueError("네트워크에 연결되어 있지 않아요")
        _, tunnel = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: Tunnel(ip, lambda d: self.app.peers.send_voice(node, d)), local_addr=(ip, 0))
        self.tunnels[node] = tunnel
        return {"ip": ip, "port": tunnel.transport.get_extra_info("sockname")[1]}

    def close(self, node=None):
        for n in [node] if node else list(self.tunnels):
            t = self.tunnels.pop(n, None)
            if t:
                t.transport.close()

    def switch(self, on: bool):
        self.on = on
        if not on:
            self.close()

    def signal(self, node, data: dict):
        """통화 연결에 필요한 정보(SDP)를 상대 창에 전한다."""
        self.app.peers.send_call(node, SIGNAL + json.dumps(data).encode())

    def receive(self, node, msg: bytes):
        if msg[:1] == VOICE:
            if node in self.tunnels:
                self.tunnels[node].deliver(msg[1:])
        elif msg[:1] == SIGNAL and self.on and len(msg) < 100_000:
            self.app.hub.doc("local").get("signals", type=Map)[secrets.token_hex(4)] = {"from": node, "data": json.loads(msg[1:])}
