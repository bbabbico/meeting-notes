// 팀원의 앱이 적은 값을 믿기 전에 거른다(clean.py와 같은 일). 잘못된 값 하나 때문에 모두의 화면이 죽지 않게
const str = (v, d = "") => (typeof v === "string" ? v : d);
const num = (v, d = 0) => (Number.isFinite(v) ? v : d);
const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
const map = (raw, f) => Object.fromEntries(Object.entries(raw).flatMap(([k, v]) => { const r = obj(v) && f(v, k); return r ? [[k, r]] : []; }));
const when = (v) => Math.min(Math.max(num(v), 0), 4e12);

export const cleanPages = (raw) => map(raw, (p, k) => /^[a-z0-9]{12}$/.test(k) && { title: str(p.title), created: when(p.created), trashed: !!p.trashed, group: str(p.group) });
export const cleanGroups = (raw) => map(raw, (g) => ({ name: str(g.name, "이름 없는 그룹"), created: num(g.created) }));
export const cleanLines = (raw) => raw.filter((l) => obj(l) && typeof l.text === "string" && Number.isFinite(l.at) && l.at >= 0 && l.at < 4e12)
  .map((l) => ({ at: l.at, end: num(l.end, l.at), text: l.text, who: str(l.who), k: str(l.k) || undefined, src: str(l.src, "mic"), by: str(l.by) }));
export const cleanEdits = (raw) => map(raw, (e) => typeof e.text === "string" && { text: e.text, who: str(e.who), by: str(e.by), with: Array.isArray(e.with) ? e.with.filter((x) => typeof x === "string") : [] });
/** 누가 언제 AI로 정리했는지 */
export const cleanDone = (d) => (obj(d) && Array.isArray(d.ids) ? { ids: d.ids.filter((x) => /^[\w-]{1,64}$/.test(x)), name: str(d.name, "AI"), user: str(d.user), at: when(d.at) } : null);
/** 색은 그대로 화면 꾸미기에 쓰이므로 색 모양이 아니면 버린다 */
export const color = (v) => (/^#[0-9a-f]{6}$/i.test(v) ? v : "#73726e");
export function cleanPerson(s) {
  const u = obj(s?.user), n = obj(s?.now);
  if (!u || !n || !str(u.id) || !str(u.name).trim()) return null;
  const pc = obj(s.pc), ai = obj(n.ai), said = obj(s.said), id = (v) => str(v) || null;
  return {
    id: u.id, name: u.name.slice(0, 20), color: color(u.color), act: str(n.act), where: str(n.where).slice(0, 20), page: id(n.page), rec: id(n.rec), call: id(n.call), engine: str(n.engine).slice(0, 60), mic: !!n.mic, pc: !!n.pc,
    ai: ai && str(ai.name) ? { name: ai.name.slice(0, 20), act: str(ai.act).slice(0, 30), page: id(ai.page), edit: !!ai.edit } : null,
    host: pc && str(pc.node) ? { node: pc.node, model: str(pc.model), percent: num(pc.percent), work: id(pc.work) } : null,
    said: said && typeof said.text === "string" ? { page: id(said.page), text: said.text.slice(0, 200), at: num(said.at) } : null,
  };
}
