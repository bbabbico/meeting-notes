// 받아쓴 글 다루기: 보여줄 줄 고르기, 사람이 고친 것 입히기, 복사
// lines.py의 readable과 같은 규칙이다. 한쪽을 고치면 다른 쪽도 고칠 것

import { cleanEdits, cleanLines } from "./clean.js";

/** edits = {k: {text, who, with: [함께 합쳐 고친 줄], by}}. 원본은 그대로 두고 위에 덧씌우므로 언제든 되돌릴 수 있다 */
export function spoken(raw, hidden, edits) {
  raw = cleanLines(raw); edits = cleanEdits(edits);
  const gone = new Set(Object.values(edits).flatMap((e) => e.with ?? []));
  const once = new Map(raw.map((l, i) => [l.k ?? i, l]));
  return [...once].flatMap(([k, l]) => {
    const e = edits[k];
    if (e) return e.text ? [{ ...l, text: e.text, who: e.who, edit: e }] : [];
    return hidden[k] || gone.has(k) ? [] : [l];
  }).sort((a, b) => a.at - b.at);
}

/** 같은 사람이 이어서 한 말은 한 문단으로. 고친 줄은 따로 둔다 */
export function paragraphs(lines) {
  const out = [];
  for (const l of lines) {
    const p = out.at(-1);
    if (p && !p.edit && !l.edit && !p.chat && l.src !== "chat" && p.who === (l.who ?? "") && l.at - p.end < 3000 && p.text.length < 300) { p.text += " " + l.text; p.end = l.end; p.ks.push(l.k); }
    else out.push({ ks: [l.k], key: l.k ?? l.at, who: l.who ?? "", at: l.at, end: l.end ?? l.at, text: l.text, edit: l.edit, chat: l.src === "chat", by: l.by });
  }
  return out;
}

const parts = (doc) => ["transcript", "hidden", "edits"].map((n) => (n === "transcript" ? doc.getArray(n) : doc.getMap(n)).toJSON());
export const paragraphsOf = (doc) => paragraphs(spoken(...parts(doc)));

export const clock = (t) => new Date(t).toLocaleTimeString("ko", { hour: "2-digit", minute: "2-digit", hour12: false });
export const lineText = (l) => `[${clock(l.at)}] ${l.who ? `${l.who}${l.chat ? " (채팅)" : ""}: ` : ""}${l.text.replace(/\s+/g, " ")}`;

/** 마이크 대신 글로 말한다. 말한 것과 같은 목록에 들어간다 */
export function say(doc, me, text) {
  const at = Date.now();
  doc.getArray("transcript").push([{ at, end: at, text, who: me.name, by: me.id, k: `${crypto.randomUUID().slice(0, 8)}:chat:0`, src: "chat", lv: 0 }]);
}

const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);

/** what: doc(정리한 문서) | said(받아쓴 글) | both. 글만 받는 곳에는 마크다운, 워드나 노션에는 서식째 붙는다 */
export async function copyMeeting(what, { title, created, editor, doc }) {
  const when = new Date(created).toLocaleString("ko", { dateStyle: "long", timeStyle: "short" });
  let text = `# ${title}\n${when}\n`, html = `<h1>${esc(title)}</h1><p>${when}</p>`;
  if (what !== "said") { text += `\n${editor.blocksToMarkdownLossy(editor.document).trim()}\n`; html += editor.blocksToHTMLLossy(editor.document); }
  if (what !== "doc") {
    const lines = paragraphsOf(doc);
    text += `\n${what === "both" ? "## 받아쓴 글\n\n" : ""}${lines.map(lineText).join("\n")}\n`;
    html += (what === "both" ? "<h2>받아쓴 글</h2>" : "") + lines.map((l) => `<p>[${clock(l.at)}] ${l.who ? `<b>${esc(l.who)}</b>${l.chat ? " (채팅)" : ""}: ` : ""}${esc(l.text)}</p>`).join("");
  }
  const blob = (s, type) => new Blob([s], { type });
  await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob(text, "text/plain"), "text/html": blob(html, "text/html") })]);
}
