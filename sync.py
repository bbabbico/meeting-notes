"""앱끼리 직접 동기화. 모든 앱이 문서 전체 사본(CRDT)을 갖고, 연결되면 차이만 주고받는다.

- 방(room) 하나 = Y.Doc 하나. "workspace"는 회의 목록, 12자리 id는 회의 하나, "local"은 이 PC 전용.
- 앱 사이 통신은 팀 키로 암호화(AES-GCM). 키가 없으면 읽지도, 끼어들지도 못한다.
  연결할 때마다 양쪽이 낸 난수로 새 열쇠를 만들고 메시지에 번호를 매기므로, 엿들은 것을 다시 보내도 통하지 않는다.
"""
import asyncio, base64, hashlib, json, logging, os, re, socket, time
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pycrdt import (Awareness, Doc, Map, create_awareness_message, create_sync_message,
                    create_update_message, handle_sync_message, read_message)
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

import clean

log = logging.getLogger("sync")
ROOM = re.compile(r"(workspace|local|[a-z0-9]{12})")
BEACON_PORT = 47601
MAX_FRAME = 64 * 2**20
HELLO_FRAME, WAITING = 4096, 32  # 팀원인지 확인하기 전에는 작은 인사만, 한꺼번에 이만큼만 상대한다


class Conn:
    """화면(브라우저) 또는 다른 앱과의 연결 하나. room=None이면 다른 앱(모든 방 공유)."""

    def __init__(self, send, room=None):
        self.send, self.room, self.seen = send, room, set()
        self.queue = asyncio.Queue(maxsize=20000)
        self.writer = asyncio.create_task(self._write())

    async def _write(self):
        while True:
            await self.send(*await self.queue.get())

    def put(self, room, msg):
        try:
            self.queue.put_nowait((room, msg))
        except asyncio.QueueFull:  # 너무 느린 상대: 끊으면 재연결 때 전체를 다시 맞춘다
            self.writer.cancel()


class Hub:
    def __init__(self, folder: Path):
        self.folder, self.docs, self.aware = folder, {}, {}
        self.conns, self.dirty, self._subs = set(), set(), []
        self.version = {}  # 방마다 바뀐 횟수. 검색이 읽어 둔 글을 다시 읽을지 판단한다
        folder.mkdir(parents=True, exist_ok=True)
        for name in ["local", "workspace", *(p.stem for p in folder.glob("*.ydoc"))]:
            self.doc(name)

    def doc(self, name) -> Doc:
        if name in self.docs:
            return self.docs[name]
        if not ROOM.fullmatch(name):
            raise ValueError(f"bad room {name!r}")
        doc, path = Doc(), self.folder / f"{name}.ydoc"
        if name != "local" and path.exists():
            try:
                doc.apply_update(path.read_bytes())
            except Exception:
                log.exception("손상된 파일을 옆으로 치움: %s", path)
                path.replace(path.with_suffix(f".bad{int(time.time())}"))
                doc = Doc()
        aw = Awareness(doc)
        aw.set_local_state(None)
        self.docs[name], self.aware[name] = doc, aw
        self._subs.append(doc.observe(lambda e, n=name: self._changed(n, e.update)))
        aw.observe(lambda topic, c, n=name: topic == "update" and self._presence(n, *c))
        if name != "local":
            for c in self.conns:
                if c.room is None:
                    c.put(name, create_sync_message(doc))
        return doc

    def _targets(self, room, peers=True):
        return [c for c in self.conns if c.room == room or (c.room is None and peers and room != "local")]

    def _changed(self, room, update):
        if update == b"\x00\x00":
            return
        self.version[room] = self.version.get(room, 0) + 1
        if room != "local":
            self.dirty.add(room)
        for c in self._targets(room):
            c.put(room, create_update_message(update))

    def _presence(self, room, change, origin):
        if isinstance(origin, Conn):
            origin.seen |= {(room, i) for i in change["added"] + change["updated"]}
        ids = [i for group in change.values() for i in group]
        msg = create_awareness_message(self.aware[room].encode_awareness_update(ids))
        for c in self._targets(room, peers=origin not in ("gone", "timeout")):
            c.put(room, msg)

    def add(self, conn: Conn):
        self.conns.add(conn)
        for name in [conn.room] if conn.room else [n for n in self.docs if n != "local"]:
            conn.put(name, create_sync_message(self.doc(name)))
            ids = list(self.aware[name].states)
            if ids:
                conn.put(name, create_awareness_message(self.aware[name].encode_awareness_update(ids)))

    def remove(self, conn: Conn):
        self.conns.discard(conn)
        conn.writer.cancel()
        for room, i in conn.seen:
            self.aware[room].remove_awareness_states([i], "gone")

    def receive(self, conn: Conn, room: str, msg: bytes):
        if not msg or (conn.room is None and room == "local"):
            return
        doc = self.doc(room)
        if msg[0] == 0:
            reply = handle_sync_message(msg[1:], doc)
            if reply:
                conn.put(room, reply)
        elif msg[0] == 1:
            self.aware[room].apply_awareness_update(read_message(msg[1:]), conn)

    def save(self):
        for room in list(self.dirty):
            tmp, path = self.folder / f"{room}.tmp", self.folder / f"{room}.ydoc"
            try:
                tmp.write_bytes(self.docs[room].get_update())
                os.replace(tmp, path)
                self.dirty.discard(room)
            except OSError:  # 백신 등이 잠깐 잡고 있으면 다음 차례에 다시
                log.warning("저장 재시도 예정: %s", path)

    async def housekeeping(self):
        while True:
            await asyncio.sleep(1)
            self.save()
            old = time.time() * 1000 - 30000
            for aw in self.aware.values():
                gone = [i for i in aw.states if aw.meta[i]["lastUpdated"] < old]
                if gone:
                    aw.remove_awareness_states(gone, "timeout")


def team_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def my_addresses() -> list[str]:
    out = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # 패킷은 안 나가고, 기본 네트워크 주소만 알아낸다
            out.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        out += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for a in dict.fromkeys(out) if not a.startswith(("127.", "169.254."))]


def make_invite(key, name, addrs, port, net_id=None) -> str:
    raw = json.dumps({"k": key, "n": name, "a": addrs, "p": port, **({"i": net_id} if net_id else {})}, ensure_ascii=False, separators=(",", ":")).encode()
    return "MN1-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_invite(code: str) -> dict:
    code = re.sub(r"\s", "", code)
    if not code.startswith("MN1-"):
        raise ValueError("초대 코드가 아니에요")
    try:
        d = json.loads(base64.urlsafe_b64decode(code[4:] + "=" * (-len(code[4:]) % 4)))
        if len(base64.urlsafe_b64decode(d["k"])) != 32:
            raise ValueError
        return {"key": d["k"], "name": str(d["n"])[:60], "addrs": [[str(a), int(d["p"])] for a in d["a"]][:20],
                "net": str(d["i"])[:100] if d.get("i") else None}
    except Exception:
        raise ValueError("초대 코드가 잘렸거나 잘못됐어요") from None


class Outdated(Exception):
    """상대가 예전 버전이라 이 방식으로 말할 수 없다"""


class Secure:
    """한 연결에서만 쓰는 암호화. 보낸 순서가 곧 번호라서 빠지거나 되풀이된 메시지는 풀리지 않는다."""

    def __init__(self, team_key: bytes, caller: str, answerer: str, nonces: bytes, calling: bool):
        keys = HKDF(hashes.SHA256(), 64, salt=nonces, info=f"meeting-notes 2|{caller}|{answerer}".encode()).derive(team_key)
        mine, theirs = (keys[:32], keys[32:]) if calling else (keys[32:], keys[:32])
        self.tx, self.rx, self.sent, self.got = AESGCM(mine), AESGCM(theirs), 0, 0

    def seal(self, room: str, msg: bytes) -> bytes:
        self.sent += 1
        return self.tx.encrypt(self.sent.to_bytes(12, "big"), bytes([len(room)]) + room.encode() + msg, None)

    def open(self, frame) -> tuple[str, bytes]:
        self.got += 1
        data = self.rx.decrypt(self.got.to_bytes(12, "big"), frame, None)
        n = data[0]
        return data[1:1 + n].decode(), data[1 + n:]


class Peers:
    """같은 팀의 다른 앱을 찾아 연결하고 Hub끼리 이어 준다."""

    def __init__(self, hub: Hub, key: str, node: str, port: int, seeds=(), on_change=lambda n: None, on_audio=lambda node, msg: None, on_call=lambda node, msg: None,
                 host="0.0.0.0", beacon=True, net=None, net_seeds=()):
        self.hub, self.node, self.port, self.host = hub, node, port, host
        self.key, self.team = base64.urlsafe_b64decode(key), team_id(key)
        self.hello = AESGCM(self.key)
        self.waiting, self.outdated = 0, set()  # 확인 중인 연결 수, 예전 버전을 쓰는 앱
        self.seeds, self.on_change, self.beacon = {tuple(s) for s in seeds}, on_change, beacon
        self.on_audio, self.on_call = on_audio, on_call
        self.net, self.net_seeds = net, set(net_seeds)  # 인터넷 연결(net.Internet)과 초대한 앱의 id
        self.links = {}    # node id -> (ws, dialer, conn)
        self.next_try = {}  # addr -> time
        self.who = {}       # addr -> node id (한 앱이 주소를 여러 개 가질 수 있다)
        self.tasks = set()

    async def run(self):
        try:
            async with serve(self._accept, self.host, self.port, max_size=HELLO_FRAME) as server:
                self.port = server.sockets[0].getsockname()[1]
                nodes = self.hub.doc("workspace").get("nodes", type=Map)
                me = {"addrs": my_addresses() if self.host == "0.0.0.0" else [self.host], "port": self.port, **({"net": self.net.id} if self.net else {})}
                if nodes.get(self.node) != me:
                    nodes[self.node] = me
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(self._dial_loop(nodes))
                    if self.net:
                        tg.create_task(self.net.run(lambda link: self._talk(link, dialed=False)))
                        tg.create_task(self._net_dial_loop(nodes))
                    if self.beacon:
                        tg.create_task(self._beacon_loop())
        finally:
            for t in list(self.tasks):
                t.cancel()

    def link_to(self, node):
        link = self.links.get(node)
        return link and link[2]

    def send_audio(self, node, msg):
        conn = self.link_to(node)
        if conn:
            conn.put("audio", msg)

    def send_call(self, node, msg):
        conn = self.link_to(node)
        if conn:
            conn.put("call", msg)

    def send_voice(self, node, data):
        link = self.links.get(node)
        if not link:
            return
        if hasattr(link[0], "send_datagram"):
            try:
                return link[0].send_datagram(b"V" + data)
            except Exception:
                pass  # 한 번에 보내기엔 큰 것(통화 시작 때의 인증서 등)은 아래 길로
        if link[2].queue.qsize() < 100:  # 밀려 있으면 버린다. 늦은 목소리는 쓸모없다
            link[2].put("call", b"V" + data)

    async def _accept(self, ws):
        await self._talk(ws, dialed=False)

    async def _dial_loop(self, nodes):
        while True:
            addrs = set(self.seeds)
            for node, n in clean.nodes(nodes.to_py()).items():
                if node != self.node and node not in self.links:
                    addrs |= set(n["addrs"])
            now = time.monotonic()
            for a in addrs:
                if self.who.get(a) not in self.links and self.next_try.get(a, 0) <= now:
                    self.next_try[a] = now + 8
                    t = asyncio.create_task(self._dial(a))
                    self.tasks.add(t)
                    t.add_done_callback(self.tasks.discard)
            await asyncio.sleep(1)

    async def _net_dial_loop(self, nodes):
        """같은 네트워크에서 못 찾은 앱에 인터넷으로 건다. 잠깐 기다려 가까운 길이 먼저 잡히게 한다."""
        await asyncio.sleep(5)
        while True:
            ids = {(None, i) for i in self.net_seeds} | {(node, n["net"]) for node, n in clean.nodes(nodes.to_py()).items() if n["net"]}
            now = time.monotonic()
            for node, i in ids if self.net.ep else ():
                if i != self.net.id and node not in self.links and self.who.get(i) not in self.links and self.next_try.get(i, 0) <= now:
                    self.next_try[i] = now + 30
                    t = asyncio.create_task(self._net_dial(i))
                    self.tasks.add(t)
                    t.add_done_callback(self.tasks.discard)
            await asyncio.sleep(2)

    async def _net_dial(self, i):
        try:
            link = await self.net.dial(i)
        except Exception as e:  # 상대가 꺼져 있음
            return log.info("인터넷 연결 실패 %s: %r", i[:8], e)
        try:
            await self._talk(link, dialed=True, addr=i)
        finally:
            await link.close()

    def routes(self) -> dict:
        """node -> lan(같은 네트워크) | direct(인터넷, 직접) | relay(중계 서버 경유)"""
        return {node: getattr(link[0], "route", "lan") for node, link in self.links.items()}

    async def _dial(self, addr):
        try:
            async with connect(f"ws://{addr[0]}:{addr[1]}", open_timeout=4, max_size=HELLO_FRAME, proxy=None) as ws:
                await self._talk(ws, dialed=True, addr=addr)
        except (OSError, TimeoutError):
            pass  # 상대가 꺼져 있음. 다음 차례에 다시
        except Exception as e:
            log.info("연결 실패 %s: %r", addr, e)

    async def _greet(self, ws, dialed, addr) -> tuple[str, "Secure"]:
        """서로 팀 키를 가졌는지 확인하고 이 연결만의 열쇠를 만든다.
        인사말은 엿들어 다시 보낼 수 있으므로, 새 열쇠로 잠근 확인 메시지까지 받아야 팀원으로 본다."""
        mine, n = os.urandom(32), os.urandom(12)
        await ws.send(n + self.hello.encrypt(n, json.dumps({"node": self.node, "v": 2, "nonce": mine.hex()}).encode(), None))
        frame = await ws.recv()
        d = self.hello.decrypt(frame[:12], frame[12:], None)
        if d[:1] == b"\0":  # 0.7.0까지의 인사말
            raise Outdated(json.loads(d[1:])["node"])
        d = json.loads(d)
        other, theirs = str(d["node"]), bytes.fromhex(d["nonce"])
        if addr:
            self.who[addr] = other
        if other == self.node:
            return other, None
        if len(theirs) != 32:
            raise ValueError("bad nonce")
        pair, nonces = ((self.node, other), mine + theirs) if dialed else ((other, self.node), theirs + mine)
        box = Secure(self.key, *pair, nonces, dialed)
        await ws.send(box.seal("", b"ok"))
        if box.open(await ws.recv()) != ("", b"ok"):
            raise ValueError("bad confirm")
        return other, box

    async def _talk(self, ws, dialed, addr=None):
        conn = other = voice = None
        if not dialed and self.waiting >= WAITING:
            return
        self.waiting += not dialed
        try:
            try:
                other, box = await asyncio.wait_for(self._greet(ws, dialed, addr), 10)
            finally:
                self.waiting -= not dialed
            if other == self.node:
                self.next_try[addr] = float("inf")  # 내 주소였음
                return
            self.outdated.discard(other)
            getattr(ws, "protocol", ws).max_message_size = MAX_FRAME
            # 서로 동시에 걸었으면 양쪽이 똑같이 고르도록, id가 작은 쪽이 건 연결만 남긴다
            dialer, old = (self.node if dialed else other), self.links.get(other)
            if old and old[1] != dialer and old[1] == min(self.node, other):
                return

            async def send(room, m):
                await ws.send(box.seal(room, m))
            conn = Conn(send)
            self.links[other] = (ws, dialer, conn)
            self.hub.add(conn)
            if old:  # 연결만 갈아타는 것이므로 그 앱 사람들의 접속 표시는 물려받는다
                conn.seen, old[2].seen = old[2].seen, set()
                await old[0].close()
            self.on_change(len(self.links))
            if hasattr(ws, "datagrams"):
                voice = asyncio.create_task(ws.datagrams(lambda d: self.on_call(other, d)))
            async for frame in ws:
                if conn.writer.done():
                    break
                try:
                    room, msg = box.open(frame)
                    if room == "audio":
                        self.on_audio(other, msg)
                    elif room == "call":
                        self.on_call(other, msg)
                    else:
                        self.hub.receive(conn, room, msg)
                except (ValueError, KeyError, TypeError, AttributeError) as e:
                    log.warning("무시한 메시지: %s", e)
        except Outdated as e:
            self.outdated.add(str(e))
        except Exception as e:  # 키가 다르거나(InvalidTag) 연결이 끊김
            log.info("연결 종료: %r", e)
        finally:
            if voice:
                voice.cancel()
            if conn:
                self.hub.remove(conn)
            if other and self.links.get(other, (None,))[0] is ws:
                del self.links[other]
                self.on_change(len(self.links))

    async def _beacon_loop(self):
        """같은 네트워크에 "나 여기 있어"를 알린다. 팀 키의 해시만 나가고 키는 안 나간다."""
        loop, me = asyncio.get_running_loop(), self

        class Beacon(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                try:
                    team, node, port = data.decode().split("|")[1:]
                    if team == me.team and node != me.node and node not in me.links and len(me.seeds) < 200:
                        me.seeds.add((addr[0], int(port)))
                except ValueError:
                    pass
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setblocking(False)
        try:
            s.bind(("", BEACON_PORT))
        except OSError as e:
            s.close()
            log.warning("자동 찾기 꺼짐: %s", e)
            return
        transport, _ = await loop.create_datagram_endpoint(Beacon, sock=s)
        try:
            while True:
                try:
                    transport.sendto(f"MN1|{self.team}|{self.node}|{self.port}".encode(), ("255.255.255.255", BEACON_PORT))
                except OSError:
                    pass
                await asyncio.sleep(3)
        finally:
            transport.close()
