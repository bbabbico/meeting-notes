"""팀원의 앱이 적은 값을 믿기 전에 거른다. 잘못된 값 하나 때문에 모두의 앱이 멎지 않게.
화면 쪽의 같은 일은 web/src/clean.js가 한다."""
import math
import re

ID = re.compile(r"[a-z0-9]{12}")


def number(v, default=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else default


def text(v, default=""):
    return v if isinstance(v, str) else default


def _dicts(raw):
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def pages(raw) -> dict:
    return {k: {"title": text(p.get("title")), "created": min(max(number(p.get("created")), 0), 4e12), "trashed": bool(p.get("trashed")), "group": text(p.get("group"))}
            for k, p in _dicts(raw).items() if ID.fullmatch(k)}


def groups(raw) -> dict:
    return {k: {"name": text(g.get("name"), "이름 없는 그룹")} for k, g in _dicts(raw).items()}


def lines(raw) -> list[dict]:
    return [{**l, "at": l["at"], "end": number(l.get("end"), l["at"]), "who": text(l.get("who")), "k": text(l.get("k")) or None, "src": text(l.get("src"), "mic"), "lv": number(l.get("lv"))}
            for l in raw if isinstance(l, dict) and isinstance(l.get("text"), str) and 0 <= number(l.get("at"), -1) < 4e12]


def edits(raw) -> dict:
    return {k: {"text": e["text"], "who": text(e.get("who")), "with": [w for w in e["with"] if isinstance(w, str)] if isinstance(e.get("with"), list) else []}
            for k, e in _dicts(raw).items() if isinstance(e.get("text"), str)}


def nodes(raw) -> dict:
    out = {}
    for k, n in list(_dicts(raw).items())[:500]:
        port, addrs = number(n.get("port")), n.get("addrs")
        out[k] = {"addrs": [(a, int(port)) for a in addrs[:20] if isinstance(a, str) and len(a) < 100] if isinstance(addrs, list) and 0 < port < 65536 else [],
                  "net": text(n.get("net"))[:100]}
    return out


if __name__ == "__main__":
    junk = {"a" * 12: None, "b" * 12: 5, "c" * 12: {"title": 5, "created": "x"}, "짧음": {"title": "x"}, "d" * 12: {"title": "좋음", "created": 1e3, "group": "g"}, "e" * 12: {"created": float("nan")}}
    assert list(pages(junk)) == ["c" * 12, "d" * 12, "e" * 12] and pages(junk)["d" * 12]["title"] == "좋음" and pages(junk)["e" * 12]["created"] == 0
    assert groups({"g": {}, "h": None})["g"]["name"] and list(groups({"h": []})) == []
    assert [l["text"] for l in lines(["x", None, {"at": 1}, {"text": 5, "at": 1}, {"text": "a", "at": "x"}, {"text": "b", "at": 1, "who": 3, "k": []}, {"text": "c", "at": float("inf")}])] == ["b"]
    assert edits({"a": None, "b": {"text": None}, "c": {"text": "x", "with": 5}}) == {"c": {"text": "x", "who": "", "with": []}}
    assert nodes({"a": None, "b": {"addrs": 5}, "c": {"addrs": ["1.2.3.4", 5], "port": "x"}, "d": {"addrs": ["1.2.3.4", 5], "port": 80.0}})["d"]["addrs"] == [("1.2.3.4", 80)]
    print("clean OK")
