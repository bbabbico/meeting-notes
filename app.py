"""회의록 앱. 창 + 이 PC 전용 웹서버(127.0.0.1) + P2P + 받아쓰기."""
import asyncio, base64, hmac, json, logging, logging.handlers, os, re, secrets, socket, sys, threading, time, urllib.parse, webbrowser
from contextlib import suppress
from pathlib import Path

import uvicorn
from pycrdt import Array, Map, XmlElement, XmlFragment, XmlText
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

import clean
import connect_ai
import session
from call import Calls
from lines import readable
from net import Internet
from recorder import Tiny, Whisper
from search import search
from sync import ROOM, Conn, Hub, Peers, make_invite, my_addresses, read_invite, team_id

HERE = Path(__file__).parent  # 설치된 앱에서는 읽기 전용 자료 폴더
# AppData가 아니라 홈 폴더: 스토어판 Claude는 AppData를 따로 보므로 MCP 서버가 server.json을 못 찾는다
HOME = Path(os.environ.get("MEETING_NOTES_DIR") or Path.home() / ".meeting-notes")
UI_PORT, PEER_PORT = int(os.environ.get("MEETING_NOTES_UI_PORT", 47600)), int(os.environ.get("MEETING_NOTES_PEER_PORT", 47602))
WANT = HOME / "want-model"  # 설치할 때 "모델 받기"를 고르면 설치 프로그램이 만들어 둔다
log = logging.getLogger("app")


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())  # 쓰는 중에 전원이 나가도 빈 파일이 남지 않게
    os.replace(tmp, path)


def read_config(path):
    """팀 열쇠가 들어 있어 잃으면 팀에 다시 못 들어간다. 깨졌으면 지난번 것을 쓴다."""
    for p in (path, path.with_suffix(".bak")):
        try:
            cfg = json.loads(p.read_text("utf-8"))
            if not (cfg["node"] and any(t["id"] == cfg["current"] and len(base64.urlsafe_b64decode(t["key"])) == 32 for t in cfg["teams"])):
                raise ValueError("팀을 찾을 수 없음")
            return cfg
        except FileNotFoundError:
            continue
        except Exception:
            log.exception("설정을 읽을 수 없음: %s", p)
            with suppress(OSError):
                os.replace(p, p.with_suffix(f".broken{int(time.time())}"))
    return None


def xml_text(node, depth=0) -> str:
    """문서(ProseMirror XML)를 AI가 읽을 글로. 서식은 버리고 제목/목록 표시만 남긴다."""
    if isinstance(node, XmlText):
        return "".join(t for t, _ in node.diff() if isinstance(t, str))
    tag = node.tag if isinstance(node, XmlElement) else ""
    kids = [xml_text(c, depth + (tag == "blockGroup")) for c in node.children]
    if tag in ("blockGroup", "blockContainer", "", "table"):
        return "\n".join(k for k in kids if k.strip())
    if tag == "tableRow":
        return "| " + " | ".join(k.replace("\n", " ") for k in kids) + " |"
    text = "".join(kids)
    if tag == "heading":
        return "#" * int(float(node.attributes.get("level") or 1)) + " " + text
    if tag == "checkListItem":
        return "  " * (depth - 1) + ("- [x] " if str(node.attributes.get("checked")).lower() == "true" else "- [ ] ") + text
    return "  " * (depth - 1) + "- " + text if tag.endswith("ListItem") else text


class App:
    def __init__(self):
        HOME.mkdir(parents=True, exist_ok=True)
        self.cfg_path, self.token = HOME / "config.json", secrets.token_urlsafe(24)
        self.cfg = read_config(self.cfg_path)
        if not self.cfg:
            self.cfg = {"node": secrets.token_hex(8), "teams": [self._team("내 회의록")]}
            self.cfg["current"] = self.cfg["teams"][0]["id"]
        if "net_secret" not in self.cfg:
            self.cfg["net_secret"] = Internet.new_secret().hex()
        self.save_config()
        self.hub = self.peers = self.peer_task = self.ai_timer = self.blinked = None
        models = HERE / "models" if (HERE / "models").exists() else HOME / "models"
        models.mkdir(exist_ok=True)
        self.model_ = Whisper(models)
        self.engines = {"tiny": Tiny(HERE / "engines" / "tiny"), "whisper": self.model_}
        self.calls = Calls(self, my_addresses)
        self.listen = self.work = None  # 이 PC가 듣는 회의 / 이 PC의 모델로 받아쓰는 회의
        self.loop, self.quit = None, None
        self.window = self.tray = None
        self.model = {"state": "ready" if self.model_.path.exists() else "missing"}

    @staticmethod
    def _team(name, key=None, addrs=(), net=None):
        key = key or base64.urlsafe_b64encode(os.urandom(32)).decode()
        return {"id": team_id(key), "name": name, "key": key, "seeds": list(addrs), "net": [net] if net else []}

    def save_config(self):
        write_json(self.cfg_path, self.cfg)
        write_json(self.cfg_path.with_suffix(".bak"), self.cfg)

    def _threadsafe(self, fn):
        return lambda *a: self.loop.call_soon_threadsafe(fn, *a)

    @property
    def team(self):
        return next(t for t in self.cfg["teams"] if t["id"] == self.cfg["current"])

    @property
    def local(self):
        return self.hub.doc("local").get("s", type=Map)

    # --- 팀 ---
    async def open_team(self):
        await self.close_team()
        t = self.team
        self.hub, self.texts = Hub(HOME / "teams" / t["id"]), {}
        self.local["peers"] = 0
        self.local["model"] = self.model
        self.local["node"] = self.cfg["node"]
        internet = self.cfg.get("internet", True) and not os.environ.get("MEETING_NOTES_NO_INTERNET")
        net = Internet(bytes.fromhex(self.cfg["net_secret"]), self.cfg.get("relay")) if internet else None
        self.peers = Peers(self.hub, t["key"], self.cfg["node"], PEER_PORT, t["seeds"],
                           on_change=self.on_links, on_audio=lambda node, msg: session.receive(self, node, msg), on_call=self.calls.receive,
                           beacon=not os.environ.get("MEETING_NOTES_NO_BEACON"), net=net, net_seeds=t.get("net", []))
        self.peer_task = asyncio.create_task(self._run_peers(self.peers, self.hub))
        self.keepers = [asyncio.create_task(self.hub.housekeeping()), asyncio.create_task(self._watch_net(self.peers))]

    async def _watch_net(self, peers):
        """누구와 어떤 길로 이어졌는지, 어느 중계 서버를 쓰는지 화면에 알린다."""
        while True:
            self.show(routes=peers.routes(), net={"on": bool(peers.net), "relay": peers.net and peers.net.relay, "outdated": len(peers.outdated - peers.links.keys())})
            await asyncio.sleep(2)

    async def _run_peers(self, peers, hub):
        try:
            await peers.run()
        except OSError as e:  # 포트가 막혀 있어도 혼자 쓰는 데는 지장 없게
            log.error("다른 앱과 연결할 수 없음: %s", e)
            hub.doc("local").get("s", type=Map)["offline"] = "다른 PC와 연결하는 통로를 열 수 없어요. 앱을 껐다 켜 보세요."

    async def close_team(self):
        if self.work:
            self.work.close()
        self.calls.switch(False)
        if self.hub:
            tasks = [self.peer_task, *self.keepers]
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.hub.save()

    # --- 받아쓰기 ---
    def set_model(self, **state):
        if state != self.model:
            self.model = state
            self.local["model"] = state

    async def get_model(self):
        self.set_model(state="downloading", percent=0)
        try:
            await asyncio.to_thread(self.model_.download, self._threadsafe(
                lambda p: self.model["state"] == "downloading" and self.set_model(state="downloading", percent=p)))
            self.set_model(state="ready")
            WANT.unlink(missing_ok=True)
            await asyncio.to_thread(self.model_.load)
        except Exception:
            log.exception("모델 받기 실패")
            self.set_model(state="missing", error="내려받지 못했어요. 인터넷 연결과 남은 저장 공간(2GB)을 확인하고 다시 눌러 주세요.")

    def show(self, **values):
        for k, v in values.items():
            if self.local.get(k) != v:
                self.local[k] = v

    def on_links(self, count):
        self.show(peers=count)
        if self.work and not self.link_to(self.work.node):
            self.work.close()  # 듣던 PC와 끊겼다. 다시 연결되면 그쪽이 이어서 보낸다

    def listeners(self, page):
        """이 회의에 받아쓰기, 통화, 채팅으로 들어와 있는 사람 수"""
        part = lambda s, k: s[k] if isinstance(s, dict) and isinstance(s.get(k), dict) else {}
        states = self.hub.aware["workspace"].states.values()
        return len({str(part(s, "user").get("id")) for s in states if part(s, "user") and
                    page in (part(s, "now").get("rec"), part(s, "now").get("call"), part(s, "said").get("page"))})

    def link_to(self, node):
        return self if node == self.cfg["node"] else self.peers.link_to(node)

    def send_audio(self, node, msg):
        if node == self.cfg["node"]:
            session.receive(self, node, msg)
        else:
            self.peers.send_audio(node, msg)

    # --- 찾기 ---
    async def find(self, query):
        hub, rows = self.hub, []
        for p in self.pages():
            id, version = p["meeting_id"], self.hub.version.get(p["meeting_id"], 0)
            if self.texts.get(id, (None,))[0] != version:
                doc = hub.doc(id)
                lines = readable(*(doc.get(n, type=t).to_py() for n, t in (("transcript", Array), ("hidden", Map), ("edits", Map))))
                self.texts[id] = version, xml_text(doc.get("doc", type=XmlFragment)), [{"k": l.get("k"), "who": l.get("who"), "at": l["at"], "text": l["text"]} for l in lines]
                await asyncio.sleep(0)  # 회의가 많아도 그동안 편집과 통화가 멈추지 않게
            rows.append({"id": id, "title": p["title"], "group": p["group"], "created": p["created"], "notes": self.texts[id][1], "lines": self.texts[id][2]})
        return await asyncio.to_thread(search, rows, query)

    # --- 알림 ---
    def notify(self, title, text, page):
        """다른 창을 보고 있을 때만 윈도우 알림을 띄운다. 누르면 앱이 그 회의를 연다."""
        if self.looking():
            return False
        import clr
        clr.AddReference("System.Windows.Forms")
        from System import Action
        from System.Windows.Forms import FormWindowState, NotifyIcon, ToolTipIcon
        form = self.window.native

        def open_page(*_):
            if form.WindowState == FormWindowState.Minimized:
                form.WindowState = FormWindowState.Normal
            form.Activate()
            self.loop.call_soon_threadsafe(self.show_page, self.tray_page)

        def show():
            if not self.tray:
                self.tray = NotifyIcon()
                self.tray.Icon, self.tray.Text = form.Icon, "회의록"
                self.tray.BalloonTipClicked += open_page
                self.tray.Click += open_page
                form.FormClosed += lambda *_: self.tray.Dispose()
            self.tray_page, self.tray.Visible = page, True
            self.tray.ShowBalloonTip(8000, title, text, getattr(ToolTipIcon, "None"))
        form.BeginInvoke(Action(show))
        self.blink(again=True)  # 집중 모드로 알림이 막혀도 작업 표시줄은 깜빡인다
        return True

    def blink(self, again=False):
        """작업 표시줄의 앱 단추를 몇 번 깜빡이고 색을 남겨 둔다. 말이 이어질 때마다 깜빡이면 성가시므로, 앱을 다시 볼 때까지 한 번만."""
        if self.looking() or self.blinked and not again:
            return
        import ctypes
        from ctypes import wintypes as w
        from System import Action
        form, first, self.blinked = self.window.native, self.blinked is None, True

        class Info(ctypes.Structure):
            _fields_ = [("size", w.UINT), ("hwnd", w.HWND), ("flags", w.DWORD), ("count", w.UINT), ("every", w.DWORD)]

        def show():
            if first:
                form.Activated += lambda *_: setattr(self, "blinked", False)
                form.Resize += lambda *_: setattr(self, "blinked", False)  # 내렸다 바로 올리면 Activated가 안 온다
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(Info(ctypes.sizeof(Info), form.Handle.ToInt64(), 2, 4, 0)))  # 2 = 작업 표시줄만
        form.BeginInvoke(Action(show))

    def looking(self):
        """앱 창이 맨 앞인가. 화면의 document.hasFocus()는 창을 내렸다 올리면 틀리므로 윈도우에 묻는다. 창이 없으면 알릴 곳도 없으니 참."""
        import ctypes
        from ctypes import wintypes as w
        if not self.window or not self.window.native:
            return True
        user32, hwnd = ctypes.windll.user32, self.window.native.Handle.ToInt64()
        user32.GetForegroundWindow.restype = w.HWND
        return user32.GetForegroundWindow() == hwnd and not user32.IsIconic(w.HWND(hwnd))  # 막 내린 창도 한동안 맨 앞이라고 나온다

    def show_page(self, page):
        self.local["goto"] = page

    # --- AI ---
    def ai(self, request, page, act, seconds, edit=True):
        """누구의 AI가 무엇을 하는지 팀에 보여준다. edit이면 문서 위에도 띄운다. 끝났다는 신호가 없을 수 있어 seconds 뒤 지운다."""
        raw = urllib.parse.unquote(request.headers.get("x-ai", ""))
        name = "클로드" if "claude" in raw.lower() else "GPT" if re.search("codex|openai|chatgpt", raw, re.I) else raw[:20] or "AI"
        if self.ai_timer:
            self.ai_timer.cancel()
        self.local["ai"] = {"name": name, "page": page, "act": act, "edit": edit}
        self.ai_timer = self.loop.call_later(seconds, lambda: self.local.update({"ai": None}))
        return name

    def pages(self):
        pages = clean.pages(self.hub.doc("workspace").get("pages", type=Map).to_py())
        names = clean.groups(self.hub.doc("workspace").get("groups", type=Map).to_py())
        rows = [{"meeting_id": i, "title": p.get("title") or "제목 없음", "created": p.get("created", 0),
                 "group": (names.get(p.get("group")) or {}).get("name", "")}
                for i, p in pages.items() if not p["trashed"]]
        return sorted(rows, key=lambda r: -r["created"])


app = App()
fmt = lambda ms, f="%Y-%m-%d %H:%M": time.strftime(f, time.localtime(ms / 1000))


def api(fn):
    async def wrapped(request):
        # 쿠키(우리 창) 또는 헤더(MCP)에 토큰이 없으면 거절: 다른 웹사이트가 127.0.0.1로 찔러도 안 열린다
        given = request.headers.get("x-token") or request.cookies.get("mn") or ""
        if not hmac.compare_digest(given.encode(), app.token.encode()):
            return JSONResponse({"error": "권한이 없어요"}, 403)
        try:
            return JSONResponse(await fn(request, await request.json() if request.method == "POST" else request.query_params))
        except (ValueError, KeyError, RuntimeError) as e:
            return JSONResponse({"error": str(e)}, 400)
        except Exception:
            log.exception("요청 처리 실패: %s", request.url.path)
            return JSONResponse({"error": "처리하지 못했어요. 앱을 껐다 켜 보세요."}, 500)
    return wrapped


@api
async def state(_, q):
    t = app.team
    return {"teams": [{"id": x["id"], "name": x["name"]} for x in app.cfg["teams"]], "current": t["id"],
            "invite": make_invite(t["key"], t["name"], my_addresses(), PEER_PORT, app.peers.net and app.peers.net.id),
            "internet": bool(app.peers.net)}


@api
async def team(_, b):
    if not b.get("rename") and app.listen and not app.listen.task.done():
        raise ValueError("받아쓰기를 먼저 멈춰 주세요")
    if b.get("code"):
        d = read_invite(b["code"])
        t = app._team(d["name"], d["key"], d["addrs"], d["net"])
        old = next((x for x in app.cfg["teams"] if x["id"] == t["id"]), None)
        if old:
            old["seeds"] = [list(s) for s in {tuple(s) for s in old["seeds"] + t["seeds"]}]
            old["net"] = list({*old.get("net", []), *t["net"]})
        else:
            app.cfg["teams"].append(t)
        target = t["id"]
    elif b.get("leave"):
        nodes = app.hub.doc("workspace").get("nodes", type=Map)
        if app.cfg["node"] in nodes:
            del nodes[app.cfg["node"]]  # 남은 사람들의 앱이 나를 찾지 않게 알리고 끊는다
            await asyncio.sleep(.5)
        app.cfg["teams"].remove(app.team)
        if not app.cfg["teams"]:
            app.cfg["teams"].append(app._team("내 회의록"))
        target = app.cfg["teams"][0]["id"]  # 받은 회의 파일은 지우지 않는다. 다시 초대받으면 그대로 이어진다
    elif "internet" in b:
        app.cfg["internet"], target = bool(b["internet"]), app.team["id"]
    elif b.get("rename"):
        app.team["name"], target = str(b["rename"])[:60], None
    else:
        target = b["id"]
        if all(x["id"] != target for x in app.cfg["teams"]):
            raise ValueError("없는 팀이에요")
    if target:
        app.cfg["current"] = target
    app.save_config()
    if target:
        await app.open_team()
    return {"ok": True}


@api
async def record(_, b):
    if b["on"]:
        if not any(p["meeting_id"] == b["page"] for p in app.pages()):
            raise ValueError("없는 회의예요")
        if app.listen and not app.listen.task.done():
            if not b.get("replace"):
                raise ValueError("이미 받아쓰는 중이에요")
            app.listen.stop()  # 앞 회의의 마지막 말까지 적고 넘어간다
            await asyncio.wait([app.listen.task], timeout=30)
            if not app.listen.task.done():
                raise ValueError("앞 회의를 아직 마무리하는 중이에요. 잠시 뒤 다시 눌러 주세요")
        check_worker(b["engine"], b["worker"])
        app.listen = session.Listen(app, b["page"], {"mic": str(b["name"]), "pc": "외부"}, b["engine"], b["worker"], mic=b.get("mic", True), pc=bool(b["pc"]))
    elif app.listen:
        app.listen.stop()
    return {"ok": True}


def check_worker(engine, node):
    if engine not in app.engines:
        raise ValueError("없는 모델이에요")
    if node == app.cfg["node"]:
        if engine == "whisper" and app.model["state"] != "ready":
            raise ValueError("이 PC에는 Whisper가 없어요")
    elif not app.peers.link_to(node):
        raise ValueError("그 PC와 연결되어 있지 않아요")


@api
async def switch(_, b):
    if b["track"] not in ("mic", "pc"):
        raise ValueError("없는 소리예요")
    if app.listen and not app.listen.task.done():
        await asyncio.to_thread(app.listen.switch, b["track"], bool(b["on"]))
    return {"ok": True}


@api
async def call(_, b):
    if b["do"] == "open":
        return await app.calls.open(b["node"])
    if b["do"] == "signal":
        app.calls.signal(b["node"], b["data"])
    elif b["do"] == "close":
        app.calls.close(b["node"])
    else:
        app.calls.switch(b["do"] == "on")
        if app.listen and not app.listen.task.done():
            await asyncio.to_thread(app.listen.switch, "pc", app.listen.pc)
    return {"ok": True}


@api
async def worker(_, b):
    check_worker(b["engine"], b["worker"])
    if app.listen and not app.listen.task.done():
        app.listen.move(b["engine"], b["worker"])
    return {"ok": True}


@api
async def find(_, b):
    return await app.find(str(b["q"]))


@api
async def notify(_, b):
    return {"away": app.notify(str(b["title"])[:60], str(b["text"])[:200], str(b["page"]))}


@api
async def blink(_, b):
    app.blink()
    return {"ok": True}


@api
async def model(_, b):
    if app.model["state"] == "missing":
        app.model_task = asyncio.create_task(app.get_model())
    return {"ok": True}


@api
async def connect(_, b):
    return {"results": await asyncio.to_thread(connect_ai.connect)}


@api
async def ai_meetings(request, q):
    return [{**p, "created": fmt(p["created"])} for p in app.pages()[:100]]


@api
async def ai_meeting(request, q):
    pages, current = app.pages(), app.local.get("viewing")
    want = q.get("id") or (current if any(p["meeting_id"] == current for p in pages) else None) or (pages and pages[0]["meeting_id"])
    page = next((p for p in pages if p["meeting_id"] == want), None)
    if not page:
        raise ValueError("회의를 찾을 수 없어요")
    doc = app.hub.doc(want)
    said = readable(*(doc.get(n, type=t).to_py() for n, t in (("transcript", Array), ("hidden", Map), ("edits", Map))))
    flat = lambda s: " ".join(str(s).split())  # 채팅에 줄바꿈을 넣어 남이 한 말처럼 꾸미지 못하게
    lines = [f"[{fmt(x['at'], '%H:%M')}] {flat(x['who']) + (' (채팅)' if x.get('src') == 'chat' else '') + ': ' if x.get('who') else ''}{flat(x['text'])}" for x in said]
    rec = app.local.get("rec") or {}
    if q.get("purpose") == "read":
        app.ai(request, want, "읽는 중", 15, edit=False)
    else:
        app.ai(request, want, "정리하는 중", 180)
    return {**page, "created": fmt(page["created"]), "still_recording": rec.get("page") == want and bool(rec.get("state")),
            "notes": xml_text(doc.get("doc", type=XmlFragment)), "transcript": "\n".join(lines)}


@api
async def ai_summary(request, b):
    page, md = b["id"], str(b["markdown"]).strip()
    if not any(p["meeting_id"] == page for p in app.pages()):
        raise ValueError("회의를 찾을 수 없어요. get_meeting이 준 meeting_id를 쓰세요")
    if not md or len(md) > 200_000:
        raise ValueError("정리본이 비었거나 너무 길어요")
    name = app.ai(request, page, "문서에 쓰는 중", 30)
    # 마크다운 -> 문서 변환은 편집기가 가장 정확하므로 창에 맡기고, 창이 처리하면 지워진다
    inbox, key = app.hub.doc("local").get("inbox", type=Map), secrets.token_hex(6)
    inbox[key] = {"page": page, "markdown": md, "ai": name}
    try:
        for _ in range(200):
            await asyncio.sleep(.1)
            if key not in inbox:
                break
        else:
            del inbox[key]
            raise ValueError("앱 창이 응답하지 않아 저장하지 못했어요")
    finally:
        app.ai(request, page, "문서에 쓰는 중", 3)  # 순식간에 끝나도 사람이 알아볼 만큼은 보이게
    return {"ok": True}


async def ws(sock):
    room, origin = sock.path_params["room"], urllib.parse.urlsplit(sock.headers.get("origin", "")).netloc
    ok = hmac.compare_digest((sock.cookies.get("mn") or "").encode(), app.token.encode())
    if not ok or origin != sock.headers.get("host") or not ROOM.fullmatch(room):
        return await sock.close(4403)
    await sock.accept()
    hub = app.hub

    async def send(_, msg):
        await sock.send_bytes(msg)
    conn = Conn(send, room)
    hub.add(conn)
    try:
        while not conn.writer.done() and hub is app.hub:
            hub.receive(conn, room, await sock.receive_bytes())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.remove(conn)
        with suppress(RuntimeError, WebSocketDisconnect):
            await sock.close()


async def index(request):
    if "k" in request.query_params:
        r = RedirectResponse("/")
        if hmac.compare_digest(request.query_params["k"].encode(), app.token.encode()):
            r.set_cookie("mn", app.token, httponly=True, samesite="strict")
        return r
    return await StaticFiles(directory=HERE / "web/dist").get_response("index.html", request.scope)


# 바깥 그림을 막는다: 그림 주소에 회의 내용을 실어 밖으로 빼내는 수법(특히 AI가 속았을 때)이 통하지 않게
CSP = b"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws://127.0.0.1:*; frame-ancestors 'none'"


def with_headers(inner):
    async def asgi(scope, receive, send):
        async def send2(m):
            if m["type"] == "http.response.start":
                m["headers"] = [*m["headers"], (b"content-security-policy", CSP), (b"cache-control", b"no-cache")]
            await send(m)
        await inner(scope, receive, send2)
    return asgi


web = with_headers(Starlette(routes=[
    Route("/", index), WebSocketRoute("/ws/{room}", ws),
    Route("/api/state", state), Route("/api/team", team, methods=["POST"]),
    Route("/api/record", record, methods=["POST"]), Route("/api/find", find, methods=["POST"]), Route("/api/notify", notify, methods=["POST"]), Route("/api/blink", blink, methods=["POST"]), Route("/api/call", call, methods=["POST"]), Route("/api/switch", switch, methods=["POST"]), Route("/api/worker", worker, methods=["POST"]), Route("/api/model", model, methods=["POST"]), Route("/api/connect-ai", connect, methods=["POST"]),
    Route("/api/ai/meetings", ai_meetings), Route("/api/ai/meeting", ai_meeting),
    Route("/api/ai/summary", ai_summary, methods=["POST"]),
    Mount("/", StaticFiles(directory=HERE / "web/dist", check_dir=False)),
]))


async def main(sock, ready):
    app.loop, app.quit = asyncio.get_running_loop(), asyncio.Event()
    await app.open_team()
    server = uvicorn.Server(uvicorn.Config(web, log_config=None, lifespan="off", ws_max_size=64 * 2**20, timeout_graceful_shutdown=1))
    serving = asyncio.create_task(server.serve(sockets=[sock]))
    write_json(HOME / "server.json", {"port": UI_PORT, "token": app.token})
    threading.Thread(target=lambda: suppress_all(app.engines["tiny"].load), daemon=True).start()
    if app.model["state"] == "missing" and WANT.exists():
        app.model_task = asyncio.create_task(app.get_model())
    ready.set()
    await app.quit.wait()
    if app.listen:
        app.listen.stop()  # 마지막에 한 말까지 적고 끝낸다
        await asyncio.wait([app.listen.task], timeout=60)
    await asyncio.sleep(0)
    (HOME / "server.json").unlink(missing_ok=True)
    await app.close_team()
    server.should_exit = True
    await serving


def open_link(url, *_, open=webbrowser.open, **__):
    """문서 속 링크는 웹과 메일만 연다. ms-settings: 같은 주소는 윈도우 프로그램을 실행시킬 수 있다."""
    if urllib.parse.urlsplit(url).scheme.lower() in ("http", "https", "mailto"):
        return open(url)
    log.warning("열지 않은 링크: %.100r", url)
    return False


def suppress_all(fn):
    try:
        fn()
    except Exception:
        log.exception("모델 준비 실패")


def alert(text):
    import ctypes
    ctypes.windll.user32.MessageBoxW(0, text, "회의록", 0x40)


def run():
    if "--disconnect-ai" in sys.argv:  # 제거 프로그램이 부른다
        connect_ai.connect(entry=None)
        return
    HOME.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s",
                        handlers=[logging.handlers.RotatingFileHandler(HOME / "app.log", maxBytes=2**20, backupCount=1, encoding="utf-8")])
    for noisy in ("websockets", "uvicorn", "httpx2", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    sock = socket.socket()
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", UI_PORT))
    except OSError:
        return alert("회의록 앱이 이미 켜져 있어요.")
    ready = threading.Event()

    def serve():
        try:
            asyncio.run(main(sock, ready))
        except Exception:
            log.exception("앱이 멈춤")
            if not ready.is_set():
                alert(f"앱을 켜지 못했어요. 이 파일을 보내 주시면 원인을 찾을 수 있어요.\n{HOME / 'app.log'}")
                os._exit(1)
    thread = threading.Thread(target=serve)
    thread.start()
    ready.wait()
    url = f"http://127.0.0.1:{UI_PORT}/?k={app.token}"
    if "--no-window" in sys.argv:  # 테스트용
        print(url, flush=True)
        thread.join()
        return
    # 창을 내려 두면 5분 뒤부터 타이머가 느려져 팀원에게 나갔다 들어온 것처럼 보인다
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = " ".join(filter(None, [os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"),
        "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"]))
    import webview
    webbrowser.open = open_link  # pywebview가 새 창 링크를 여기로 넘긴다
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    app.window = webview.create_window("회의록", url, width=1280, height=820, min_size=(760, 520), text_select=True)
    webview.start(private_mode=False, storage_path=str(HOME / "webview"))
    app.loop.call_soon_threadsafe(app.quit.set)
    thread.join()


if __name__ == "__main__":
    run()
