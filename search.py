"""회의 찾기. 제목, 문서, 받아쓴 말에서 찾는다. 띄어쓰기는 무시한다(받아쓰기의 띄어쓰기는 들쭉날쭉하다)."""
import re

HITS = 3  # 회의 하나에서 보여줄 줄 수


def patterns(query: str) -> list[re.Pattern]:
    return [re.compile(r"\s*".join(map(re.escape, w)), re.I) for w in query[:100].split()[:8]]


def cut(text: str, m: re.Match) -> list[str]:
    """[앞, 찾은 말, 뒤]. 앞뒤는 알아볼 만큼만."""
    a, b = m.span()
    before, after = text[max(0, a - 14):a], text[b:b + 50]
    return [("…" if a > 14 else "") + before.replace("\n", " "), m[0].replace("\n", " "), after.replace("\n", " ") + ("…" if len(text) > b + 50 else "")]


def search(meetings: list[dict], query: str) -> list[dict]:
    """meetings = [{id, title, group, created, notes, lines: [{k, who, at, text}]}]. 낱말이 모두 들어 있는 회의를 최근 순으로."""
    words, out = patterns(query), []
    if not words:
        return out
    for m in meetings:
        found, hits = [False] * len(words), []
        title = [w.search(m["title"]) for w in words]
        rows = [{"kind": "note", "text": t} for t in m["notes"].split("\n")] + [{"kind": "said", **l} for l in m["lines"]]
        for row in rows:
            got = [w.search(row["text"]) for w in words]
            n = sum(map(bool, got))
            if n:
                found = [f or bool(g) for f, g in zip(found, got)]
                first = min((g for g in got if g), key=lambda g: g.start())
                hits.append((-n, len(hits), {**{k: row.get(k) for k in ("kind", "k", "who", "at")}, "cut": cut(row["text"], first)}))
        if all(f or t or w.search(m.get("group", "")) for f, t, w in zip(found, title, words)):
            best = next((t for t in title if t), None)
            out.append({"id": m["id"], "created": m["created"], "title": [m["title"][:best.start()], best[0], m["title"][best.end():]] if best else [m["title"], "", ""],
                        "hits": [h for *_, h in sorted(hits)[:HITS]], "more": max(0, len(hits) - HITS)})
    return sorted(out, key=lambda r: -r["created"])


if __name__ == "__main__":
    line = lambda k, text, who="민수": {"k": k, "who": who, "at": 1, "text": text}
    M = [{"id": "a", "group": "운영팀", "title": "주간 회의", "created": 1, "notes": "# 안건\n예산 초안 공유", "lines": [line("1", "예산은 십 퍼센트 줄여요"), line("2", "네")]},
         {"id": "b", "title": "분기 예산 검토", "created": 2, "notes": "", "lines": [line("3", "디자인 시 안은 다음 주에"), line("4", "API (v2) 연동")]},
         {"id": "c", "title": "주간회의", "created": 3, "notes": "", "lines": []}]
    ids = lambda q: [r["id"] for r in search(M, q)]
    assert ids("예산") == ["b", "a"] and ids("주간회의") == ids("주간 회의") == ["c", "a"]   # 띄어쓰기가 달라도
    assert ids("디자인 시안") == ["b"] and ids("예산 퍼센트") == ["a"] and ids("예산 없는말") == []
    assert ids("api (v2)") == ["b"] and ids("") == ids("  ") == [] and ids(".*") == []
    assert ids("운영팀") == ids("운영 예산") == ["a"]                                            # 그룹 이름으로도
    r = search(M, "예산")
    assert r[0]["title"] == ["분기 ", "예산", " 검토"] and r[1]["hits"][0]["kind"] == "note" and r[1]["hits"][1]["k"] == "1"
    assert search(M, "예산 퍼센트")[0]["hits"][0]["k"] == "1"                                # 낱말이 많이 든 줄부터
    print("search OK")
