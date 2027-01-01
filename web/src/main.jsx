import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "@blocknote/mantine/style.css";
import "./style.css";
import { Component, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { BlockNoteView } from "@blocknote/mantine";
import { SuggestionMenuController, getDefaultReactSlashMenuItems } from "@blocknote/react";
import { filterSuggestionItems } from "@blocknote/core/extensions";
import {
  RiAddLine, RiCloseLine, RiMicLine, RiSparkling2Line,
  RiStopFill, RiTeamLine, RiExpandUpDownLine, RiSideBarLine, RiLogoutBoxRLine, RiMicOffLine, RiVolumeUpLine, RiVolumeMuteLine, RiPhoneLine, RiPhoneFill, RiCheckLine, RiFileCopyLine, RiPencilLine, RiSendPlane2Fill, RiChat3Line,
} from "react-icons/ri";
import { useCall } from "./call.js";
import { cleanDone, cleanEdits, cleanLines, cleanPages } from "./clean.js";
import { Avatar, Item, MeetingList, Menu, titleOf } from "./sidebar.jsx";
import { clock, copyMeeting, lineText, paragraphs, say, spoken } from "./transcript.js";
import { announce, api, blink, local, makeEditor, me, newId, openRoom, pages, rename, setActivity, setPC, status, useInbox, usePeople, useY, workspace } from "./data.js";

const dark = matchMedia("(prefers-color-scheme: dark)");

function doing(p, all, page) {
  const where = p.page && p.page !== page && all[p.page] ? `${titleOf(all[p.page])}에서 ` : "";
  if (p.call && p.act !== "typing" && !p.rec) return "통화 중";
  if (p.act === "typing") return where + (p.where ? `‘${p.where}’ 쓰는 중` : "글 쓰는 중");
  if (p.host?.work && p.host.work !== p.rec) return `${titleOf(all[p.host.work])} 받아쓰기 돌리는 중`;
  if (p.rec) return (all[p.rec] && p.rec !== page ? `${titleOf(all[p.rec])} ` : "") + "받아쓰는 중";
  if (p.act === "idle") return "자리 비움";
  return p.page ? (where ? where.replace("에서 ", " ") : "이 문서 ") + "보는 중" : "둘러보는 중";
}

function App() {
  const all = cleanPages(useY(pages)), s = useY(status), people = usePeople();
  const [page, setPage] = useState(localStorage.getItem("page"));
  const [dialog, setDialog] = useState(me.name ? null : "name");
  const [side, setSide] = useState(true), [panel, setPanel] = useState(true);
  const [error, setError] = useState(null), [team, setTeam] = useState(null);
  const open = useRef(null), typing = useRef(null);
  useInbox(open);

  const list = Object.entries(all).filter(([, p]) => !p.trashed).sort((a, b) => b[1].created - a[1].created);
  const current = all[page] && !all[page].trashed ? page : null;
  const rec = s.rec?.state ? s.rec : null;

  // 마이크 단추 하나로 통화와 받아쓰기를 함께 끈다
  const [mic, setMicState] = useState(true), [deaf, setDeaf] = useState(false), [callPage, setCallPage] = useState(null);
  const callers = people.filter((p) => p.call && p.call === (callPage ?? current) && p.host);
  const call = useCall({ me: s.node ?? "", others: callPage ? callers.filter((p) => !p.me).map((p) => p.host.node).sort() : [], mic, deaf, onError: setError });
  const setMic = (on) => { setMicState(on); if (rec) run(api("switch", { track: "mic", on })); };
  const leaveCall = () => { setCallPage(null); return run(call.leave()); };
  // 한 번에 한 회의: 다른 회의에서 통화나 받아쓰기를 시작하면 앞 회의의 둘 다 끝낸다
  const other = (rec && rec.page !== current && rec.page) || (call.on && callPage !== current && callPage) || null;
  const joinCall = () => run((async () => {
    if (call.on) await leaveCall();
    if (rec && rec.page !== current) await api("record", { on: false });
    await call.join();
    if (rec?.page !== current) setMicState(true);
    setDeaf(false); setCallPage(current);
  })());
  const [jump, setJump] = useState(null); // 찾기에서 고른 줄로 이동
  const go = (id, hit) => { setJump(hit ? { ...hit, page: id } : null); if (hit?.kind === "said") setPanel(true); setPage(id); id ? localStorage.setItem("page", id) : localStorage.removeItem("page"); };
  const leave = () => { if (callPage === current) leaveCall(); if (rec?.page === current) run(api("record", { on: false })); go(null); };
  const run = (job) => job.catch((e) => setError(e.message));
  const loadTeam = () => run(api("state").then(setTeam));
  useEffect(() => { loadTeam(); }, []);

  // 누군가 받아쓰거나 통화하고 있는 회의
  const live = new Set(people.flatMap((p) => [p.rec, p.call]).filter((id) => id && all[id] && !all[id].trashed));
  const seen = useRef({ live: new Set(), ended: {} });
  useEffect(() => {
    const { live: before, ended } = seen.current, now = Date.now();
    for (const id of before) if (!live.has(id)) ended[id] = now;
    for (const id of live) {
      if (before.has(id) || now - (ended[id] ?? 0) < 60000) continue; // 잠깐 끊겼다 이어진 것은 알리지 않는다
      const inIt = people.filter((p) => p.rec === id || p.call === id);
      if (inIt.length && !inIt.some((p) => p.me)) blink(); // 알림 창은 채팅에만 띄운다
    }
    seen.current.live = live;
  }, [[...live].join(), people.length]);
  useEffect(() => { if (s.goto) { go(s.goto); status.delete("goto"); } }, [s.goto]); // 윈도우 알림을 눌렀다

  // 내가 들어가 있는 회의에서 누가 채팅을 쳤다. 그 목록이 안 보이는 상태면 알려준다
  const [chats, setChats] = useState([]), heard = useRef({});
  useEffect(() => {
    for (const p of people) {
      const m = p.said;
      if (p.me || !m || heard.current[p.id] === m.at) continue;
      const first = !(p.id in heard.current);
      heard.current[p.id] = m.at;
      if (first && Date.now() - m.at > 15000 || ![current, rec?.page, callPage].includes(m.page)) continue;
      const away = api("notify", { title: `${p.name} (채팅)`, text: m.text, page: m.page }).then((r) => r.away, () => false);
      if (m.page !== current || !panel) {
        setChats((c) => [...c.filter((x) => x.id !== p.id), { id: p.id, name: p.name, ...m }]);
        away.then((a) => setTimeout(() => setChats((c) => c.filter((x) => x.at !== m.at)), a ? 120000 : 12000)); // 다른 창을 보고 있었으면 돌아와서도 보이게
      }
    }
  }, [people.map((p) => p.said?.at).join()]);
  const unread = chats.filter((c) => c.page !== current || !panel);

  // AI가 "지금 보고 있는 회의"를 알 수 있게
  useEffect(() => { const f = () => status.set("viewing", current); local.provider.synced ? f() : local.provider.once("sync", f); }, [current]);

  // 내가 뭘 하는지 다른 사람에게 알리기
  const [act, setAct] = useState({ act: "viewing" });
  useEffect(() => { setActivity({ ...act, page: current, rec: rec?.page ?? null, engine: rec ? engineName(rec, people) : null, pc: !!rec?.pc, mic: rec ? !!rec.mic : mic, call: callPage, ai: s.ai ?? null }); }, [act, current, rec?.page, rec?.engine, rec?.worker, rec?.pc, rec?.mic, mic, callPage, JSON.stringify(s.ai)]);
  useEffect(() => { if (s.node) setPC({ node: s.node, model: s.model?.state, percent: s.model?.percent ?? null, work: s.work?.page ?? null }); },
    [s.node, s.model?.state, s.model?.percent, s.work?.page]);
  useEffect(() => {
    let t;
    const awake = () => { clearTimeout(t); t = setTimeout(() => setAct({ act: "idle" }), 90000); setAct((a) => (a.act === "idle" ? { act: "viewing" } : a)); };
    awake();
    addEventListener("pointermove", awake); addEventListener("keydown", awake);
    return () => { clearTimeout(t); removeEventListener("pointermove", awake); removeEventListener("keydown", awake); };
  }, []);
  const onType = (where) => {
    clearTimeout(typing.current);
    setAct((a) => (a.act === "typing" && a.where === where ? a : { act: "typing", where }));
    typing.current = setTimeout(() => setAct({ act: "viewing" }), 3000);
  };

  const create = (group) => {
    const id = newId();
    pages.set(id, { title: "", created: Date.now(), ...(group ? { group } : {}) });
    go(id);
  };
  const update = (id, patch) => pages.set(id, { ...pages.get(id), ...patch });
  const helpers = people.filter((p) => p.ai);
  const teamName = team?.teams.find((t) => t.id === team.current)?.name ?? "";

  return (
    <div className="app">
      {side && (
        <aside className="side">
          <button className="team" onClick={() => setDialog("team")}>
            <span className="teamIcon">{[...teamName][0]}</span><b>{teamName}</b><RiExpandUpDownLine />
          </button>
          <button className="row" onClick={() => create()}><RiAddLine />새 회의</button>
          <button className="row" onClick={() => setDialog("ai")}><RiSparkling2Line />AI 연결</button>

          <MeetingList {...{ all, current, people, live, go, create }} />

          <section className="people" aria-label="함께 있는 사람">
            <h2>{s.offline ? "연결 안 됨" : s.peers ? `다른 앱 ${s.peers}대와 연결됨` : "지금은 혼자예요"}</h2>
            {people.map((p) => (
              <button key={p.id} className="person" onClick={() => (p.me ? setDialog("name") : p.page && all[p.page] && go(p.page))}>
                <Avatar p={p} size={26} /><span><b>{p.name}{p.me && " (나)"}</b><small>{doing(p, all, current)}</small></span>
              </button>
            ))}
            {helpers.map((p) => (
              <div key={"ai" + p.id} className="person"><span className="avatar bot"><RiSparkling2Line /></span>
                <span><b>{p.ai.name}{!p.me && ` · ${p.name}`}</b><small>{all[p.ai.page] && p.ai.page !== current ? `${titleOf(all[p.ai.page])} ` : ""}{p.ai.act}</small></span></div>
            ))}
            {s.offline && <p className="hint">{s.offline}</p>}
            {s.net?.outdated > 0 && <p className="hint">예전 버전을 쓰는 팀원 {s.net.outdated}명과는 연결되지 않아요. 최신 버전으로 올려 달라고 해 주세요.</p>}
          </section>
        </aside>
      )}

      <main>
        <header className="bar">
          <button className="icon show" aria-label="사이드바 접기/펴기" onClick={() => setSide(!side)}><RiSideBarLine /></button>
          <span className="crumb">{current && titleOf(all[current])}</span>
          <span className="stack">{people.filter((p) => p.page === current && current).map((p) => <Avatar key={p.id} p={p} size={24} />)}</span>
          {rec && rec.page !== current && (
            <span className="elsewhere" role="group" aria-label="다른 회의를 받아쓰는 중">
              <i className="dot" /><button className="link" title="받아쓰는 회의로 가기" onClick={() => go(rec.page)}>{titleOf(all[rec.page])}</button>
              {rec.state === "recording" ? <button className="stop" onClick={() => run(api("record", { on: false }))}><RiStopFill />멈추기</button> : <small>마무리 중</small>}
            </span>
          )}
          {call.on ? (
            <span className="callbar" role="group" aria-label="통화">
              <b>{callPage !== current && <><button className="link" title="통화 중인 회의로 가기" onClick={() => go(callPage)}>{titleOf(all[callPage])}</button> </>}{callers.length > 1 ? `통화 ${callers.length}명` : "기다리는 중"}</b>
              <MicButton on={mic} set={setMic} />
              <button className={"toggle" + (deaf ? " off" : "")} aria-pressed={deaf} aria-label={deaf ? "소리 켜기" : "소리 끄기"} title={deaf ? "소리 켜기" : "소리 끄기: 통화 상대의 목소리가 안 들려요"} onClick={() => setDeaf(!deaf)}>{deaf ? <RiVolumeMuteLine /> : <RiVolumeUpLine />}</button>
              <button className="hang" onClick={leaveCall}><RiPhoneFill />끊기</button>
            </span>
          ) : null}
          {current && (!call.on || callPage !== current) && (() => {
            const n = people.filter((p) => p.call === current).length;
            return <button className={"text" + (n ? " ring" : "")} title={other ? `‘${titleOf(all[other])}’ 회의를 끝내고 여기서 통화해요` : "음성 통화"} onClick={joinCall}><RiPhoneLine />{n ? `통화 참여 (${n}명)` : other ? "여기서 통화" : "통화"}</button>;
          })()}
          <button className="text" title="초대와 팀" onClick={() => setDialog("team")}><RiTeamLine />초대</button>
          <button className={"text" + (panel ? " on" : "")} aria-pressed={panel} title="받아쓰기 접기/펴기" onClick={() => setPanel(!panel)}><RiMicLine />받아쓰기</button>
          {current && <button className="text" title="내 받아쓰기를 멈추고 나가요. 다른 사람은 계속할 수 있어요." onClick={leave}><RiLogoutBoxRLine />나가기</button>}
        </header>
        {current ? (
          <Guard key={current} text="이 회의를 여는 데 문제가 생겼어요."><Page key={current} id={current} p={all[current]} update={update} open={open} onType={onType} panel={panel} people={people}
            rec={s.rec} local={s} run={run} mic={mic} setMic={setMic} inCall={call.on} live={call.live} jump={jump?.page === current ? jump : null} other={other} otherTitle={other && titleOf(all[other])} leaveCall={leaveCall} go={go} onAI={() => setDialog("ai")} /></Guard>
        ) : (
          <div className="empty"><h1>{list.length ? "회의를 골라 주세요" : "첫 회의를 만들어 보세요"}</h1>
            <p>받아적은 말과 함께 쓰는 문서가 한곳에 모여요.</p><button className="primary" onClick={() => create()}><RiAddLine />새 회의</button></div>
        )}
      </main>

      {dialog === "name" && <NameDialog onClose={() => setDialog(null)} />}
      {dialog === "team" && team && <TeamDialog team={team} net={s.net} routes={s.routes ?? {}} people={people} reload={loadTeam} onClose={() => setDialog(null)} />}
      {dialog === "ai" && <AIDialog onClose={() => setDialog(null)} />}
      {unread.length > 0 && (
        <div className="news" role="status">
          {unread.map((c) => (
            <div key={"chat" + c.id}><RiChat3Line /><span><b>{c.name}</b><small className="said">{c.text}</small></span>
              <button className="primary" onClick={() => { setPanel(true); if (c.page !== current) go(c.page); }}>보기</button>
              <button className="icon show" aria-label="알림 닫기" onClick={() => setChats((x) => x.filter((y) => y.at !== c.at))}><RiCloseLine /></button></div>
          ))}
        </div>
      )}
      {error && <div className="toast" role="alert">{error}<button className="icon show" aria-label="닫기" onClick={() => setError(null)}><RiCloseLine /></button></div>}
    </div>
  );
}

function Page(props) {
  const [ready, setReady] = useState(null);
  useEffect(() => {
    const room = openRoom(props.id);
    room.provider.once("sync", () => setReady({ room, editor: makeEditor(room) }));
    return () => { props.open.current = null; room.close(); };
  }, []);
  return ready ? <Opened {...props} {...ready} /> : <div className="body" />;
}

function flash(el) {
  el.scrollIntoView({ block: "center" });
  el.classList.remove("found"); void el.offsetWidth; el.classList.add("found");
}

function Opened({ id, p, update, open, onType, panel, people, rec, local, run, onAI, room, editor, jump, ...sound }) {
  const title = useRef(null);
  const [menu, setMenu] = useState(null), [copied, copy] = useCopied();
  const copyAs = (what) => run(copy("doc", () => copyMeeting(what, { title: titleOf(p), created: p.created, editor, doc: room.doc })));
  const [theme, setTheme] = useState(dark.matches ? "dark" : "light");
  useEffect(() => { open.current = { room, editor }; if (!p.title) title.current.focus(); }, []);
  useEffect(() => { const f = () => setTheme(dark.matches ? "dark" : "light"); dark.addEventListener("change", f); return () => dark.removeEventListener("change", f); }, []);

  // AI가 고치는 중이면 알리고, 다 쓰면 어디를 썼는지 잠깐 칠한다
  const done = cleanDone(useY(room.doc.getMap("meta")).ai), working = people.filter((x) => x.ai?.edit && x.ai.page === id);
  useEffect(() => {
    if (!done?.at || Date.now() - done.at > 10000) return;
    const t = setTimeout(() => {
      const ranges = done.ids.flatMap((b) => { const el = document.querySelector(`.bn-editor [data-id="${b}"]`); if (!el) return []; const r = new Range(); r.selectNodeContents(el); return [r]; });
      CSS.highlights.set("written", new Highlight(...ranges));
      if (ranges[0]) { const top = ranges[0].startContainer.getBoundingClientRect().top; if (top < 0 || top > innerHeight - 80) ranges[0].startContainer.scrollIntoView({ block: "center", behavior: "smooth" }); }
    }, 200);
    const off = setTimeout(() => CSS.highlights.delete("written"), 6000);
    return () => { clearTimeout(t); clearTimeout(off); CSS.highlights.delete("written"); };
  }, [done?.at]);

  useEffect(() => {
    if (jump?.kind !== "note") return;
    const t = setTimeout(() => { // 편집기가 그려진 다음
      const word = jump.cut[1], el = [...document.querySelectorAll(".bn-block-content")].find((x) => x.textContent.includes(word));
      if (!el) return;
      el.scrollIntoView({ block: "center" });
      // 편집기는 자기 글에 밖에서 붙인 class를 지우므로, 글을 안 건드리는 방법으로 칠한다
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n; (n = walk.nextNode());) {
        const i = n.data.indexOf(word);
        if (i < 0) continue;
        const range = new Range();
        range.setStart(n, i); range.setEnd(n, i + word.length);
        CSS.highlights.set("found", new Highlight(range));
      }
    }, 150);
    const off = setTimeout(() => CSS.highlights.delete("found"), 4000);
    return () => { clearTimeout(t); clearTimeout(off); CSS.highlights.delete("found"); };
  }, [jump]);

  const typed = () => {
    let heading = "";
    try {
      const at = editor.getTextCursorPosition().block.id;
      editor.forEachBlock((b) => {
        if (b.type === "heading") heading = b.content.map((c) => c.text ?? "").join("");
        return b.id !== at;
      });
    } catch { /* 커서가 글 밖에 있음 */ }
    onType(heading.slice(0, 20));
  };
  return (
    <div className="body">
      <div className="doc">
        {working.length > 0 && (
          <div className="aiBar" role="status">{working.map((x) => <p key={x.id}><RiSparkling2Line /><span><b>{x.me ? "내" : `${x.name} 님의`} {x.ai.name}</b>{x.ai.act === "문서에 쓰는 중" ? "가 정리한 내용을 쓰고 있어요" : "가 이 회의를 정리하고 있어요"}</span></p>)}</div>
        )}
        <div className="sheet">
          <textarea ref={title} className="title" rows={1} aria-label="회의 제목" placeholder="제목 없음" value={p.title}
            onChange={(e) => { update(id, { title: e.target.value.replace(/\n/g, "") }); onType("제목"); }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); editor.focus(); } }} />
          <p className="meta">{new Date(p.created).toLocaleString("ko", { dateStyle: "long", timeStyle: "short" })}
            {done?.at && <span className="by"><RiSparkling2Line />{done.user} 님의 {done.name}가 {new Date(done.at).toLocaleString("ko", { month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })}에 정리함</span>}
            <button className="link copy" aria-haspopup="menu" onClick={(e) => setMenu(e.currentTarget)}>{copied ? <><RiCheckLine />복사됨</> : <><RiFileCopyLine />복사</>}</button></p>
          {menu && <Menu at={menu} onClose={() => setMenu(null)}>
            <Item onClick={() => copyAs("doc")}>정리한 문서</Item><Item onClick={() => copyAs("said")}>받아쓴 글</Item><Item onClick={() => copyAs("both")}>둘 다</Item>
          </Menu>}
          <div onKeyDown={(e) => { if (!e.ctrlKey && !e.metaKey && (e.key.length === 1 || ["Enter", "Backspace", "Delete", "Process"].includes(e.key))) typed(); }} onInput={typed}>
            <BlockNoteView editor={editor} theme={theme} slashMenu={false}>
              <SuggestionMenuController triggerCharacter="/" getItems={async (q) => filterSuggestionItems(
                getDefaultReactSlashMenuItems(editor).filter((i) => !["image", "video", "audio", "file"].includes(i.key)), q)} />
            </BlockNoteView>
          </div>
        </div>
      </div>
      {panel && <Transcript id={id} room={room} rec={rec} local={local} people={people} run={run} onAI={onAI} jump={jump} onType={onType} {...sound} />}
    </div>
  );
}

const ENGINES = { tiny: "TinyASR", whisper: "Whisper" };
function engineName(rec, people) {
  const on = people.find((p) => p.host?.node === rec.worker);
  return ENGINES[rec.engine] + (on && !on.me ? ` (${on.name} PC)` : "");
}

/** 고를 수 있는 모델. 기본은 내 PC의 TinyASR */
function Models({ id, people, local, value, onPick, run }) {
  const state = local.model, whisper = (node) => `whisper@${node}`;
  const others = people.filter((p) => !p.me && p.host?.model === "ready");
  const row = (key, name, note, off) => (
    <label key={key} className={off ? "off" : ""}>
      <input type="radio" name="model" disabled={off} checked={value === key} onChange={() => onPick(key)} /><b>{name}</b><small>{note}</small>
    </label>
  );
  return (
    <fieldset className="models">
      <legend>받아쓰기 모델</legend>
      {row(`tiny@${local.node}`, "TinyASR", "빠르고 가벼움")}
      {row(whisper(local.node), "Whisper", state?.state === "ready" ? "크고 느림" : state?.state === "downloading" ? `받는 중 ${state.percent}%` : "설치 안 됨", state?.state !== "ready")}
      {state?.state === "missing" && <button className="get" onClick={() => run(api("model", {}))}>Whisper 설치 (1.5GB)</button>}
      {state?.state === "downloading" && <progress aria-label="Whisper 받는 중" max="100" value={state.percent} />}
      {state?.error && <p className="warn" role="alert">{state.error}</p>}
      {others.map((p) => { // 한 PC는 한 번에 한 사람 것만 돌린다
        const key = whisper(p.host.node), busy = !!p.host.work && value !== key;
        return row(key, `Whisper · ${p.name} PC`, busy ? "사용 중" : "대신 돌려 줌", busy);
      })}
    </fieldset>
  );
}

/** 받아쓴 한 문단 고치기. Enter로 저장, Esc로 취소 */
function EditLine({ l: now, names, edits, close }) {
  const [l] = useState(now); // 고치는 동안 이 문단에 새 말이 이어 붙어도, 고치기 시작할 때의 줄만 바꾼다
  const [text, setText] = useState(l.text), [who, setWho] = useState(l.who);
  const first = l.ks[0], rest = l.edit ? l.edit.with ?? [] : l.ks.slice(1);
  const put = (text) => { edits.set(first, { text, who: who.trim(), with: rest, by: me.name }); close(); };
  const save = () => { const t = text.replace(/\s*\n\s*/g, " ").trim(); t === l.text && who.trim() === l.who ? close() : put(t); };
  return (
    <form className="editing" onSubmit={(e) => { e.preventDefault(); save(); }}
      onKeyDown={(e) => { if (e.nativeEvent.isComposing) return; if (e.key === "Escape") { e.stopPropagation(); close(); } if (e.key === "Enter" && !e.shiftKey && e.target.tagName !== "BUTTON") { e.preventDefault(); save(); } }}>
      <input aria-label="말한 사람" placeholder="말한 사람" list="speakers" maxLength={20} value={who} onChange={(e) => setWho(e.target.value)} />
      <datalist id="speakers">{names.map((n) => <option key={n} value={n} />)}</datalist>
      <textarea autoFocus aria-label="받아쓴 글" value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.setSelectionRange(text.length, text.length)} />
      <div>
        <button className="primary" disabled={!text.trim()}>저장</button><button type="button" className="plainBtn" onClick={close}>취소</button>
        {l.edit && <button type="button" className="link" onClick={() => { edits.delete(first); close(); }}>원래대로</button>}
        <button type="button" className="link" onClick={() => put("")}>지우기</button>
      </div>
    </form>
  );
}

/** 누르면 잠깐 "복사됨"으로 바뀌는 단추 */
function useCopied() {
  const [done, setDone] = useState(null);
  const copy = (key, job) => Promise.resolve(job()).then(() => { setDone(key); setTimeout(() => setDone((d) => (d === key ? null : d)), 1800); });
  return [done, copy];
}

const MicButton = ({ on, set }) => (
  <button className={"toggle" + (on ? "" : " off")} aria-pressed={!on} aria-label={on ? "마이크 끄기" : "마이크 켜기"} title={on ? "마이크 끄기: 통화와 받아쓰기에서 함께 꺼져요" : "마이크 켜기"} onClick={() => set(!on)}>{on ? <RiMicLine /> : <RiMicOffLine />}</button>
);

/** 마이크를 못 쓰는 사람도 글로 참여한다 */
function Chat({ id, doc, onType, sent }) {
  const [text, setText] = useState("");
  const send = () => { const t = text.trim(); if (!t) return; say(doc, me, t); announce(id, t); setText(""); sent(); };
  return (
    <form className="chat" onSubmit={(e) => { e.preventDefault(); send(); }}>
      <textarea rows={1} aria-label="채팅으로 말하기" placeholder="채팅으로 말하기" maxLength={2000} value={text} onChange={(e) => { setText(e.target.value); onType("채팅"); }}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
      <button className="icon show" aria-label="보내기" title="보내기 (Enter)" disabled={!text.trim()}><RiSendPlane2Fill /></button>
    </form>
  );
}

function Transcript({ id, room, rec, local, people, run, onAI, onType, mic, setMic, inCall, live, jump, other, otherTitle, leaveCall, go }) {
  const raw = useY(room.doc.getArray("transcript")), hidden = useY(room.doc.getMap("hidden"));
  const editMap = room.doc.getMap("edits"), fixes = useY(editMap), [editing, setEditing] = useState(null), [copied, copy] = useCopied();
  const edits = useMemo(() => cleanEdits(fixes), [fixes]), lines = useMemo(() => paragraphs(spoken(raw, hidden, edits)), [raw, hidden, edits]), erased = Object.keys(edits).filter((k) => !edits[k].text);
  const names = [...new Set([...people.map((p) => p.name), ...lines.map((l) => l.who), "외부"].filter(Boolean))];
  const box = useRef(null), stick = useRef(true);
  const [picked, setPicked] = useState(localStorage.getItem("model")), [pc, setPC] = useState(localStorage.getItem("pc") === "1");
  const [changing, setChanging] = useState(false);
  const mine = rec?.page === id ? rec : null;
  const here = people.filter((p) => p.page === id || p.rec === id || p.call === id), others = here.filter((p) => !p.me && p.rec === id);
  const usable = ["tiny", ...(local.model?.state === "ready" ? ["whisper"] : [])].map((e) => `${e}@${local.node}`)
    .concat(people.filter((p) => !p.me && p.host?.model === "ready").map((p) => `whisper@${p.host.node}`));
  const value = mine ? `${mine.engine}@${mine.worker}` : usable.includes(picked) ? picked : usable[0];
  const split = (v) => { const [engine, worker] = v.split("@"); return { engine, worker }; };
  useEffect(() => { if (stick.current && !editing) box.current.scrollTop = box.current.scrollHeight; }, [raw.length]); // 고치는 중에는 밀지 않는다
  const voices = useRef(new Set());
  useEffect(() => { // 남이 한 말이 새로 적혔다. 화상회의 소리(외부)는 지금 그 창을 보고 있을 테니 뺀다
    const fresh = cleanLines(raw).filter((l) => l.k && !voices.current.has(l.k));
    fresh.forEach((l) => voices.current.add(l.k));
    // 혼자 녹음한 말에는 이름이 없다. 내가 녹음 중이면 내 말이고, 아니면 남의 말이다
    if (fresh.some((l) => l.src === "mic" && (l.who || !mine) && l.who !== me.name && Date.now() - l.end < 60000)) blink();
  }, [raw]);
  useEffect(() => {
    if (jump?.kind !== "said") return;
    const el = [...box.current.querySelectorAll("p[data-k]")].find((x) => x.dataset.k.split(" ").includes(jump.k));
    if (el) { stick.current = false; flash(el); }
  }, [jump]);
  const pick = (v) => {
    setPicked(v); localStorage.setItem("model", v);
    if (mine) run(api("worker", split(v)).then(() => setChanging(false)));
  };
  const models = <Models {...{ id, people, local, run, value }} onPick={pick} />;
  const outside = others.find((p) => p.pc);
  const start = () => run((async () => {
    if (other && inCall) await leaveCall();
    await api("record", { page: id, on: true, name: me.name, pc: pc && !outside, mic: inCall && !other ? mic : (setMic(true), true), ...split(value), replace: !!other });
  })());
  const external = (
    <label className="check"><input type="checkbox" checked={mine ? !!mine.pc : pc && !outside} disabled={!!outside && !mine?.pc}
      onChange={(e) => { const on = e.target.checked; if (mine) run(api("switch", { track: "pc", on })); setPC(on); localStorage.setItem("pc", on ? "1" : "0"); }} />
      <span>외부 사람 말도 적기<small>{outside ? `${outside.name} 님이 이미 듣고 있어요.` : "앱을 안 쓰는 화상회의 상대의 말을 이 PC의 소리로 들어요. 한 명만 켜면 돼요."}</small></span></label>
  );
  // 팀원이 움직일 때마다 다시 그리지 않는다. 긴 회의는 수천 줄이다
  const said = useMemo(() => lines.map((l) => {
      const who = people.find((p) => p.name === l.who);
      if (editing === l.key) return <EditLine key={l.key} {...{ l, names }} edits={editMap} close={() => setEditing(null)} />;
      return (
        <p key={l.key} data-k={l.ks.join(" ")} onDoubleClick={() => l.ks[0] && setEditing(l.key)}>
          <time>{l.who && <b style={{ color: who?.color ?? (l.who === "외부" ? "var(--blue)" : undefined) }}>{l.who}</b>}{clock(l.at)}
            {l.chat && <i>채팅</i>}{l.edit && <i title={`${l.edit.by} 님이 고침`}>고침</i>}
            <span className="tools">
              {l.ks[0] && <button className="icon show" aria-label="고치기" title="고치기 (두 번 누르기)" onClick={() => setEditing(l.key)}><RiPencilLine /></button>}
              <button className="icon show" aria-label="이 줄 복사" title="복사" onClick={() => run(copy(l.key, () => navigator.clipboard.writeText(lineText(l))))}>{copied === l.key ? <RiCheckLine /> : <RiFileCopyLine />}</button>
            </span></time>{l.text}
        </p>
      );
    }), [lines, editing, copied, people.map((p) => p.name + p.color).join()]);
  return (
    <aside className="panel" aria-label="받아쓰기">
      <div className="setup">
        {mine ? (<>
          <div className="control">
            {mine.state === "recording" && <button className="stop" onClick={() => run(api("record", { on: false }))}><RiStopFill />멈추기</button>}
            {mine.state === "recording" && <>
              <MicButton on={mine.mic} set={setMic} />
            </>}
            <span role="status">{mine.state === "recording" ? mine.mic ? <><i className="dot" />듣고 있어요</> : "마이크 꺼짐" : "마지막 말을 적는 중"}</span>
          </div>
          {mine.warning && <p className="warn" role="alert">{mine.warning}</p>}
          <p className="hint">{engineName(mine, people)}로 적고 있어요. <button className="link" onClick={() => setChanging(!changing)}>{changing ? "닫기" : "바꾸기"}</button></p>
          {changing && models}
          {mine.state === "recording" && external}
        </>) : rec ? <>
          <p role="status">이 PC는 <button className="link" onClick={() => go(rec.page)}>{otherTitle}</button> 회의를 받아쓰는 중이에요.</p>
          {rec.state === "recording" ? <div className="control">
            <button className="stop" onClick={() => run(api("record", { on: false }))}><RiStopFill />멈추기</button>
            <button className="primary" onClick={start}><RiMicLine />앞 회의 끝내고 시작</button>
          </div> : <p className="hint">마지막 말을 적는 중</p>}
        </> : (<>
          {others.length > 0 && <p role="status"><b>회의가 진행 중이에요.</b> <span className="hint">참여하면 내가 한 말이 내 이름으로 적혀요.</span></p>}
          {models}
          {external}
          {other && <p className="hint">시작하면 통화 중인 <button className="link" onClick={() => go(other)}>{otherTitle}</button> 회의에서 나와요.</p>}
          <button className="primary" onClick={start}><RiMicLine />{other ? "앞 회의 끝내고 시작" : others.length ? "참여하기" : "받아쓰기 시작"}</button>
        </>)}
        {(mine || inCall || others.length > 0) && here.length > 1 && (
          <ul className="members" aria-label="회의 참여자">
            {here.map((p) => <li key={p.id}><Avatar p={p} size={20} /><b>{p.name}{p.me && " (나)"}</b><small>{p.rec === id ? (p.mic ? p.engine : "마이크 꺼짐") : lines.some((l) => l.chat && l.by === p.id) ? "채팅으로 참여" : p.call === id ? "통화만 참여" : "아직 참여 안 함"}{inCall && p.call === id && !p.me && live[p.host?.node] !== "connected" && " · 통화 연결 중"}</small></li>)}
          </ul>
        )}
      </div>
      {(lines.length > 0 || erased.length > 0) && (
        <div className="linesBar"><b>받아쓴 글</b>
          {erased.length > 0 && <button className="link" onClick={() => room.doc.transact(() => erased.forEach((k) => editMap.delete(k)))}>지운 줄 {erased.length}개 되살리기</button>}
          <button className="text" onClick={() => run(copy("all", () => navigator.clipboard.writeText(lines.map(lineText).join("\n"))))}>{copied === "all" ? <><RiCheckLine />복사됨</> : <><RiFileCopyLine />전체 복사</>}</button></div>
      )}
      <div className="lines" ref={box} onScroll={(e) => { const b = e.currentTarget; stick.current = b.scrollHeight - b.scrollTop - b.clientHeight < 40; }}>
        {lines.length ? said : <p className="hint">{mine ? "말을 하면 한 문장이 끝날 때마다 여기에 떠요." : "누가 언제 무슨 말을 했는지 여기에 적혀요. 각자 자기 PC에서 참여하면 이름이 붙어요. 소리는 저장되지 않아요. 마이크를 못 쓰면 아래에 글로 써도 돼요."}{pc && !mine && " 외부 사람에게는 받아쓴다고 미리 알려 주세요."}</p>}
      </div>
      <Chat id={id} doc={room.doc} onType={onType} sent={() => { stick.current = true; }} />
      {lines.length > 0 && <p className="tip">클로드나 ChatGPT에 <b>“회의록 정리해줘”</b>라고 하면 왼쪽 문서에 정리돼요. <button onClick={onAI}>AI 연결하기</button></p>}
    </aside>
  );
}

function Dialog({ title, onClose, locked, children }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={(e) => { if (locked) e.preventDefault(); }} onClose={onClose} onMouseDown={(e) => { if (!locked && e.target === ref.current) ref.current.close(); }}>
      <div><h1>{title}</h1>{children}</div>
    </dialog>
  );
}

function NameDialog({ onClose }) {
  const [name, setName] = useState(me.name);
  return (
    <Dialog title="이름이 뭐예요?" locked={!me.name} onClose={onClose}>
      <p>함께 쓰는 사람들에게 보이는 이름이에요.</p>
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) { rename(name.trim()); onClose(); } }}>
        <input autoFocus aria-label="이름" maxLength={20} value={name} onChange={(e) => setName(e.target.value)} />
        <button className="primary" disabled={!name.trim()}>확인</button>
      </form>
    </Dialog>
  );
}

const ROUTES = { lan: "같은 네트워크", direct: "인터넷, 직접 연결", relay: "인터넷, 중계 서버 경유" };
const PLACES = { aps1: "싱가포르", usw1: "미국 서부", use1: "미국 동부", euc1: "유럽 중부" };
function relayName(url) {
  const host = new URL(url).hostname.replace(/\.$/, "");
  return host.endsWith(".n0.iroh.link") ? `${PLACES[host.split("-")[0]] ?? "위치 모름"} 공용 서버 (${host}, 운영: n0)` : host;
}

function Connection({ net, routes, people, move }) {
  return (<>
    <h2>연결</h2>
    <ul className="members plain">
      {Object.entries(routes).map(([node, route]) => <li key={node}><b>{people.find((p) => p.host?.node === node)?.name ?? "다른 앱"}</b><small>{ROUTES[route]}</small></li>)}
    </ul>
    {!Object.keys(routes).length && <p>지금 연결된 팀원이 없어요.</p>}
    <label className="check"><input type="checkbox" checked={!!net?.on} onChange={(e) => move({ internet: e.target.checked })} />
      <span>다른 네트워크의 팀원과도 연결하기<small>서로를 찾을 때 중계 서버를 써요. 대부분은 그다음부터 두 PC가 직접 주고받아요. 중계 서버는 내용을 못 읽지만 이 PC의 IP 주소는 알 수 있어요.</small></span></label>
    {net?.on && <p>중계 서버: {net.relay ? relayName(net.relay) : "연결하는 중"}</p>}
  </>);
}

function TeamDialog({ team, net, routes, people, reload, onClose }) {
  const now = team.teams.find((t) => t.id === team.current);
  const [name, setName] = useState(now.name), [code, setCode] = useState(""), [msg, setMsg] = useState(""), [copied, setCopied] = useState(false), [leaving, setLeaving] = useState(false);
  const move = (body) => api("team", body).then(() => location.reload()).catch((e) => setMsg(e.message));
  return (
    <Dialog title="팀" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); api("team", { rename: name.trim() }).then(reload).catch((x) => setMsg(x.message)); }}>
        <input aria-label="팀 이름" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <button disabled={!name.trim() || name.trim() === now.name}>이름 바꾸기</button>
      </form>
      <h2>초대하기</h2>
      <p>이 코드를 받은 사람은 이 팀의 모든 회의를 보고 고칠 수 있어요. 비밀번호처럼 다뤄 주세요.</p>
      <div className="code"><code>{team.invite}</code>
        <button className="primary" onClick={() => navigator.clipboard.writeText(team.invite).then(() => setCopied(true), () => setMsg("복사하지 못했어요. 코드를 직접 선택해 복사해 주세요."))}>{copied ? "복사됨" : "복사"}</button></div>
      <Connection {...{ net, routes, people, move }} />
      <h2>다른 팀에 참여하기</h2>
      <form onSubmit={(e) => { e.preventDefault(); move({ code }); }}>
        <input aria-label="초대 코드" placeholder="MN1-…" value={code} onChange={(e) => setCode(e.target.value)} />
        <button className="primary" disabled={!code.trim()}>참여</button>
      </form>
      <p>지금 팀의 회의는 그대로 남고, 새 팀에 섞이지 않아요.</p>
      {team.teams.length > 1 && <><h2>팀 바꾸기</h2>{team.teams.filter((t) => t !== now).map((t) => <button key={t.id} className="row" onClick={() => move({ id: t.id })}><RiTeamLine />{t.name}</button>)}</>}
      <h2>팀 나가기</h2>
      {leaving ? (<>
        <p>‘{now.name}’ 팀의 회의가 이 앱에서 안 보이게 돼요. 다른 사람의 회의는 그대로예요. 다시 들어오려면 초대 코드가 필요하니, 필요하면 위 코드를 먼저 복사해 두세요.</p>
        <div className="code"><button className="danger" onClick={() => move({ leave: true })}>‘{now.name}’ 나가기</button><button className="plainBtn" onClick={() => setLeaving(false)}>취소</button></div>
      </>) : <button className="plainBtn" onClick={() => setLeaving(true)}>이 팀에서 나가기</button>}
      {msg && <p className="warn" role="alert">{msg}</p>}
    </Dialog>
  );
}

function AIDialog({ onClose }) {
  const [res, setRes] = useState(null), [busy, setBusy] = useState(false);
  const go = () => { setBusy(true); api("connect-ai", {}).then((r) => setRes(r.results), (e) => setRes([{ app: "AI", ok: false, error: e.message }])).finally(() => setBusy(false)); };
  return (
    <Dialog title="AI 연결" onClose={onClose}>
      <p>이 PC에 깔린 클로드와 ChatGPT 앱이 회의록을 읽고 정리할 수 있게 해요. 두 앱의 설정 파일에 이 앱을 추가하고, 원래 설정은 백업해 둬요.</p>
      <p>정리를 부탁하면 그 회의의 글이 해당 AI 서비스로 전송돼요.</p>
      {res ? res.length ? <ul>{res.map((r) => <li key={r.app}>{r.app}: {r.ok ? "연결했어요" : `못 했어요 (${r.error})`}</li>)}</ul> : <p className="warn">클로드나 ChatGPT 데스크탑 앱을 찾지 못했어요.</p> : null}
      {res?.some((r) => r.ok) ? <p><b>클로드/ChatGPT를 완전히 껐다 켠 뒤</b> “회의록 정리해줘”라고 말해 보세요.</p>
        : <button className="primary" disabled={busy} onClick={go}>{busy ? "연결하는 중" : "연결하기"}</button>}
    </Dialog>
  );
}

/** 한 곳이 잘못돼도 화면 전체가 하얗게 되지 않게 막는다 */
class Guard extends Component {
  state = {};
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error) { console.error(error); }
  render() {
    return this.state.error ? <div className="empty" role="alert"><h1>{this.props.text}</h1><p>적어 둔 내용은 이 PC에 그대로 있어요.</p><button className="primary" onClick={() => location.reload()}>다시 열기</button></div> : this.props.children;
  }
}

createRoot(document.getElementById("root")).render(<Guard text="화면을 그리다 문제가 생겼어요."><App /></Guard>);
