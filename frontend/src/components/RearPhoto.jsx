import { useRef, useState } from 'react';
import { ImagePlus, Loader2, X } from 'lucide-react';
import { useRearCards, boardForm, faceVendor, pickCardArt } from './rearFace';

/*
 * 서버 후면 사진 (2026-12-21 박동인) — 모든 서버 공통 2U 후면 사진 위에 카드·포트를 얹는다.
 *  사진은 제조사 저작물이라 Git에 넣지 않고 서버 데이터 폴더에 둔다 (assets/rear_face.py). 없으면 RearPanel이 그림으로 그림.
 *  슬롯 자리: layout.risers 의 순서 = 사진 위치 (1번째 = 왼쪽 Riser 3슬롯, 2번째 = 가운데 Riser 3슬롯, 3번째 = 아래 슬롯 2개).
 *  포트 모양(RJ45·SFP·FC)과 꽂힌 케이블은 사진에 어울리게 직접 그린 SVG (외부 그림 안 씀).
 *  (2026-12-28 강민수) 서버 데이터 폴더에 스텐실 카드 그림(rear_faces/cards)이 있으면
 *   - 보드 카드 슬롯(FLOM·OCP·NDC)에 맞는 카드: 스텐실 실물 카드 그림 + 그 위 포트 자리에 누르는 칸
 *   - Riser(PCIe) 카드: IO-Cards 스텐실 실물 카드(브래킷) 그림. 그 카드 그림이 없으면 몸체는 그리고 포트 칸만 스텐실 포트 그림
 */

const CABLE = (c) => (
  /UTP/.test(c) ? '#2563eb' : /DAC/.test(c) ? '#1f2937' : /AOC/.test(c) ? '#f97316' : /MM/.test(c) ? '#06b6d4'
    : /SM/.test(c) ? '#eab308' : /FC/.test(c) ? '#0ea5e9' : /SAS/.test(c) ? '#ef4444' : '#64748b'
);

// RJ45 — 짙은 구멍·금색 핀·위쪽 LED 2개
function Rj45({ link }) {
  return (
    <svg viewBox="0 0 26 22" className="h-full w-auto block">
      <defs><linearGradient id="rjb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#4b5563" /><stop offset="1" stopColor="#1f2937" /></linearGradient></defs>
      <rect x="0.5" y="0.5" width="25" height="21" rx="1.6" fill="url(#rjb)" stroke="#111827" />
      <rect x="1.8" y="1.6" width="5" height="2.2" rx="0.6" fill={link ? '#22c55e' : '#374151'} />
      <rect x="19.2" y="1.6" width="5" height="2.2" rx="0.6" fill={link ? '#f59e0b' : '#374151'} />
      <path d="M3.5 5h19v11.5h-5v3h-9v-3h-5z" fill="#05070a" />
      {[0, 1, 2, 3, 4, 5, 6, 7].map((k) => <rect key={k} x={5.6 + k * 2} y="5.6" width="1" height="3" fill="#d4a72c" />)}
      {link && <g><rect x="4.5" y="6.5" width="17" height="13.5" rx="1" fill={CABLE(link.cable || 'UTP')} /><rect x="9" y="9" width="8" height="2" rx="1" fill="#ffffff55" /></g>}
    </svg>
  );
}

// SFP 케이지 — 은색 철판·까만 입구 (FC는 주황 테두리)
function Sfp({ link, fc }) {
  const c = link ? CABLE(link.cable || (fc ? 'FC' : 'DAC')) : null;
  const lc = link && /광|FC|AOC/.test(link.cable || '');
  return (
    <svg viewBox="0 0 34 18" className="h-full w-auto block">
      <defs><linearGradient id="sfpm" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#f1f5f9" /><stop offset="0.5" stopColor="#cbd5e1" /><stop offset="1" stopColor="#94a3b8" /></linearGradient></defs>
      <rect x="0.5" y="0.5" width="33" height="17" rx="1.2" fill="url(#sfpm)" stroke={fc ? '#ea580c' : '#64748b'} strokeWidth={fc ? 1.4 : 1} />
      <rect x="3" y="3.2" width="28" height="11.6" rx="0.8" fill="#0b0f14" />
      <path d="M3 2.2h28" stroke="#ffffffaa" strokeWidth="0.7" />
      {[6, 12, 18, 24].map((x) => <rect key={x} x={x} y="15.4" width="3" height="1.2" fill="#64748b" />)}
      {link && (lc
        ? <g><rect x="4" y="4.2" width="26" height="9.6" rx="1" fill="#e5e7eb" /><rect x="6" y="5.5" width="9" height="7" rx="1" fill={c} /><rect x="19" y="5.5" width="9" height="7" rx="1" fill={c} /></g>
        : <g><rect x="3.6" y="3.8" width="26.8" height="10.4" rx="1" fill="#e2e8f0" stroke="#64748b" strokeWidth="0.6" /><rect x="5" y="5.2" width="24" height="1.4" rx="0.7" fill="#ffffff" /><rect x="9" y="8.2" width="16" height="4.2" rx="1.2" fill={c} /><rect x="11" y="9.4" width="12" height="1.2" rx="0.6" fill="#ffffff55" /></g>)}
    </svg>
  );
}

// 꽂힌 케이블 (실물 포트 그림 위에 얹음)
function Plug({ link, copper }) {
  if (!link) return null;
  const c = CABLE(link.cable || (copper ? 'UTP' : 'DAC'));
  return copper
    ? <span className="absolute left-[16%] right-[16%] top-[30%] bottom-[6%] rounded-[2px] shadow" style={{ background: c }}><span className="absolute left-[25%] right-[25%] top-[25%] h-[14%] rounded bg-white/40" /></span>
    : <span className="absolute left-[12%] right-[12%] top-[22%] bottom-[22%] rounded-[2px] bg-slate-200 border border-slate-500 shadow"><span className="absolute left-[22%] right-[22%] top-[30%] bottom-[30%] rounded" style={{ background: c }} /></span>;
}

function PortArt({ p, link, art }) {
  const copper = p.kind === 'rj45' || p.kind === 'mgmt';
  const img = copper ? art?.rj45 : art?.sfp;
  if (img) {   // 스텐실 포트 그림 (2026-12-28)
    return (
      <span className={`relative h-full block ${p.kind === 'fc' ? 'ring-2 ring-orange-500 rounded-[2px]' : ''}`}>
        <img src={img} alt="" draggable={false} className="h-full w-auto block pointer-events-none" />
        <Plug link={link} copper={copper} />
      </span>
    );
  }
  if (copper) return <Rj45 link={link} />;
  return <Sfp link={link} fc={p.kind === 'fc'} />;
}

// 카드 테두리·이름표 색 (RJ45 회색 · SFP 하늘 · FC 주황)
// (2026-12-22) 카드를 넣으면 그 슬롯의 빈 덮개(구멍 뚫린 판)가 비쳐 보이지 않게 카드 브래킷(금속판)으로 덮는다
const BRACKET = {
  background: 'linear-gradient(180deg, #f8fafc 0%, #e2e8f0 18%, #cbd5e1 55%, #b6c2d1 100%)',
  boxShadow: 'inset 0 1px 0 #ffffff, inset 0 -1px 0 #94a3b8, 0 1px 2px rgba(15,23,42,.35)',
};
const KIND_BORDER = { rj45: 'border-slate-600', sfp: 'border-sky-500', fc: 'border-orange-500' };
const KIND_TAG = { rj45: 'bg-slate-700', sfp: 'bg-sky-600', fc: 'bg-orange-600' };

const pos = ([x, y, w, h]) => ({ left: `${x}%`, top: `${y}%`, width: `${w}%`, height: `${h}%` });

export default function RearPhoto({ face, risers, cat, ports, links, pick, setPick, busy, onDropCard, onRemoveCard, onUpload }) {
  const [over, setOver] = useState(null);
  const fileRef = useRef(null);
  const byId = Object.fromEntries(ports.map((p) => [p.id, p]));
  const L = face.layout;
  const art = useRearCards();
  const vendor = faceVendor(face);
  const [imgSize, setImgSize] = useState(null);   // 후면 그림 원래 크기 → 슬롯 모양(가로÷세로)
  const dragData = (e) => { try { return JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return null; } };
  return (
    <div className="flex-1 min-w-0">
      <div className="relative w-full select-none rounded-lg overflow-hidden border border-slate-300 bg-slate-200 shadow-inner">
        <img src={face.url} alt="서버 후면" className="w-full h-auto block pointer-events-none" draggable={false}
          onLoad={(e) => setImgSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
        {L.risers.map((t, ri) => t.slots.map((rect, si) => {
          const r = risers[ri];
          const c = r?.cards?.[si];
          const card = c && cat.cards.find((x) => x.key === c);
          const key = `${ri}-${si}`;
          const slotNo = t.nums?.[si] || L.risers.slice(0, ri).reduce((a, x, k) => a + Math.max(x.slots.length, risers[k]?.cards.length || 0), 0) + si + 1;
          const slotName = typeof slotNo === 'number' ? `S${slotNo}` : slotNo;  // OCP·FLOM 처럼 이름 있는 슬롯 (모델별 그림)
          const form = card && r ? boardForm(slotName, t.label) : null;
          const slotRatio = imgSize ? (rect[2] * imgSize.w) / (rect[3] * imgSize.h) : null;
          const real = card && r ? pickCardArt(art.items, { vendor, form, card, slotRatio }) : null;
          if (real) {   // 스텐실 실물 카드 그림 — 보드 카드(FLOM·OCP·NDC)와 Riser(PCIe) 카드 (2026-12-28)
            return (
              <div key={key} style={pos(rect)} className="absolute group" title={`${slotName} · ${real.vendor === 'Generic' ? card.label : `${real.name} (${card.label})`}`}>
                <img src={real.url} alt={real.name} draggable={false} className="absolute inset-0 w-full h-full pointer-events-none drop-shadow-[0_1px_1px_rgba(15,23,42,.45)]" />
                {real.ports.map((pr, pi) => {
                  const pid = `${r.id}s${si + 1}p${pi + 1}`;
                  const p = byId[pid];
                  if (!p) return null;
                  return (
                    <button key={pid} type="button" style={pos(pr)} onClick={() => setPick(pid)}
                      title={`${p.label}${p.speed ? ` · ${p.speed}` : ''}${links[pid] ? ` → ${links[pid].peer}${links[pid].cable ? ` (${links[pid].cable})` : ''}` : ' · 비어 있음'}`}
                      className={`absolute rounded-[2px] ${pick === pid ? 'ring-2 ring-blue-500 ring-offset-1' : links[pid] ? 'ring-2 ring-emerald-400 shadow-[0_0_6px_#34d399]' : 'hover:ring-2 hover:ring-blue-300'}`}>
                      <Plug link={links[pid]} copper={p.kind === 'rj45'} />
                      <span className={`absolute -top-[5px] left-1/2 -translate-x-1/2 w-[6px] h-[6px] rounded-full border border-white ${links[pid] ? 'bg-emerald-400 shadow-[0_0_4px_#34d399]' : 'bg-slate-400'}`} />
                    </button>
                  );
                })}
                <span className={`absolute left-0 ${rect[1] < 6 ? 'top-0' : '-top-[11px]'} text-[9px] leading-none font-bold text-white px-1 py-[2px] rounded whitespace-nowrap shadow ${KIND_TAG[card.kind] || KIND_TAG.rj45}`}>{real.vendor === 'Generic' ? card.label : `${real.name} · ${card.label}`}</span>
                <button type="button" onClick={() => onRemoveCard(ri, si)} disabled={busy} aria-label="카드 빼기"
                  className="absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full bg-slate-800 text-white items-center justify-center hidden group-hover:flex z-10"><X size={10} /></button>
              </div>
            );
          }
          if (card && r) {
            return (
              <div key={key} style={{ ...pos(rect), ...BRACKET }} className={`absolute group rounded-[3px] border-2 flex items-center pl-[2.5%] pr-[1.5%] ${KIND_BORDER[card.kind] || KIND_BORDER.rj45}`}
                title={`${slotName} · ${card.label}`}>
                <div className="relative flex items-center gap-[3%] h-[70%] flex-1 min-w-0 pl-[3%] pt-[2%]">
                  {Array.from({ length: card.ports }, (_, pi) => {
                    const pid = `${r.id}s${si + 1}p${pi + 1}`;
                    const p = byId[pid];
                    if (!p) return null;
                    return (
                      <button key={pid} type="button" onClick={() => setPick(pid)} title={`${p.label}${p.speed ? ` · ${p.speed}` : ''}${links[pid] ? ` → ${links[pid].peer}${links[pid].cable ? ` (${links[pid].cable})` : ''}` : ' · 비어 있음'}`}
                        className={`h-full relative rounded-[2px] ${pick === pid ? 'ring-2 ring-blue-500 ring-offset-1' : links[pid] ? 'ring-2 ring-emerald-400 shadow-[0_0_6px_#34d399]' : 'hover:ring-2 hover:ring-blue-300'}`}>
                        <PortArt p={p} link={links[pid]} art={art.ports} />
                        <span className={`absolute -top-[5px] left-1/2 -translate-x-1/2 w-[6px] h-[6px] rounded-full border border-white ${links[pid] ? 'bg-emerald-400 shadow-[0_0_4px_#34d399]' : 'bg-slate-400'}`} />
                      </button>
                    );
                  })}
                </div>
                <span aria-hidden className="absolute right-[1.2%] top-1/2 -translate-y-1/2 w-[7px] h-[7px] rounded-full bg-gradient-to-br from-slate-200 to-slate-500 border border-slate-500" />
                <span className={`absolute left-[2%] -top-[9px] text-[9px] leading-none font-bold text-white px-1 py-[2px] rounded whitespace-nowrap shadow ${KIND_TAG[card.kind] || KIND_TAG.rj45}`}>{card.label}</span>
                <button type="button" onClick={() => onRemoveCard(ri, si)} disabled={busy} aria-label="카드 빼기"
                  className="absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full bg-slate-800 text-white items-center justify-center hidden group-hover:flex z-10"><X size={10} /></button>
              </div>
            );
          }
          return (
            <div key={key} style={pos(rect)} title={`${slotName} 빈 슬롯 — 카드를 끌어 놓기`}
              onDragOver={(e) => { e.preventDefault(); if (over !== key) setOver(key); }} onDragLeave={() => setOver(null)}
              onDrop={(e) => { e.preventDefault(); setOver(null); const x = dragData(e); if (x?.t === 'card') onDropCard(ri, si, x.key); }}
              className={`absolute rounded-[3px] transition flex items-center justify-center ${over === key ? 'bg-blue-500/30 ring-2 ring-blue-500' : 'hover:bg-blue-400/10 hover:ring-1 hover:ring-blue-400/60 ring-dashed'}`}>
              {over === key && <span className="text-[10px] font-bold text-blue-900 bg-white/80 px-1.5 rounded">{slotName}에 넣기</span>}
            </div>
          );
        }))}
        {byId.mgmt && (
          <button type="button" style={pos(L.mgmt)} onClick={() => setPick('mgmt')}
            title={`MGMT (iDRAC·iLO)${links.mgmt ? ` → ${links.mgmt.peer}${links.mgmt.cable ? ` (${links.mgmt.cable})` : ''}` : ' · 비어 있음'}`}
            className={`absolute rounded-[3px] ${pick === 'mgmt' ? 'ring-2 ring-blue-500 ring-offset-1' : links.mgmt ? 'ring-2 ring-emerald-400 shadow-[0_0_6px_#34d399]' : 'ring-2 ring-violet-500/70 hover:ring-blue-400'}`}>
            <span className={`absolute -top-[5px] -right-[5px] w-[7px] h-[7px] rounded-full border border-white ${links.mgmt ? 'bg-emerald-400' : 'bg-slate-400'}`} />
            {links.mgmt && <span className="absolute inset-[12%] rounded-[2px] opacity-90" style={{ background: CABLE(links.mgmt.cable || 'UTP') }} />}
            <span className="absolute -top-4 left-1/2 -translate-x-1/2 text-[9px] font-bold text-violet-700 bg-white/90 px-1 rounded whitespace-nowrap">MGMT</span>
          </button>
        )}
      </div>
      <div className="flex justify-between items-center mt-1 text-[11px] text-slate-500">
        <span className="flex items-center gap-3 flex-wrap">
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-emerald-400 shadow-[0_0_4px_#34d399]" />사용 중</span>
          <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-slate-400" />비어 있음</span>
          <span>· 빈 슬롯에 카드를 끌어 놓고, 포트를 누르면 연결 대상을 고릅니다</span>
        </span>
        <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onUpload(f); }} />
        {face.model_face
          ? <span title={`Visio 스텐실: ${face.stencil || face.model_face}`} className="text-emerald-700">모델 그림: {face.model_face}</span>
          : <button type="button" className="hover:text-slate-800 underline" onClick={() => fileRef.current?.click()}>후면 사진 바꾸기</button>}
      </div>
    </div>
  );
}

// 사진이 없을 때: 올리기 버튼
export function RearPhotoUpload({ onUpload, busy }) {
  const ref = useRef(null);
  return (
    <>
      <input ref={ref} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onUpload(f); }} />
      <button type="button" disabled={busy} onClick={() => ref.current?.click()} title="서버 후면 사진을 올리면 모든 서버가 그 사진 위에서 포트를 편집합니다 (사진은 서버에만 저장)"
        className="text-[11px] text-slate-500 hover:text-slate-800 inline-flex items-center gap-1 underline">
        {busy ? <Loader2 size={11} className="animate-spin" /> : <ImagePlus size={11} />} 후면 사진 올리기
      </button>
    </>
  );
}
