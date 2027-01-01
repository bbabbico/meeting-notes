"""설치된 AI 데스크탑 앱 설정에 우리 MCP 서버를 등록. 기존 설정은 백업하고 나머지는 그대로 둔다."""
import json, os, re, shutil, sys, time, tomllib
from pathlib import Path

NAME = "meeting-notes"
if getattr(sys, "frozen", False):  # 설치된 앱
    ENTRY = {"command": str(Path(sys.executable).with_name("meeting-notes-mcp.exe")), "args": []}
else:
    ENTRY = {"command": str(Path(sys.executable).with_name("python.exe")), "args": [str(Path(__file__).with_name("mcp_server.py"))]}


def _write(path: Path, text: str):
    shutil.copy2(path, path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)


def claude(path: Path, entry):
    cfg = json.loads(path.read_text("utf-8-sig") or "{}")
    servers = cfg.get("mcpServers", {})
    if servers.get(NAME) == entry:
        return
    servers.pop(NAME, None)
    if entry:
        servers[NAME] = entry
    _write(path, json.dumps({**cfg, "mcpServers": servers}, ensure_ascii=False, indent=2))


def codex(path: Path, entry):
    text = path.read_text("utf-8-sig")
    if tomllib.loads(text).get("mcp_servers", {}).get(NAME) == entry:
        return
    text = re.sub(rf"(?ms)^\[mcp_servers\.{NAME}\]\n.*?(?=^\[|\Z)", "", text).rstrip() + "\n"
    if entry:
        text += f"\n[mcp_servers.{NAME}]\n" + "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in entry.items())
    new, old = tomllib.loads(text), tomllib.loads(path.read_text("utf-8-sig"))
    assert new.setdefault("mcp_servers", {}).pop(NAME, None) == entry
    old.setdefault("mcp_servers", {}).pop(NAME, None)
    assert new == old
    _write(path, text)


def connect(roaming=None, local=None, home=None, entry=ENTRY) -> list[dict]:
    """entry=None이면 등록을 지운다(앱 제거 때)."""
    roaming, local = Path(roaming or os.environ["APPDATA"]), Path(local or os.environ["LOCALAPPDATA"])
    home, out = Path(home or Path.home()), []
    found = [("Claude", claude, p) for p in [roaming / "Claude/claude_desktop_config.json",
             *local.glob("Packages/Claude_*/LocalCache/Roaming/Claude/claude_desktop_config.json")]]
    for app, fn, path in [*found, ("ChatGPT", codex, home / ".codex/config.toml")]:
        if not path.exists():
            continue
        try:
            fn(path, entry)
            out.append({"app": app, "ok": True})
        except Exception as e:  # 설정 파일이 예상과 다르면 손대지 않는다
            out.append({"app": app, "ok": False, "error": str(e) or type(e).__name__})
    return list({r["app"]: r for r in sorted(out, key=lambda r: r["ok"])}.values())


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "Claude").mkdir(); (d / ".codex").mkdir()
        c, x = d / "Claude/claude_desktop_config.json", d / ".codex/config.toml"
        c.write_text('{"preferences": {"가": 1}, "mcpServers": {"other": {"command": "x"}}}', "utf-8")
        x.write_text('model = "m"\n[mcp_servers.meeting-notes]\ncommand = "old"\n\n[mcp_servers.other]\ncommand = "x"\n', "utf-8")
        for _ in range(2):
            assert all(r["ok"] for r in connect(d, d / "none", d)), connect(d, d / "none", d)
        j, t = json.loads(c.read_text("utf-8")), tomllib.loads(x.read_text("utf-8"))
        assert j["preferences"] == {"가": 1} and set(j["mcpServers"]) == {"other", NAME}
        assert t["model"] == "m" and t["mcp_servers"]["other"] == {"command": "x"} and t["mcp_servers"][NAME]== ENTRY
        assert len(list(d.rglob("*.bak-*"))) == 2
        connect(d, d / "none", d, entry=None)
        assert set(json.loads(c.read_text("utf-8"))["mcpServers"]) == set(tomllib.loads(x.read_text("utf-8"))["mcp_servers"]) == {"other"}
        c.write_text("{broken", "utf-8")
        assert [r["ok"] for r in connect(d, d / "none", d) if r["app"] == "Claude"] == [False] and c.read_text() == "{broken"
    print("connect OK")
