"""다른 네트워크의 앱과 잇는 길(iroh). 공유기를 뚫어 직접 잇고, 안 되면 중계 서버를 거친다.

중계 서버는 n0(iroh 개발사)의 무료 공용 서버다. 문서를 보관하지 않고, 내용은 두 번 암호화되어(QUIC + 팀 키) 읽을 수 없다.
개발/취미용이고 보장이 없으므로, 많이 배포하려면 iroh-relay를 직접 띄우고 config.json의 "relay"에 주소를 적는다.
"""
import asyncio, logging, struct

log = logging.getLogger("net")
ALPN = b"meeting-notes/1"
# 한국에서는 싱가포르가 가장 빠른데(116ms) 자동 선택은 미국 서부(240ms)를 골랐다. 먼저 싱가포르만 쓰고, 안 되면 전부
NEAR = ["https://aps1-1.relay.n0.iroh.link./"]


class Link:
    """websockets 연결과 같은 모양(send/recv/async for/close)으로 보이게 감싼다."""

    def __init__(self, conn, bi):
        self.conn, self.tx, self.rx = conn, bi.send(), bi.recv()
        self.max_message_size = 4096  # 팀원인지 확인되면 sync.py가 늘린다

    async def send(self, frame):
        await self.tx.write_all(struct.pack(">I", len(frame)) + frame)

    async def recv(self):
        n, = struct.unpack(">I", bytes(await self.rx.read_exact(4)))
        if n > self.max_message_size:
            raise ValueError("frame too big")
        return bytes(await self.rx.read_exact(n))

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return await self.recv()
        except Exception as e:  # iroh는 상대가 닫거나 사라져도 예외로 알린다
            log.info("인터넷 연결 끝: %r", e)
            raise StopAsyncIteration from None

    async def close(self):
        self.conn.close(0, b"")

    def send_datagram(self, data: bytes):
        """늦게 오느니 안 오는 게 나은 것(목소리)용. 순서도 도착도 보장하지 않는다."""
        self.conn.send_datagram(data)

    async def datagrams(self, on_data):
        while True:
            on_data(bytes(await self.conn.read_datagram()))

    @property
    def route(self):
        """direct = 두 PC가 직접, relay = 중계 서버를 거침"""
        return "direct" if any(p.is_selected and p.is_ip for p in self.conn.paths()) else "relay"


class Internet:
    def __init__(self, secret: bytes, relay: str | None = None):
        self.secret, self.urls, self.ep = secret, [relay] if relay else None, None

    @staticmethod
    def new_secret() -> bytes:
        import iroh
        return bytes(iroh.SecretKey.generate().to_bytes())

    @property
    def id(self) -> str:
        import iroh
        return str(iroh.SecretKey.from_bytes(self.secret).public())

    @property
    def relay(self) -> str | None:
        """지금 붙어 있는 중계 서버. 없으면 None"""
        return next((s.url for s in self.ep.home_relay_status() if s.is_connected), None) if self.ep else None

    async def _open(self, urls):
        import iroh
        ep = await iroh.Endpoint.bind(iroh.EndpointOptions(
            preset=iroh.preset_n0(), secret_key=self.secret, alpns=[ALPN],
            relay_mode=iroh.RelayMode.custom_from_urls(urls) if urls else iroh.RelayMode.default_mode()))
        try:
            await asyncio.wait_for(ep.online(), 12)
            return ep
        except BaseException:
            await ep.close()
            raise

    async def run(self, on_link):
        """on_link(link)은 상대가 걸어온 연결마다 불린다. 인터넷이 없으면 될 때까지 다시 시도한다."""
        tasks = set()
        choices = [self.urls] if self.urls else [NEAR, None]
        try:
            while not self.ep:
                for urls in choices:
                    try:
                        self.ep = await self._open(urls)
                        log.info("중계 서버 %s", self.relay)
                        break
                    except Exception as e:
                        log.info("중계 서버에 못 붙음 %s: %r", urls or "전체", e)
                else:
                    await asyncio.sleep(20)
            while (incoming := await self.ep.accept_next()) is not None:
                t = asyncio.create_task(self._accept(incoming, on_link))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
        finally:
            for t in tasks:
                t.cancel()
            ep, self.ep = self.ep, None
            if ep:
                await ep.close()

    async def _accept(self, incoming, on_link):
        try:
            conn = await asyncio.wait_for((await incoming.accept()).connect(), 15)
            link = Link(conn, await asyncio.wait_for(conn.accept_bi(), 15))
        except Exception as e:
            return log.info("걸려온 연결 실패: %r", e)
        try:
            await on_link(link)
        finally:
            await link.close()

    async def dial(self, id_: str) -> Link:
        import iroh
        conn = await asyncio.wait_for(self.ep.connect(iroh.EndpointAddr(iroh.EndpointId.from_string(id_), None, []), ALPN), 20)
        return Link(conn, await conn.open_bi())
