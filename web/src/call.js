// 음성 통화. 사람마다 WebRTC 연결을 하나씩 맺는다. 패킷은 call.py가 앱끼리의 연결로 나른다.
import { useEffect, useRef, useState } from "react";
import { api, local } from "./data.js";

const strip = (sdp) => sdp.split("\r\n").filter((l) => !/^a=(candidate|end-of-candidates)/.test(l)).join("\r\n");
// 상대의 주소로 이 PC의 통로를 알려준다
const via = (sdp, { ip, port }) => strip(String(sdp)).replace(/(m=audio[^]*?\r\n)(a=)/, `$1a=candidate:1 1 udp 1000 ${ip} ${port} typ host\r\n$2`);
const send = (node, data) => api("call", { do: "signal", node, data });

class Peer {
  constructor(node, track, deaf) {
    this.node = node;
    this.pc = new RTCPeerConnection({ iceServers: [] });
    this.track = track;
    this.audio = new Audio();
    this.audio.muted = deaf;
    this.pc.ontrack = (e) => { this.audio.srcObject = new MediaStream([e.track]); this.audio.play().catch(() => {}); };
  }
  async ready(desc) {
    await this.pc.setLocalDescription(desc);
    while (this.pc.iceGatheringState !== "complete") await new Promise((r) => setTimeout(r, 30));
    return strip(this.pc.localDescription.sdp);
  }
    setTrack(track) { this.track = track; return this.sender?.replaceTrack(track).catch(() => {}); }
  async offer(at, id) {
    this.at = at; this.id = id;
    this.sender = this.pc.addTransceiver("audio", { direction: "sendrecv" }).sender;
    this.setTrack(this.track);
    send(this.node, { kind: "offer", id, sdp: await this.ready(await this.pc.createOffer()) });
  }
  async answer(at, { id, sdp }) {
    await this.pc.setRemoteDescription({ type: "offer", sdp: via(sdp, at) });
    const t = this.pc.getTransceivers()[0]; // 받는 쪽은 상대가 만든 줄에 내 마이크를 붙여야 서로 들린다
    t.direction = "sendrecv";
    this.sender = t.sender;
    this.setTrack(this.track);
    send(this.node, { kind: "answer", id, sdp: await this.ready(await this.pc.createAnswer()) });
  }
  accept({ sdp }) { return this.pc.setRemoteDescription({ type: "answer", sdp: via(sdp, this.at) }); }
  close() { this.pc.close(); this.audio.srcObject = null; }
}

/** others: 나와 같은 통화에 있는 사람들의 node */
export function useCall({ me: myNode, others, mic, deaf, onError }) {
  const [on, setOn] = useState(false), [live, setLive] = useState({});
  const s = useRef({ peers: new Map(), track: null, on: false }).current;

  const openMic = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      return stream.getTracks()[0];
    } catch { onError("통화에 마이크를 쓸 수 없어요. 마이크 연결과 허용 여부를 확인해 주세요. 듣기는 돼요."); return null; }
  };
  const drop = (node) => { s.peers.get(node)?.close(); s.peers.delete(node); setLive((l) => ({ ...l, [node]: undefined })); };
  const make = (node) => {
    drop(node);
    const p = new Peer(node, s.track, s.deaf);
    s.peers.set(node, p);
    p.pc.onconnectionstatechange = () => {
      if (s.peers.get(node) !== p) return;
      setLive((l) => ({ ...l, [node]: p.pc.connectionState }));
      if (p.pc.connectionState === "failed") s.peers.delete(node); // 아래 점검이 다시 건다
    };
    return p;
  };

  // 마이크를 끄면 장치도 놓는다
  useEffect(() => {
    if (!on) return;
    let gone = false;
    (async () => {
      const track = mic ? await openMic() : null;
      if (gone) return track?.stop();
      s.track?.stop();
      s.track = track;
      for (const p of s.peers.values()) p.setTrack(track);
    })();
    return () => { gone = true; };
  }, [on, mic]);
  useEffect(() => { s.deaf = deaf; for (const p of s.peers.values()) p.audio.muted = deaf; }, [deaf]);

  // 들어온 사람에게 걸고, 나간 사람은 끊는다. 둘 중 node가 작은 쪽이 건다
  useEffect(() => {
    if (!on) return;
    const check = () => {
      for (const node of s.peers.keys()) if (!others.includes(node)) { drop(node); api("call", { do: "close", node }); }
      for (const node of others) {
        const p = s.peers.get(node);
        const stuck = p && !["connected", "disconnected"].includes(p.pc.connectionState) && Date.now() - p.since > 10000;
        if (myNode < node && (!p || stuck)) {
          const q = make(node);
          q.since = Date.now();
          api("call", { do: "open", node }).then((at) => q.offer(at, Math.random().toString(36).slice(2))).catch((e) => onError(e.message));
        }
      }
    };
    check();
    const t = setInterval(check, 2000);
    return () => clearInterval(t);
  }, [on, others.join(), myNode]);

  useEffect(() => {
    const box = local.doc.getMap("signals");
    const read = () => box.forEach(({ from, data }, key) => {
      box.delete(key);
      if (!s.on) return;
      const p = s.peers.get(from);
      if (data.kind === "offer") { const q = make(from); q.since = Date.now(); api("call", { do: "open", node: from }).then((at) => q.answer(at, data)).catch((e) => console.error("통화 받기 실패", e)); }
      else if (data.kind === "answer" && p?.id === data.id) p.accept(data).catch((e) => console.error("통화 연결 실패", e));
    });
    box.observe(read);
    return () => box.unobserve(read);
  }, []);

  useEffect(() => { api("call", { do: "off" }).catch(() => {}); }, []); // 창을 새로 열면 통화는 처음부터

  const join = async () => { await api("call", { do: "on" }); s.on = true; setOn(true); };
  const leave = async () => {
    s.on = false; setOn(false);
    for (const node of [...s.peers.keys()]) drop(node);
    s.track?.stop(); s.track = null;
    await api("call", { do: "off" });
  };
  return { on, live, join, leave };
}
