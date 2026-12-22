import { useEffect, useState } from 'react';
import { Loader2, X, Link2, Unlink, GripVertical, Plus } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import RearPhoto, { RearPhotoUpload } from './RearPhoto';
import { fitRisers, useRearFace } from './rearFace';

/*
 * 장비 후면 포트 (2026-12-15 박동인) — 사이트 현황(scope=site)·사내 입고(scope=intake) 공통
 *  목적: 포트 여유 확인. 서버는 MGMT만 있는 그림에서 시작해 Riser·카드(NIC·HBA)를 끌어 넣는다.
 *  스위치는 포트 수만큼 그림. 포트를 누르면 연결 대상(같은 랙 장비·포트 또는 랙 밖 직접 입력)과 케이블 종류를 고른다.
 *  같은 랙 장비끼리는 한쪽에서 이으면 반대쪽도 같이 이어진다 (서버 assets/rear.py).
 */

const KIND_STYLE = {
  mgmt: 'border-violet-400', rj45: 'border-slate-400', sfp: 'border-sky-500', fc: 'border-orange-500',
};
const CABLE_COLOR = (c) => (
  /DAC|AOC/.test(c) ? 'bg-sky-500' : /광/.test(c) ? 'bg-amber-400' : /FC/.test(c) ? 'bg-orange-500' : /SAS/.test(c) ? 'bg-rose-500' : 'bg-emerald-500'
);
const sel = 'border border-slate-300 rounded-lg px-2 py-1.5 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-blue-400';

function Port({ p, link, active, onClick, compact }) {
  return (
    <button type="button" onClick={onClick} title={`${p.label}${p.speed ? ` · ${p.speed}` : ''}${link ? ` → ${link.peer}${link.cable ? ` (${link.cable})` : ''}` : ' · 비어 있음'}`}
      className={`relative ${compact ? 'w-7 h-6 text-[9px]' : 'w-9 h-7 text-[10px]'} rounded border-2 font-mono font-bold leading-none flex items-center justify-center transition
        ${KIND_STYLE[p.kind] || 'border-slate-400'} ${link ? 'bg-emerald-100 text-emerald-900' : 'bg-white text-slate-500'} ${active ? 'ring-2 ring-blue-500 ring-offset-1' : 'hover:ring-2 hover:ring-blue-300'}`}>
      {p.label.replace(/^S\d+-/, '')}
      {link && <span className={`absolute -bottom-1 left-1 right-1 h-1 rounded ${CABLE_COLOR(link.cable || '')}`} />}
    </button>
  );
}

// 포트 하나 연결 편집
function PortEditor({ dev, port, link, rack, cables, onSave, onClose, busy }) {
  const others = rack;
  const [mode, setMode] = useState(link?.text ? 'text' : 'dev');
  const [peer, setPeer] = useState(link?.dev ? String(link.dev) : '');
  const [pport, setPport] = useState(link?.port || '');
  const [text, setText] = useState(link?.text || '');
  const [cable, setCable] = useState(link?.cable || '');
  const [note, setNote] = useState(link?.note || '');
  const pd = others.find((d) => String(d.id) === peer);
  const choices = pd ? pd.ports.filter((p) => (!p.used || (link?.dev === pd.id && link?.port === p.id)) && !(pd.id === dev.id && p.id === port.id)) : [];
  const ok = mode === 'text' ? !!text.trim() : !!(peer && pport);
  return (
    <div className="mt-3 border border-blue-200 bg-blue-50/50 rounded-xl p-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-xs text-slate-500">{port.group}</div>
          <div className="font-bold text-slate-800">{port.label}{port.speed ? <span className="text-xs font-normal text-slate-500"> · {port.speed}</span> : null}</div>
          <div className="text-xs mt-0.5">{link ? <>지금: <b>{link.peer}</b>{link.cable ? ` · ${link.cable}` : ''}</> : <span className="text-slate-500">비어 있음</span>}</div>
        </div>
        <button onClick={onClose} className="p-1 rounded hover:bg-white" aria-label="닫기"><X size={16} /></button>
      </div>
      <div className="flex gap-1 mt-2 text-xs">
        {[['dev', '같은 랙 장비'], ['text', '랙 밖 (직접 입력)']].map(([k, t]) => (
          <button key={k} type="button" onClick={() => setMode(k)} className={`px-2.5 py-1 rounded-lg border ${mode === k ? 'bg-slate-900 text-white border-slate-900' : 'bg-white border-slate-300 text-slate-600'}`}>{t}</button>
        ))}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-2">
        {mode === 'dev' ? <>
          <select className={sel} value={peer} onChange={(e) => { setPeer(e.target.value); setPport(''); }}>
            <option value="">장비 고르기</option>
            {others.map((d) => <option key={d.id} value={d.id}>{d.name} (여유 {d.free}/{d.total})</option>)}
          </select>
          <select className={sel} value={pport} onChange={(e) => setPport(e.target.value)} disabled={!pd}>
            <option value="">{pd ? `포트 고르기 (빈 포트 ${choices.length})` : '먼저 장비'}</option>
            {choices.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select>
        </> : (
          <input className={`${sel} sm:col-span-2`} value={text} onChange={(e) => setText(e.target.value)} placeholder="예: Core-SW 1/0/23, 고객 스위치 Gi1/0/5" />
        )}
        <select className={sel} value={cable} onChange={(e) => setCable(e.target.value)}>
          <option value="">케이블 종류</option>
          {cables.map((c) => <option key={c}>{c}</option>)}
        </select>
        <input className={sel} value={note} onChange={(e) => setNote(e.target.value)} placeholder="메모 (라벨·길이 등)" />
      </div>
      <div className="flex justify-end gap-2 mt-3">
        {link && <button className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-200 text-red-600 text-sm hover:bg-red-50" disabled={busy}
          onClick={() => onSave(null)}><Unlink size={14} /> 연결 끊기</button>}
        <button className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 text-white text-sm font-semibold disabled:opacity-40" disabled={busy || !ok}
          onClick={() => onSave(mode === 'text' ? { text, cable, note } : { dev: Number(peer), port: pport, cable, note })}>
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Link2 size={14} />} 연결 저장
        </button>
      </div>
      {mode === 'dev' && <p className="text-[11px] text-slate-500 mt-1">같은 랙 장비끼리는 상대 장비 포트에도 자동으로 이어집니다.</p>}
    </div>
  );
}

export default function RearPanel({ scope, deviceId, showToast, onChanged }) {
  const [d, setD] = useState(null);
  const [pick, setPick] = useState(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(null);   // 끌어 놓는 자리 표시
  const [face, uploadFace] = useRearFace(d?.device?.model || '');  // 서버 후면 사진 (모델별 그림 > 공용 사진, 2026-12-22)
  const [upBusy, setUpBusy] = useState(false);
  const url = `/api/rear/${scope}/${deviceId}/`;
  useEffect(() => {
    let live = true;
    apiJson(url).then((x) => { if (live) setD(x); }).catch((e) => showToast?.(e.message, 'error'));
    return () => { live = false; };
  }, [url]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = (payload, msg) => {
    setBusy(true);
    return apiJson(url, jsonBody('PUT', payload))
      .then((x) => { setD(x); if (msg) showToast?.(msg); onChanged?.(); return x; })
      .catch((e) => { showToast?.(e.message, 'error'); throw e; })
      .finally(() => setBusy(false));
  };

  if (!d) return <div className="py-6 text-center text-slate-400 text-sm"><Loader2 className="animate-spin inline" size={16} /> 후면 포트 불러오는 중…</div>;
  const dev = d.device;
  const cat = d.catalog;
  const links = dev.links;
  const byId = Object.fromEntries(dev.ports.map((p) => [p.id, p]));
  const lay = dev.layout;
  const risers = lay.risers || [];

  // 구성 바꾸기 (Riser·카드 넣기/빼기)
  const linkedIn = (prefix) => Object.keys(links).filter((pid) => pid.startsWith(prefix)).length;
  const setRisers = (next, msg) => save({ layout: { risers: next } }, msg);
  const dropOnSlot = (ri, si, card) => {
    const next = risers.map((r, k) => (k === ri ? { ...r, cards: r.cards.map((c, j) => (j === si ? card : c)) } : r));
    setRisers(next, `${cat.cards.find((c) => c.key === card)?.label}를 넣었습니다.`);
  };
  const addRiser = (kind) => {
    if (risers.length >= cat.max_risers) { showToast?.(`Riser는 ${cat.max_risers}개까지 넣을 수 있습니다.`, 'warning'); return; }
    const n = Math.max(0, ...risers.map((r) => Number(r.id.slice(1)))) + 1;
    const slots = cat.risers.find((r) => r.key === kind).slots;
    setRisers([...risers, { id: `r${n}`, kind, cards: Array(slots).fill(null) }], 'Riser를 넣었습니다.');
  };
  const removeCard = (ri, si) => {
    const r = risers[ri];
    const n = linkedIn(`${r.id}s${si + 1}p`);
    if (n && !window.confirm(`이 카드 포트의 연결 ${n}개도 양쪽 다 끊깁니다. 뺄까요?`)) return;
    setRisers(risers.map((x, k) => (k === ri ? { ...x, cards: x.cards.map((c, j) => (j === si ? null : c)) } : x)), '카드를 뺐습니다.');
  };
  const removeRiser = (ri) => {
    const r = risers[ri];
    const n = linkedIn(`${r.id}s`);
    if (r.cards.some(Boolean) && !window.confirm(`Riser와 꽂힌 카드를 함께 뺍니다.${n ? ` 연결 ${n}개도 끊깁니다.` : ''} 뺄까요?`)) return;
    setRisers(risers.filter((_, k) => k !== ri), 'Riser를 뺐습니다.');
  };
  const dropOnPhoto = (ri, si, card) => {
    const next = fitRisers(risers, face.layout).map((r, k) => (k === ri ? { ...r, cards: r.cards.map((c, j) => (j === si ? card : c)) } : r));
    setRisers(next, `${cat.cards.find((c) => c.key === card)?.label}를 넣었습니다.`);
  };
  const doUpload = (f) => {
    setUpBusy(true);
    uploadFace(f).then(() => showToast?.('후면 사진을 올렸습니다. 모든 서버가 이 사진으로 보입니다.'))
      .catch((e) => showToast?.(e.message, 'error')).finally(() => setUpBusy(false));
  };
  const cardPalette = cat.cards.map((c) => (
    <div key={c.key} draggable onDragStart={(e) => e.dataTransfer.setData('text/plain', JSON.stringify({ t: 'card', key: c.key }))}
      className={`cursor-grab active:cursor-grabbing select-none text-xs px-2 py-1.5 rounded-lg bg-white border-2 ${KIND_STYLE[c.kind]} flex items-center gap-1`}><GripVertical size={12} className="text-slate-400" />{c.label}</div>
  ));
  const dragData = (e) => { try { return JSON.parse(e.dataTransfer.getData('text/plain')); } catch { return null; } };
  const allow = (key) => (e) => { e.preventDefault(); if (over !== key) setOver(key); };

  // Parts 정보의 NIC·HBA로 후면 채우기 (사내 입고 서버, 2026-12-21)
  const partsCards = d.parts_cards || [];
  const sortKeys = (xs) => xs.slice().sort().join(',');
  const partsDone = partsCards.length > 0 && sortKeys(partsCards.map((c) => c.key)) === sortKeys(risers.flatMap((r) => r.cards.filter(Boolean)));
  const fromParts = () => {
    const nLinks = Object.keys(links).filter((k) => k !== 'mgmt').length;
    const hasCards = risers.some((r) => r.cards.some(Boolean));
    if (hasCards && !window.confirm(`지금 후면 카드 구성을 Parts 정보 기준으로 바꿉니다.${nLinks ? ` 카드가 바뀌거나 없어지는 슬롯의 연결은 양쪽 다 끊깁니다 (지금 연결 ${nLinks}개).` : ''} 바꿀까요?`)) return;
    setBusy(true);
    apiJson(`/api/rear/intake/${deviceId}/from-parts/`, jsonBody('POST', {}))
      .then((x) => { setD(x); showToast?.(`Parts 정보대로 카드 ${x.result.made}장을 넣었습니다.${x.result.left.length ? ` (슬롯이 모자라 ${x.result.left.length}장은 못 넣음)` : ''}`); onChanged?.(); })
      .catch((e) => showToast?.(e.message, 'error')).finally(() => setBusy(false));
  };
  const port = pick ? byId[pick] : null;
  const savePort = (val) => save({ links: { [pick]: val } }, val ? '연결을 저장했습니다.' : '연결을 끊었습니다.').then(() => setPick(null)).catch(() => {});
  const slotNo = (ri, si) => risers.slice(0, ri).reduce((a, r) => a + r.cards.length, 0) + si + 1;

  return (
    <section className="border border-slate-200 rounded-xl p-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h4 className="text-sm font-bold text-slate-800">후면 포트</h4>
        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-500 hidden sm:flex items-center gap-2">
            <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm border-2 border-violet-400" />MGMT</span>
            <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm border-2 border-slate-400" />RJ45</span>
            <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm border-2 border-sky-500" />SFP</span>
            <span className="flex items-center gap-1"><span className="w-3 h-3 rounded-sm border-2 border-orange-500" />FC</span>
          </span>
          <span className={`px-3 py-1 rounded-full text-sm font-bold ${dev.free ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-700'}`}>여유 {dev.free} / {dev.total}</span>
        </div>
      </div>

      {dev.type === 'server' && partsCards.length > 0 && (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 flex items-center justify-between gap-3 text-xs">
          <div className="min-w-0">
            <span className="font-semibold text-emerald-800">Parts 정보에 NIC·HBA {partsCards.length}장</span>
            <span className="text-emerald-900/80"> — {partsCards.map((c) => `${c.label}${c.onboard ? '(보드)' : ''}`).join(' · ')}</span>
          </div>
          {partsDone ? <span className="shrink-0 whitespace-nowrap text-emerald-700 font-semibold">✓ 후면에 들어가 있음</span>
            : <button type="button" disabled={busy} onClick={fromParts}
              className="shrink-0 whitespace-nowrap px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-semibold disabled:opacity-50">Parts에서 카드 넣기</button>}
        </div>
      )}

      {dev.type === 'server' && face?.url && (
        <div className="mt-3 flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <div className="text-[11px] font-semibold text-slate-500 mr-1">카드 끌어서 넣기</div>
            {cardPalette}
          </div>
          <RearPhoto face={face} risers={risers} cat={cat} ports={dev.ports} links={links} pick={pick} setPick={setPick} busy={busy || upBusy}
            onDropCard={dropOnPhoto} onRemoveCard={removeCard} onUpload={doUpload} />
        </div>
      )}

      {dev.type === 'server' && face && !face.url && (
        <div className="mt-3 flex flex-col lg:flex-row gap-3">
          {/* 부품 상자 */}
          <div className="lg:w-40 shrink-0 flex lg:flex-col flex-wrap gap-1.5">
            <div className="text-[11px] font-semibold text-slate-500 w-full">끌어서 넣기</div>
            {cat.risers.map((r) => (
              <div key={r.key} draggable onDragStart={(e) => e.dataTransfer.setData('text/plain', JSON.stringify({ t: 'riser', key: r.key }))}
                onClick={() => addRiser(r.key)} title="끌어 놓거나 눌러서 추가"
                className="cursor-grab active:cursor-grabbing select-none text-xs px-2 py-1.5 rounded-lg bg-slate-800 text-white flex items-center gap-1"><GripVertical size={12} />{r.label}</div>
            ))}
            {cat.cards.map((c) => (
              <div key={c.key} draggable onDragStart={(e) => e.dataTransfer.setData('text/plain', JSON.stringify({ t: 'card', key: c.key }))}
                className={`cursor-grab active:cursor-grabbing select-none text-xs px-2 py-1.5 rounded-lg bg-white border-2 ${KIND_STYLE[c.kind]} flex items-center gap-1`}><GripVertical size={12} className="text-slate-400" />{c.label}</div>
            ))}
          </div>
          {/* 서버 뒷면 그림 */}
          <div className="flex-1 min-w-0 bg-slate-800 rounded-xl p-3 flex gap-3 items-stretch overflow-x-auto"
            onDragOver={allow('chassis')} onDragLeave={() => setOver(null)}
            onDrop={(e) => { e.preventDefault(); setOver(null); const x = dragData(e); if (x?.t === 'riser') addRiser(x.key); else if (x?.t === 'card') showToast?.('카드는 Riser의 빈 슬롯에 놓아 주세요.', 'warning'); }}>
            <div className="flex flex-col items-center justify-center gap-1 px-2 border-r border-slate-600 shrink-0">
              <span className="text-[10px] text-slate-300">관리</span>
              <Port p={byId.mgmt} link={links.mgmt} active={pick === 'mgmt'} onClick={() => setPick('mgmt')} />
            </div>
            {risers.map((r, ri) => (
              <div key={r.id} className="bg-slate-700/60 rounded-lg p-2 min-w-[180px] shrink-0">
                <div className="flex items-center justify-between text-[10px] text-slate-300 mb-1.5">
                  <span>Riser {ri + 1} · {r.cards.length}슬롯</span>
                  <button onClick={() => removeRiser(ri)} className="hover:text-white" aria-label="Riser 빼기" disabled={busy}><X size={12} /></button>
                </div>
                <div className="flex flex-col gap-1.5">
                  {r.cards.map((c, si) => {
                    const key = `${r.id}-${si}`;
                    const card = c && cat.cards.find((x) => x.key === c);
                    return (
                      <div key={si} onDragOver={c ? undefined : allow(key)} onDragLeave={() => setOver(null)}
                        onDrop={c ? undefined : (e) => { e.preventDefault(); e.stopPropagation(); setOver(null); const x = dragData(e); if (x?.t === 'card') dropOnSlot(ri, si, x.key); }}
                        className={`rounded-md min-h-[44px] px-2 py-1 flex items-center gap-2 ${c ? 'bg-slate-100' : `border-2 border-dashed ${over === key ? 'border-blue-400 bg-blue-500/20' : 'border-slate-500'}`}`}>
                        <span className={`text-[10px] font-mono shrink-0 ${c ? 'text-slate-500' : 'text-slate-400'}`}>S{slotNo(ri, si)}</span>
                        {card ? <>
                          <div className="flex gap-1 flex-wrap flex-1">
                            {Array.from({ length: card.ports }, (_, pi) => {
                              const pid = `${r.id}s${si + 1}p${pi + 1}`;
                              return byId[pid] ? <Port key={pid} p={byId[pid]} link={links[pid]} active={pick === pid} onClick={() => setPick(pid)} compact /> : null;
                            })}
                          </div>
                          <span className="text-[10px] text-slate-500 hidden xl:inline whitespace-nowrap">{card.label}</span>
                          <button onClick={() => removeCard(ri, si)} className="text-slate-400 hover:text-red-600" aria-label="카드 빼기" disabled={busy}><X size={12} /></button>
                        </> : <span className="text-[10px] text-slate-400">카드를 끌어 놓기</span>}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
            {risers.length < cat.max_risers && (
              <div className={`rounded-lg border-2 border-dashed min-w-[120px] flex flex-col items-center justify-center text-[11px] gap-1 px-2 shrink-0 ${over === 'chassis' ? 'border-blue-400 text-blue-200 bg-blue-500/10' : 'border-slate-600 text-slate-400'}`}>
                <Plus size={14} /> Riser를 끌어 놓기
              </div>
            )}
          </div>
        </div>
      )}

      {dev.type === 'server' && face && !face.url && <div className="mt-1 text-right"><RearPhotoUpload onUpload={doUpload} busy={upBusy} /></div>}

      {dev.type === 'switch' && (
        <div className="mt-3">
          <div className="flex items-center gap-2 text-xs text-slate-600 mb-2">
            <span>포트</span>
            <select className={sel} value={lay.ports} disabled={busy} onChange={(e) => save({ layout: { ...lay, ports: Number(e.target.value) } }, '포트 수를 바꿨습니다.').catch(() => {})}>
              {cat.switch_ports.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
            <span>업링크</span>
            <select className={sel} value={lay.uplinks} disabled={busy} onChange={(e) => save({ layout: { ...lay, uplinks: Number(e.target.value) } }, '업링크 수를 바꿨습니다.').catch(() => {})}>
              {[0, 2, 4, 6, 8].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <div className="bg-slate-800 rounded-xl p-3 overflow-x-auto">
            <div className="flex flex-wrap gap-4 items-center">
              <div className="grid grid-flow-col grid-rows-2 gap-1">
                {dev.ports.filter((p) => p.group === '포트').map((p) => <Port key={p.id} p={p} link={links[p.id]} active={pick === p.id} onClick={() => setPick(p.id)} compact />)}
              </div>
              {lay.uplinks > 0 && <div className="grid grid-flow-col grid-rows-2 gap-1 pl-3 border-l border-slate-600">
                {dev.ports.filter((p) => p.group === '업링크').map((p) => <Port key={p.id} p={{ ...p, kind: 'sfp' }} link={links[p.id]} active={pick === p.id} onClick={() => setPick(p.id)} compact />)}
              </div>}
              <div className="pl-3 border-l border-slate-600"><Port p={byId.mgmt} link={links.mgmt} active={pick === 'mgmt'} onClick={() => setPick('mgmt')} compact /></div>
            </div>
          </div>
        </div>
      )}

      {!dev.editable && <p className="text-sm text-slate-500 mt-2">이 장비 종류(스토리지·KVM)의 후면 구성은 다음 단계에서 추가합니다.</p>}

      {port && <PortEditor key={pick} dev={dev} port={port} link={links[pick]} rack={d.rack} cables={cat.cables} busy={busy}
        onSave={savePort} onClose={() => setPick(null)} />}

      {Object.keys(links).length > 0 && (
        <table className="w-full text-xs mt-3">
          <thead><tr className="text-left text-slate-500"><th className="py-1 font-semibold">포트</th><th className="py-1 font-semibold">연결 대상</th><th className="py-1 font-semibold">케이블</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {dev.ports.filter((p) => links[p.id]).map((p) => (
              <tr key={p.id} className="cursor-pointer hover:bg-slate-50" onClick={() => setPick(p.id)}>
                <td className="py-1 font-mono font-semibold">{p.label}</td><td className="py-1">{links[p.id].peer}</td><td className="py-1">{links[p.id].cable || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
