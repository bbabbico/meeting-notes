"""받아쓴 줄 다루기. 여러 PC가 함께 받아쓸 때 같은 말이 두 번 나오지 않게 한다.

줄 = {at, end: 말한 시각(ms), text, who, k: "세션:트랙:위치", src: mic|pc, lv: 소리 크기}
숨길 줄의 k는 문서의 hidden 맵에 적는다. 각 PC는 자기 줄만 숨기므로 서로 부딪히지 않는다.
"""
import re
from difflib import SequenceMatcher

import clean

NEAR = 2500  # PC마다 시계가 조금 다르고, 화상회의로 들린 말은 늦게 온다


def plain(s):
    return re.sub(r"[\W_]", "", s.lower())


def covered(text, others) -> float:
    """text가 others에 얼마나 들어 있나. 받아쓰기가 조금씩 달라도 되게 두 글자 이상 겹친 것만 센다."""
    if len(text) < 4:
        return float(any(text == o for o in others))
    blocks = SequenceMatcher(None, text, "".join(others), autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size > 1) / len(text)


def duplicates(session: str, lines: list[dict]) -> list[str]:
    """이 세션의 줄 가운데, 다른 PC가 더 잘 들은 같은 말."""
    out = []
    for a in lines:
        text = plain(a["text"])
        if a["k"].split(":")[0] != session or not text:
            continue
        near = NEAR if len(text) >= 4 else 800  # "네" 같은 짧은 말은 각자 했을 수 있다
        better = [b for b in lines if b["k"].split(":")[0] != session and b["at"] < a["end"] + near and b["end"] > a["at"] - near and (
            b["src"] == "mic" if a["src"] == "pc" and b["src"] == "mic" else          # 팀원 마이크가 PC 소리보다 정확하다
            b["src"] == a["src"] and (b["lv"], b["k"]) > (a["lv"], a["k"]))]         # 같은 종류면 크게 들린 쪽
        if better and covered(text, [plain(b["text"]) for b in better]) >= .6:
            out.append(a["k"])
    return out


def readable(lines: list[dict], hidden, edits=None) -> list[dict]:
    """보여줄 줄. 끊겼다 이어질 때 생긴 중복과 숨긴 줄을 빼고, 사람이 고친 것을 입혀 말한 순서로.
    transcript.js의 spoken과 같은 규칙이다. 한쪽을 고치면 다른 쪽도 고칠 것."""
    lines, edits, out = clean.lines(lines), clean.edits(edits or {}), []
    gone = {k for e in edits.values() for k in e["with"]}
    for k, l in {l.get("k") or i: l for i, l in enumerate(lines)}.items():
        if k in edits:
            if edits[k]["text"]:
                out.append({**l, "text": edits[k]["text"], "who": edits[k]["who"]})
        elif k not in hidden and k not in gone:
            out.append(l)
    return sorted(out, key=lambda l: l["at"])


if __name__ == "__main__":
    def line(s, at, text, src="mic", lv=.1, sec=3):
        return {"k": f"{s}:{src}:{at}", "at": at * 1000, "end": (at + sec) * 1000, "text": text, "src": src, "lv": lv, "who": s}
    same_room = [line("a", 10, "이번 주까지 디자인 끝낼게요", lv=.2), line("b", 10, "이번 주 까지 디자인을 끝낼께요", lv=.05)]
    assert duplicates("a", same_room) == [] and duplicates("b", same_room) == ["b:mic:10"]
    # 팀원 말이 화상회의를 거쳐 PC 소리로도 들림. 외부 사람 말은 남는다
    call = [line("a", 10, "그럼 개발은 월요일부터 할게요"), line("b", 11, "그럼 개발은 월요일부터 할께요.", "pc", .3),
            line("b", 15, "좋습니다 견적서 보내 드릴게요", "pc", .3)]
    assert duplicates("b", call) == ["b:pc:11"] and duplicates("a", call) == []
    # 두 명이 PC 소리를 켜도 한 번만
    both = [line("a", 5, "견적서는 내일 보내 드리겠습니다", "pc", .2), line("b", 5, "견적서는 내일 보내드리겠습니다", "pc", .3)]
    assert len(duplicates("a", both) + duplicates("b", both)) == 1
    # 채팅은 말과 겹쳐도 지우지 않는다
    chat = [line("a", 10, "저는 찬성입니다 바로 진행하시죠", lv=.2), line("c", 10, "저는 찬성입니다 바로 진행하시죠", "chat", 0)]
    assert duplicates("a", chat) == duplicates("c", chat) == []
    # 동시에 다른 말을 하거나, 같은 말을 한참 뒤에 하면 둘 다 남는다
    apart = [line("a", 10, "저는 찬성입니다 바로 진행하시죠"), line("b", 10, "잠깐만요 예산부터 봐야 하지 않을까요"), line("b", 40, "저는 찬성입니다 바로 진행하시죠")]
    assert duplicates("a", apart) == duplicates("b", apart) == []
    assert duplicates("b", [line("a", 10, "네", lv=.2, sec=1), line("b", 14, "네", sec=1)]) == []
    assert [l["text"] for l in readable([line("a", 9, "둘"), line("b", 3, "하나"), line("a", 9, "둘"), line("b", 10, "숨김")], {"b:mic:10"})] == ["하나", "둘"]
    raw = [line("a", 1, "기어 챌린지"), line("a", 5, "얘기했어요"), line("b", 9, "네"), line("b", 12, "숨김")]
    fixed = readable(raw, {"b:mic:12"}, {"a:mic:1": {"text": "기여 챌린지 얘기했어요", "who": "지수", "with": ["a:mic:5"]}, "b:mic:9": {"text": "", "who": "b"}})
    assert [(l["who"], l["text"]) for l in fixed] == [("지수", "기여 챌린지 얘기했어요")]      # 합쳐 고친 줄, 지운 줄, 숨긴 줄
    assert [l["text"] for l in readable(raw, {"b:mic:12"}, {"b:mic:12": {"text": "살림", "who": "b"}})][-1] == "살림"  # 사람이 고친 줄은 숨기지 않는다
    print("lines OK")
