// 문서 연결(Yjs)과 화면에서 쓰는 작은 훅들
import { useMemo, useEffect, useReducer, useRef } from "react";
import * as Y from "yjs";
import { WebsocketProvider } from "y-websocket";
import { ko } from "@blocknote/core/locales";
import { BlockNoteEditor } from "@blocknote/core";
import { withCollaboration } from "@blocknote/core/yjs";
import { cleanPerson, color } from "./clean.js";

export function openRoom(name) {
  const doc = new Y.Doc();
  const provider = new WebsocketProvider(`ws://${location.host}/ws`, name, doc, { disableBc: true });
  return { name, doc, provider, awareness: provider.awareness, close: () => { provider.destroy(); doc.destroy(); } };
}
export const local = openRoom("local");
export const workspace = openRoom("workspace");
export const pages = workspace.doc.getMap("pages");
export const groups = workspace.doc.getMap("groups"); // 그룹 id -> {name, created}. 회의는 pages의 group에 그룹 id를 갖는다
export const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (n) => (n % 36).toString(36)).join("");
export const status = local.doc.getMap("s");

export function useY(type) {
  const [n, redraw] = useReducer((n) => n + 1, 0);
  useEffect(() => { type.observe(redraw); redraw(); return () => type.unobserve(redraw); }, [type]);
  return useMemo(() => type.toJSON(), [type, n]); // 바뀌었을 때만 새로 읽는다. 긴 회의는 이 값만 수천 줄이다
}

export async function api(path, body) {
  const r = await fetch(`/api/${path}`, body && { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  return data;
}

/** 다른 창을 보고 있으면 작업 표시줄만 깜빡인다 */
export const blink = () => api("blink", {}).catch(() => {});

// --- 나와 다른 사람들 ---
const COLORS = ["#c4554d", "#b56523", "#937120", "#448361", "#337ea9", "#9065b0", "#b34584"];
const saved = JSON.parse(localStorage.getItem("me") || "null") || { id: crypto.randomUUID().slice(0, 8), name: "" };
export const me = { ...saved, color: COLORS[parseInt(saved.id.slice(0, 4), 16) % COLORS.length] };
export function rename(name) {
  me.name = name;
  localStorage.setItem("me", JSON.stringify({ id: me.id, name }));
  workspace.awareness.setLocalStateField("user", { ...me });
}
if (me.name) rename(me.name);

export function setActivity(next) {
  const now = workspace.awareness.getLocalState()?.now;
  if (JSON.stringify(now) !== JSON.stringify(next)) workspace.awareness.setLocalStateField("now", next);
}

/** 이 PC가 모델을 돌릴 수 있는지 팀에 알린다 */
export function setPC(next) {
  if (JSON.stringify(workspace.awareness.getLocalState()?.pc) !== JSON.stringify(next)) workspace.awareness.setLocalStateField("pc", next);
}

/** 채팅을 쳤다고 팀에 알린다. 그 회의를 열어 두지 않은 사람도 알림을 받게 */
export const announce = (page, text) => workspace.awareness.setLocalStateField("said", { page, text: text.slice(0, 200), at: Date.now() });

export function usePeople() {
  const [, redraw] = useReducer((n) => n + 1, 0);
  useEffect(() => { workspace.awareness.on("change", redraw); return () => workspace.awareness.off("change", redraw); }, []);
  const seen = new Map();
  for (const s of workspace.awareness.getStates().values()) {
    const p = cleanPerson(s);
    if (p) seen.set(p.id, { ...p, me: p.id === me.id });
  }
  return [...seen.values()].sort((a, b) => b.me - a.me || a.name.localeCompare(b.name));
}

// --- 문서 ---
export const makeEditor = (room) => BlockNoteEditor.create(withCollaboration({
  dictionary: { ...ko, placeholders: { ...ko.placeholders, default: "내용을 쓰거나 '/'로 블록을 넣어 보세요" } },
  collaboration: { fragment: room.doc.getXmlFragment("doc"), provider: room.provider, user: { ...me, name: me.name || "나" }, showCursorLabels: "always",
    renderCursor: (u) => { // 기본 모양과 같지만, 팀원이 보낸 색과 이름을 거르고 쓴다
      const el = (cls, ...kids) => { const e = document.createElement("span"); e.className = `bn-collaboration-cursor__${cls}`; e.append(...kids); return e; };
      const name = el("label", typeof u.name === "string" ? u.name.slice(0, 20) : "팀원"), caret = el("caret", name);
      caret.contentEditable = "false"; name.style.backgroundColor = caret.style.backgroundColor = color(u.color);
      return el("base", "\u2060", caret, "\u2060");
    } },
}));

const print = (blocks) => JSON.stringify(blocks.map(({ id, ...b }) => b));

/** AI 정리본을 문서에 넣는다. 지난 AI 정리본은 바꿔 끼우되, 사람이 손댔으면 그대로 두고 아래에 새로 붙인다. */
export function applySummary(editor, doc, { markdown, ai }) {
  const meta = doc.getMap("meta");
  const blocks = editor.tryParseMarkdownToBlocks(markdown);
  for (let i = blocks.length; i--;) if (["image", "video", "audio", "file"].includes(blocks[i].type)) blocks.splice(i, 1); // 회의록에 쓸 일이 없고, 바깥으로 새는 길이 된다
  let todo = false; // AI가 형식을 바꿔 써도 "할 일" 아래 목록은 언제나 체크박스로
  for (const b of blocks) {
    if (b.type === "heading") todo = b.content.some((c) => c.text?.includes("할 일"));
    else if (todo && b.type === "bulletListItem") { b.type = "checkListItem"; b.props = { ...b.props, checked: false }; }
  }
  const prev = meta.get("ai");
  const old = prev?.ids.map((id) => editor.getBlock(id));
  const isBlank = editor.document.every((b) => b.type === "paragraph" && !b.content.length && !b.children.length);
  let added;
  if (old?.length && old.every(Boolean) && print(old) === prev.print) added = editor.replaceBlocks(prev.ids, blocks).insertedBlocks;
  else if (isBlank) added = editor.replaceBlocks(editor.document, blocks).insertedBlocks;
  else added = editor.insertBlocks(blocks, editor.document.at(-1), "after");
  const ids = added.map((b) => b.id);
  meta.set("ai", { ids, print: print(ids.map((id) => editor.getBlock(id))), name: ai, user: me.name, at: Date.now() });
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** MCP가 맡긴 정리본 처리. 열려 있지 않은 회의면 화면 밖에서 잠깐 열어 넣는다. */
export function useInbox(openRef) {
  const busy = useRef(Promise.resolve());
  useEffect(() => {
    const inbox = local.doc.getMap("inbox");
    const taken = new Set();
    const check = () => inbox.forEach((job, key) => {
      if (taken.has(key)) return;
      taken.add(key);
      busy.current = busy.current.then(async () => {
        const open = openRef.current;
        if (open?.room.name === job.page) applySummary(open.editor, open.room.doc, job);
        else {
          const room = openRoom(job.page);
          await new Promise((r) => room.provider.once("sync", r));
          const editor = makeEditor(room), div = document.createElement("div");
          editor.mount(div);
          await wait(100);
          applySummary(editor, room.doc, job);
          await wait(500);
          editor.unmount();
          room.close();
        }
        inbox.delete(key);
      }).catch((e) => console.error("정리본 넣기 실패", e));
    });
    inbox.observe(check);
    check();
    return () => inbox.unobserve(check);
  }, []);
}
