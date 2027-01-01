// 왼쪽 목록: 진행 중인 회의, 그룹, 날짜별 회의, 찾기
import { useEffect, useRef, useState } from "react";
import {
  RiAddLine, RiArrowGoBackLine, RiArrowRightSLine, RiCheckboxMultipleLine, RiCheckLine, RiCloseLine, RiDeleteBinLine, RiEditLine,
  RiFileTextLine, RiFolderAddLine, RiFolderLine, RiFolderOpenLine, RiFolderReduceLine, RiMoreLine, RiSearchLine, RiSparkling2Line,
} from "react-icons/ri";
import { cleanGroups } from "./clean.js";
import { api, groups, newId, pages, useY, workspace } from "./data.js";

const DAY = 86400000;
const midnight = () => new Date().setHours(0, 0, 0, 0);
export const titleOf = (p) => p?.title || "제목 없음";

function dateGroup(t) {
  const d = new Date(t), today = midnight();
  if (t >= today) return "오늘";
  if (t >= today - DAY) return "어제";
  if (t >= today - 6 * DAY) return "지난 7일";
  return (d.getFullYear() === new Date().getFullYear() ? "" : `${d.getFullYear()}년 `) + `${d.getMonth() + 1}월`;
}
const clock = (t) => new Date(t).toLocaleTimeString("ko", { hour: "2-digit", minute: "2-digit", hour12: false });
/** 오늘과 어제는 시각, 그 전은 날짜와 요일 */
const when = (t) => (t >= midnight() - DAY ? clock(t) : day(t));
const day = (t) => `${new Date(t).getMonth() + 1}.${new Date(t).getDate()} ${"일월화수목금토"[new Date(t).getDay()]}`;
const full = (t) => new Date(t).toLocaleString("ko", { dateStyle: "long", timeStyle: "short" });

export const Avatar = ({ p, size = 22 }) => (
  <span className={"avatar" + (p.act === "idle" ? " idle" : "")} style={{ "--c": p.color, width: size, height: size, fontSize: size * .5 }} title={p.name}>{[...p.name][0]}</span>
);

const change = (ids, patch) => workspace.doc.transact(() => ids.forEach((id) => pages.set(id, { ...pages.get(id), ...patch })));

/** ⋯ 단추 옆에 뜨는 메뉴. 바깥을 누르거나 Esc를 누르면 닫힌다(popover 기본 동작) */
export function Menu({ at, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current, r = at.getBoundingClientRect();
    el.showPopover();
    el.style.left = `${Math.min(r.left, innerWidth - el.offsetWidth - 8)}px`;
    el.style.top = `${Math.max(8, Math.min(r.bottom + 4, innerHeight - el.offsetHeight - 8))}px`;
    el.querySelector("button")?.focus();
    const keys = (e) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[e.key], all = [...el.querySelectorAll("button")];
      if (step) { e.preventDefault(); all.at((all.indexOf(document.activeElement) + step) % all.length)?.focus(); }
    };
    el.addEventListener("keydown", keys);
  }, []);
  return <div ref={ref} popover="auto" role="menu" className="menu" onToggle={(e) => e.newState === "closed" && onClose()} onClick={() => ref.current?.hidePopover()}>{children}</div>;
}
export const Item = ({ icon, children, ...rest }) => <button role="menuitem" className="row" {...rest}>{icon}<span>{children}</span></button>;

function GroupName({ id, name, done }) {
  const [text, setText] = useState(name), cancel = useRef(false);
  const save = () => { if (!cancel.current) groups.set(id, { ...groups.get(id), name: text.trim() || name || "새 그룹" }); done(); };
  return <input autoFocus className="rename" aria-label="그룹 이름" placeholder="그룹 이름" maxLength={40} value={text} onFocus={(e) => e.target.select()} onChange={(e) => setText(e.target.value)} onBlur={save}
    onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) e.currentTarget.blur(); if (e.key === "Escape") { cancel.current = true; e.currentTarget.blur(); } }} />;
}

function Results({ found, go, all, names }) {
  if (!found) return <p className="none">찾는 중</p>;
  if (!found.length) return <p className="none">찾은 회의가 없어요.</p>;
  const mark = ([a, b, c]) => <>{a}{b && <mark>{b}</mark>}{c}</>;
  return found.map((r) => (
    <div key={r.id} className="result">
      <button className="row" title={full(r.created)} onClick={() => go(r.id, r.hits[0])}><RiFileTextLine /><span>{mark(r.title)}</span><time>{when(r.created)}</time></button>
      {names[all[r.id]?.group] && <small><RiFolderLine /> {names[all[r.id].group].name}</small>}
      {r.hits.map((h, i) => <button key={i} className="hit" onClick={() => go(r.id, h)}>{h.who && <b>{h.who}</b>}{mark(h.cut)}</button>)}
      {r.more > 0 && <small>이 회의에 {r.more}곳 더 있어요</small>}
    </div>
  ));
}

export function MeetingList({ all, current, people, live, go, create }) {
  const names = cleanGroups(useY(groups));
  const [q, setQ] = useState(""), [found, setFound] = useState(null);
  const [folded, setFolded] = useState(() => new Set(JSON.parse(localStorage.getItem("folded") || "[]")));
  const [menu, setMenu] = useState(null); // {at, page} 또는 {at, group}
  const [editing, setEditing] = useState(null), [over, setOver] = useState(null);
  const [picked, setPicked] = useState(null); // 여러 개 고르는 중이면 고른 회의 id들
  const input = useRef(null), turn = useRef(0);
  useEffect(() => {
    const n = ++turn.current;
    if (!q.trim()) return setFound(null);
    const t = setTimeout(() => api("find", { q }).then((r) => n === turn.current && setFound(r), () => n === turn.current && setFound([])), 150);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    const key = (e) => { if ((e.ctrlKey || e.metaKey) && ["k", "f"].includes(e.key.toLowerCase())) { e.preventDefault(); input.current?.focus(); input.current?.select(); } };
    addEventListener("keydown", key, true);
    return () => removeEventListener("keydown", key, true);
  }, []);

  const fold = (id, shut) => setFolded((f) => { const n = new Set(f); shut ? n.add(id) : n.delete(id); localStorage.setItem("folded", JSON.stringify([...n])); return n; });
  const move = (ids, group) => { change(ids, { group: group ?? null }); if (group) fold(group, false); setPicked(null); };
  const gather = (ids) => { const id = newId(); groups.set(id, { name: "새 그룹", created: Date.now() }); move(ids, id); setEditing(id); };
  const pick = (id) => setPicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  // 고른 것 가운데 하나를 끌면 고른 것 전부가 간다
  const carry = (id) => (picked?.has(id) ? [...picked] : [id]);
  const drop = (group) => ({
    onDragOver: (e) => { if (e.dataTransfer.types.includes("meetings")) { e.preventDefault(); setOver(group ?? "none"); } },
    onDragLeave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(null); },
    onDrop: (e) => { const ids = e.dataTransfer.getData("meetings"); setOver(null); if (ids) { e.preventDefault(); move(JSON.parse(ids), group); } },
  });

  const list = Object.entries(all).filter(([, p]) => !p.trashed).sort((a, b) => b[1].created - a[1].created);
  const trashed = Object.entries(all).filter(([, p]) => p.trashed);
  const folders = Object.entries(names).sort((a, b) => a[1].name.localeCompare(b[1].name, "ko", { numeric: true }));
  const dates = [];
  for (const [id, p] of list) {
    if (live.has(id) || names[p.group]) continue;
    const name = dateGroup(p.created);
    if (dates.at(-1)?.name !== name) dates.push({ name, rows: [] });
    dates.at(-1).rows.push([id, p]);
  }

  const row = ([id, p], inGroup) => {
    const on = live.has(id), here = people.filter((x) => !x.me && (x.page === id || x.rec === id || x.call === id));
    return (
      <div key={id} className={"row page" + (id === current ? " on" : "") + (picked?.has(id) ? " picked" : "")} title={`${titleOf(p)}\n${full(p.created)}`}
        draggable onDragStart={(e) => { e.dataTransfer.setData("meetings", JSON.stringify(carry(id))); e.dataTransfer.effectAllowed = "move"; }}>
        <button onClick={(e) => (picked || e.ctrlKey ? pick(id) : go(id))} aria-current={id === current ? "page" : undefined} aria-pressed={picked ? picked.has(id) : undefined}>
          {picked ? <i className={"box" + (picked.has(id) ? " yes" : "")}>{picked.has(id) && <RiCheckLine />}</i> : on ? <i className="dot" /> : <RiFileTextLine />}<span>{titleOf(p)}</span>
        </button>
        {people.some((x) => x.ai?.edit && x.ai.page === id) && <RiSparkling2Line className="aiNow" aria-label="AI가 고치는 중" />}
        <span className="stack">{here.slice(0, 3).map((x) => <Avatar key={x.id} p={x} size={16} />)}</span>
        {!on && <time>{inGroup ? day(p.created) : when(p.created)}</time>}
        {!picked && <button className="icon" aria-label={`${titleOf(p)} 메뉴`} aria-haspopup="menu" onClick={(e) => setMenu({ at: e.currentTarget, page: id })}><RiMoreLine /></button>}
      </div>
    );
  };
  const targets = (ids) => {
    const now = ids.length === 1 ? all[ids[0]]?.group : null;
    return (<>
      <small>그룹으로 옮기기</small>
      <div className="targets">{folders.map(([g, x]) => <Item key={g} icon={g === now ? <RiCheckLine /> : <RiFolderLine />} onClick={() => move(ids, g)}>{x.name}</Item>)}</div>
      <Item icon={<RiFolderAddLine />} onClick={() => gather(ids)}>새 그룹 만들기</Item>
      {ids.some((id) => names[all[id]?.group]) && <Item icon={<RiFolderReduceLine />} onClick={() => move(ids, null)}>그룹에서 빼기</Item>}
    </>);
  };

  return (<>
    <label className="search">
      <RiSearchLine />
      <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="찾기 (Ctrl+F)" aria-label="회의 찾기" maxLength={100}
        onKeyDown={(e) => { if (e.key === "Escape") { setQ(""); e.currentTarget.blur(); } }} />
      {q && <button className="icon show" aria-label="찾기 지우기" onClick={() => setQ("")}><RiCloseLine /></button>}
    </label>
    <nav aria-label="회의">
      {q.trim() ? <Results {...{ found, go, all, names }} /> : (<>
        {live.size > 0 && <><h2>진행 중</h2>{list.filter(([id]) => live.has(id)).map((x) => row(x))}</>}
        {folders.length > 0 && <h2>그룹</h2>}
        {folders.map(([g, x]) => {
          const inside = list.filter(([, p]) => p.group === g), shut = folded.has(g);
          return (
            <div key={g} className={"group" + (over === g ? " over" : "")} {...drop(g)}>
              <div className="row page">
                {editing === g ? <GroupName id={g} name={x.name} done={() => setEditing(null)} /> : (<>
                  <button aria-expanded={!shut} onClick={() => fold(g, !shut)}><RiArrowRightSLine className={shut ? "" : "open"} />{shut ? <RiFolderLine /> : <RiFolderOpenLine />}<span>{x.name}</span></button>
                  <time>{inside.length}</time>
                  <button className="icon" aria-label={`${x.name} 그룹에 새 회의`} title="이 그룹에 새 회의" onClick={() => { fold(g, false); create(g); }}><RiAddLine /></button>
                  <button className="icon" aria-label={`${x.name} 그룹 메뉴`} aria-haspopup="menu" onClick={(e) => setMenu({ at: e.currentTarget, group: g })}><RiMoreLine /></button>
                </>)}
              </div>
              {!shut && <div className="inside">{inside.length ? inside.map((y) => row(y, true)) : <p className="none">회의를 여기로 끌어다 놓으세요.</p>}</div>}
            </div>
          );
        })}
        <div className={over === "none" ? "over" : ""} {...drop(null)}>{dates.map((g) => <div key={g.name}><h2>{g.name}</h2>{g.rows.map((x) => row(x))}</div>)}</div>
        {trashed.length > 0 && (
          <details>
            <summary>휴지통 {trashed.length}</summary>
            {trashed.map(([id, p]) => (
              <div key={id} className="row page"><span className="name">{titleOf(p)}</span><time>{when(p.created)}</time>
                <button className="icon show" aria-label={`${titleOf(p)} 되살리기`} title="되살리기" onClick={() => change([id], { trashed: false })}><RiArrowGoBackLine /></button></div>
            ))}
          </details>
        )}
      </>)}
    </nav>
    {picked && (
      <div className="picking" role="group" aria-label="고른 회의">
        <b>{picked.size}개 고름</b>
        <button className="primary" disabled={!picked.size} aria-haspopup="menu" onClick={(e) => setMenu({ at: e.currentTarget, many: [...picked] })}>그룹으로</button>
        <button className="plainBtn" onClick={() => setPicked(null)}>취소</button>
      </div>
    )}
    {menu && (
      <Menu key={menu.page ?? menu.group ?? "many"} at={menu.at} onClose={() => setMenu(null)}>
        {menu.many ? targets(menu.many) : menu.page ? (<>
          {targets([menu.page])}
          <hr />
          <Item icon={<RiCheckboxMultipleLine />} onClick={() => setPicked(new Set([menu.page]))}>여러 개 고르기</Item>
          <Item icon={<RiDeleteBinLine />} disabled={live.has(menu.page)} onClick={() => change([menu.page], { trashed: true })}>휴지통으로</Item>
        </>) : (<>
          <Item icon={<RiEditLine />} onClick={() => setEditing(menu.group)}>이름 바꾸기</Item>
          <Item icon={<RiFolderReduceLine />} onClick={() => groups.delete(menu.group)}>그룹 풀기 (회의는 남아요)</Item>
        </>)}
      </Menu>
    )}
  </>);
}
