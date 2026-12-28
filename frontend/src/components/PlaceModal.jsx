import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, LayoutGrid, Loader2, AlertTriangle, CheckCircle2, Search, Server, HardDrive, Wand2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { buildingGroups } from './siteStandard';
import { Elevation, RackTabs } from './RackMoveModal';
import { busyAt, findBuilding, useFit } from './rackShared';

/*
 * 랙에 직접 배치 (2026-12-16 강민수: 자동 말고 내가 고른 곳으로)
 *  왼쪽 = 아직 랙에 없는 H/W 현황 장비 (서버/스토리지, 찾기, 현장별) — 높이(U)는 모델명으로 추정, 바꿀 수 있음
 *  오른쪽 = 건물(사이트 순서)·랙을 골라 구성도. 장비를 빈 U 로 끌어 놓거나, 장비를 누르고 빈 U 를 누름 → '배치 예정'(초록 점선)
 *  여러 대를 여러 랙에 예정으로 쌓은 뒤 아래 「N대 배치」. 먼저 서버에서 검사(dry_run): 겹침·높이·이미 배치·같은 호스트명((2) 붙임)
 *  POST /api/field-assets/place-manual/ — 전부 되거나 전부 취소. 예전 자동 배치는 아래 작은 버튼으로 남김
 */
const SIZES = [1, 2, 3, 4, 5, 6, 8, 10];
const bn = (s) => String(s || '').replace(/[\s/\-_.]+/g, '').toUpperCase();

// 현장 이름으로 건물 추정: 'P1 D/C DM' → 이름이 'P1 D/C' 인 건물 (가장 길게 맞는 것)
function guessBuilding(siteData, siteGroup) {
  const sg = bn(siteGroup);
  let best = null;
  for (const c of siteData) for (const b of c.buildings || []) {
    const n = bn(b.name);
    if (n && sg.startsWith(n) && (!best || n.length > bn(best.name).length)) best = b;
  }
  return best;
}

// 종류 탭. 납품에서 쓸 때는 스위치도 (2026-12-28: endpoint·title·types 를 바꿔 납품 › 입고 장비 배치에도 씀)
const DEFAULT_TYPES = [['server', '서버', Server], ['storage', '스토리지', HardDrive]];
const typeOf = (a) => (a.hw_type === 'storage' || a.hw_type === 'switch' ? a.hw_type : 'server');

export default function PlaceModal({ assets, hwType, siteData, onClose, onDone, onAuto, showToast,
  endpoint = '/api/field-assets/place-manual/', title = '랙에 배치', types = DEFAULT_TYPES }) {
  const [type, setType] = useState(hwType);
  const [q, setQ] = useState('');
  const [sizes, setSizes] = useState({});        // 장비 id → 높이(U) 바꾼 값
  const [picked, setPicked] = useState(null);    // 고른 장비 id
  const [drag, setDrag] = useState(null);
  const [hover, setHover] = useState(null);
  const [pending, setPending] = useState([]);    // [{ id, rack_id, start_u, size_u }]
  const [checkRaw, setCheck] = useState(null);
  const [saving, setSaving] = useState(false);
  const groups = useMemo(() => buildingGroups(siteData), [siteData]);
  const [bId, setBId] = useState(null);
  const dst = bId ? findBuilding(siteData, bId) : null;
  const racks = dst?.b.racks || [];
  const [rId, setRId] = useState(null);
  const rack = racks.find(r => r.id === rId) || racks[0] || null;

  const sizeOf = (a) => sizes[a.id] || a.size_u_guess || 1;
  const byId = useMemo(() => Object.fromEntries(assets.map(a => [a.id, a])), [assets]);
  const pendingOf = (id) => pending.find(p => p.id === id);
  const counts = Object.fromEntries(types.map(([t]) => [t, assets.filter(a => typeOf(a) === t).length]));
  const list = useMemo(() => {
    const t = q.trim().toLowerCase();
    return assets.filter(a => typeOf(a) === type)
      .filter(a => !t || [a.hostname, a.site_group, a.model_name, a.complex].some(v => (v || '').toLowerCase().includes(t)))
      .sort((x, y) => (x.site_group || '').localeCompare(y.site_group || '', 'ko', { numeric: true }) || x.hostname.localeCompare(y.hostname, 'ko', { numeric: true }));
  }, [assets, type, q]);
  const bySite = useMemo(() => {
    const m = new Map();
    for (const a of list) { const k = a.site_group || '현장 미지정'; if (!m.has(k)) m.set(k, []); m.get(k).push(a); }
    return [...m.entries()];
  }, [list]);

  useEffect(() => {
    const onEsc = (e) => { if (e.key === 'Escape' && !saving) onClose(); };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [saving, onClose]);

  // 장비를 고르면 (건물을 아직 안 골랐을 때) 현장 이름으로 건물을 추정해 열어 줌
  const pick = (a) => {
    setPicked(p => (p === a.id ? null : a.id));
    if (!bId) {
      const b = guessBuilding(siteData, a.site_group);
      if (b) { setBId(b.id); setRId(b.racks?.[0]?.id || null); }
    }
  };
  const pickBuilding = (id) => { setBId(id); const f = findBuilding(siteData, id); setRId(f?.b.racks?.[0]?.id || null); };

  // 이 랙에 이미 예정된 장비까지 보고 겹침 검사
  const busy = (rk, start, size, exceptId) => busyAt(rk, start, size) || pending
    .filter(p => p.rack_id === rk.id && p.id !== exceptId)
    .map(p => (start <= p.start_u + p.size_u - 1 && start + size - 1 >= p.start_u ? `배치 예정인 [${byId[p.id]?.hostname}] 와 겹칩니다.` : null))
    .find(Boolean) || null;

  const place = (id, u) => {
    const a = byId[id];
    if (!a || !rack) return;
    const size = sizeOf(a);
    const start = u - Math.floor((size - 1) / 2);
    const err = busy(rack, start, size, id);
    if (err) { showToast(err, 'error'); return; }
    setPending(ps => [...ps.filter(p => p.id !== id), { id, rack_id: rack.id, start_u: start, size_u: size }]);
    setPicked(null);
  };
  const unplace = (id) => setPending(ps => ps.filter(p => p.id !== id));

  // 서버에서 미리 검사 (예정이 바뀔 때마다)
  const pendingKey = JSON.stringify(pending);
  useEffect(() => {
    if (!pending.length) return undefined;
    let live = true;
    const t = setTimeout(() => {
      apiJson(endpoint, jsonBody('POST', { items: pending, dry_run: true }))
        .then(r => live && setCheck({ ...r, key: pendingKey }))
        .catch(e => live && setCheck({ problems: [e.message], items: [], key: pendingKey }));
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [pending, pendingKey, endpoint]);

  const run = () => {
    setSaving(true);
    apiJson(endpoint, jsonBody('POST', { items: pending }))
      .then(r => { showToast(`${r.placed}대를 랙에 배치했습니다.`); setPending([]); onDone?.(r); })
      .catch(e => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };

  const maxTotal = Math.max(42, rack?.total_u_space || 42);
  const [bodyRef, px] = useFit(maxTotal);
  const pickedA = picked ? byId[picked] : null;
  const dragA = drag ? byId[drag] : null;
  const ghosts = rack ? [
    ...pending.filter(p => p.rack_id === rack.id).map(p => ({ start: p.start_u, size: p.size_u, label: byId[p.id]?.hostname, tone: 'pending' })),
    ...(hover && dragA ? [{ start: hover.start, size: sizeOf(dragA), label: dragA.hostname, error: hover.error }] : []),
  ] : [];
  // 지금 예정과 같은 검사 결과만 쓰고, 아직 안 왔으면 '확인 중'
  const check = !pending.length ? null : checkRaw?.key === pendingKey ? checkRaw : { loading: true };
  const ok = check && !check.loading && check.problems?.length === 0;
  const rackNames = useMemo(() => Object.fromEntries(siteData.flatMap(c => (c.buildings || []).flatMap(b => (b.racks || []).map(r => [r.id, `${b.name} › ${r.name}`])))), [siteData]);
  const where = (p) => rackNames[p.rack_id] || '';

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-2 sm:p-5">
      <div className="absolute inset-0 bg-slate-900/45 backdrop-blur-[2px]" onClick={() => !saving && onClose()} />
      <div role="dialog" aria-modal="true" aria-label={title} className="relative w-full max-w-[1280px] h-[min(940px,96vh)] bg-white rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-200 flex items-center gap-3">
          <LayoutGrid className="text-violet-600" size={20} />
          <h2 className="text-base font-bold text-slate-900">{title}</h2>
          <p className="hidden lg:block text-xs text-slate-500">왼쪽 장비를 오른쪽 랙의 빈 U로 끌어 놓으세요 (또는 장비를 누르고 빈 U를 누르기). 여러 대를 놓은 뒤 아래에서 한 번에 배치합니다.</p>
          <button onClick={onClose} disabled={saving} className="ml-auto p-2 rounded-xl text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={20} /></button>
        </div>

        <div className="flex-1 min-h-0 grid grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
          {/* 미배치 장비 */}
          <section aria-label="미배치 장비" className="min-h-0 flex flex-col bg-slate-50 border-r border-slate-200">
            <div className="p-3 space-y-2 border-b border-slate-200">
              <div role="tablist" aria-label="종류" className="inline-flex p-0.5 bg-slate-200/70 rounded-lg text-sm">
                {types.map(([t, l, Icon]) => (
                  <button key={t} role="tab" aria-selected={type === t} onClick={() => setType(t)}
                    className={`px-3 py-1 rounded-md inline-flex items-center gap-1.5 ${type === t ? 'bg-white shadow-sm font-semibold text-slate-900' : 'text-slate-500'}`}>
                    <Icon size={14} /> {l} <span className="text-xs text-slate-400">{counts[t]}</span>
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-1.5 bg-white border border-slate-300 rounded-lg px-2.5">
                <Search size={14} className="text-slate-400" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="호스트명·현장·모델 찾기" aria-label="미배치 장비 찾기" className="flex-1 py-1.5 text-sm outline-none" />
              </label>
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto p-2">
              {!bySite.length && <p className="text-sm text-slate-400 p-3">배치할 장비가 없습니다.</p>}
              {bySite.map(([site, items]) => (
                <div key={site} className="mb-2">
                  <div className="px-1.5 py-1 text-[11px] font-semibold text-slate-500 sticky top-0 bg-slate-50">{site} · {items.length}</div>
                  {items.map(a => {
                    const p = pendingOf(a.id);
                    const on = picked === a.id;
                    return (
                      <div key={a.id} draggable={!p} data-asset={a.hostname}
                        onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', `fa${a.id}`); setDrag(a.id); setPicked(a.id); }}
                        onDragEnd={() => { setDrag(null); setHover(null); }}
                        onClick={() => !p && pick(a)}
                        className={`flex items-center gap-2 px-2 py-1.5 rounded-lg mb-0.5 border ${p ? 'bg-emerald-50 border-emerald-200' : on ? 'bg-blue-600 text-white border-blue-600 cursor-grab' : 'bg-white border-slate-200 hover:border-blue-400 cursor-grab'}`}>
                        <div className="min-w-0 flex-1">
                          <div className={`text-[13px] font-semibold font-mono truncate ${p ? 'text-emerald-800' : ''}`}>{a.hostname}</div>
                          <div className={`text-[11px] truncate ${on ? 'text-blue-100' : 'text-slate-500'}`}>
                            {p ? <>→ {where(p)} · U{p.start_u}{p.size_u > 1 ? `~${p.start_u + p.size_u - 1}` : ''}</> : (a.model_name || '모델 없음')}
                          </div>
                        </div>
                        {p ? (
                          <button onClick={(e) => { e.stopPropagation(); unplace(a.id); }} className="text-xs text-emerald-700 hover:text-red-600 px-1" aria-label={`${a.hostname} 배치 취소`}>취소</button>
                        ) : (
                          <select aria-label={`${a.hostname} 높이`} value={sizeOf(a)} onClick={(e) => e.stopPropagation()} onChange={(e) => setSizes(s => ({ ...s, [a.id]: Number(e.target.value) }))}
                            className={`text-xs rounded border px-1 py-0.5 ${on ? 'bg-blue-500 border-blue-300 text-white' : 'border-slate-300 bg-white'}`}>
                            {SIZES.map(n => <option key={n} value={n}>{n}U</option>)}
                          </select>
                        )}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          </section>

          {/* 놓을 랙 */}
          <section aria-label="놓을 랙" className="min-h-0 flex flex-col p-4">
            <div className="flex items-center gap-2 mb-2">
              <select aria-label="건물" value={bId || ''} onChange={(e) => pickBuilding(Number(e.target.value))} className="border border-slate-300 rounded-lg px-2 py-1 text-sm bg-white min-w-[240px]">
                <option value="" disabled>건물을 고르세요</option>
                {groups.map(g => (
                  <optgroup key={g.key} label={g.label}>
                    {g.items.map(({ b, label }) => <option key={b.id} value={b.id}>{label}</option>)}
                  </optgroup>
                ))}
              </select>
              {dst && <span className="text-xs text-slate-500">{dst.c.name} · 랙 {racks.length}개</span>}
            </div>
            {!dst ? (
              <div className="flex-1 flex items-center justify-center text-sm text-slate-400 text-center px-6">건물을 고르세요.<br />왼쪽 장비를 누르면 현장 이름으로 건물을 찾아 열어 줍니다.</div>
            ) : !racks.length ? (
              <div className="flex-1 flex items-center justify-center text-sm text-slate-400">이 건물에는 랙이 없습니다. 사이트 현황에서 랙을 먼저 만들어 주세요.</div>
            ) : (
              <>
                <RackTabs racks={racks} value={rack?.id} onChange={setRId} label="랙" />
                <div ref={bodyRef} className="flex-1 min-h-0 mt-2 flex justify-center overflow-hidden">
                  <div>
                    <div className="text-[11px] text-slate-500 mb-1 pl-6">{rack.name} · {(rack.servers || []).length}대 · {pickedA ? <b className="text-blue-700">{pickedA.hostname} ({sizeOf(pickedA)}U) — 빈 U를 누르거나 끌어 놓으세요</b> : '빈 U에 놓으세요'}</div>
                    <Elevation rack={rack} px={px} width={320} ghosts={ghosts}
                      onOver={drag ? (e, u) => { e.preventDefault(); const a = byId[drag]; const size = sizeOf(a); const st = u - Math.floor((size - 1) / 2); if (hover?.start !== st) setHover({ start: st, error: busy(rack, st, size, a.id) }); } : undefined}
                      onLeave={() => setHover(null)}
                      onDrop={(e, u) => { e.preventDefault(); const id = drag; setDrag(null); setHover(null); if (id) place(id, u); }}
                      onEmptyClick={picked ? (u) => place(picked, u) : undefined} />
                  </div>
                </div>
              </>
            )}
          </section>
        </div>

        {/* 확인 줄 */}
        <div className="border-t border-slate-200 px-5 py-3 flex flex-wrap items-center gap-x-6 gap-y-2 min-h-[64px]">
          <div className="min-w-0 flex-1 text-sm">
            {!pending.length ? <span className="text-slate-500">배치 예정 없음 — 장비를 랙의 빈 U에 놓으세요.</span> : (
              <>
                <b className="text-slate-900">배치 예정 {pending.length}대</b>
                {check?.loading && <span className="ml-3 text-slate-400 inline-flex items-center gap-1"><Loader2 size={13} className="animate-spin" /> 확인 중…</span>}
                {ok && <span className="ml-3 text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={14} /> 배치할 수 있습니다.</span>}
                {check?.problems?.map(p => <div key={p} className="text-rose-700 flex items-start gap-1 text-xs mt-0.5"><AlertTriangle size={12} className="mt-0.5 shrink-0" />{p}</div>)}
                {ok && check.items.some(i => i.notes.length) && (
                  <ul className="mt-1 text-xs text-amber-700 space-y-0.5">
                    {check.items.filter(i => i.notes.length).map(i => <li key={i.id}>{i.hostname}: {i.notes.join(' / ')}</li>)}
                  </ul>
                )}
              </>
            )}
          </div>
          {onAuto && <button onClick={onAuto} disabled={saving} className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1" title="예전 방식: 단지 › 현장 › 제품별 랙을 만들어 아래부터 차례로 넣습니다">
            <Wand2 size={13} /> 남은 장비 자동 배치(예전 방식)
          </button>}
          {pending.length > 0 && <button onClick={() => setPending([])} disabled={saving} className="px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-600 hover:bg-slate-50">예정 비우기</button>}
          <button onClick={run} disabled={saving || !ok} className="px-5 py-2 rounded-xl bg-violet-600 hover:bg-violet-700 disabled:bg-slate-300 text-white text-sm font-bold inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} {pending.length || ''}대 배치
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
