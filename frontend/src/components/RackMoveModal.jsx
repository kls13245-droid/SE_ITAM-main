import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, ArrowRight, AlertTriangle, Loader2, MoveRight, Server, Rows3, GripVertical, CheckCircle2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { buildingGroups } from './siteStandard';

/*
 * 옮기기 창 (2026-12-16 강민수 요청 — 랙 옮기기 + 서버 옮기기를 한 창으로)
 *  왼쪽 = 출발: 건물(처음엔 지금 건물)과 랙을 골라 구성도(U 그림)로 / 오른쪽 = 도착: 건물(사이트 기준표 순서)과 랙을 골라 구성도로
 *  · 서버 옮기기: 왼쪽 구성도의 장비를 오른쪽 구성도의 빈 U로 끌어 놓기 (또는 장비를 누르고 오른쪽 빈 U를 누르기).
 *    같은 건물·같은 랙 안에서 자리만 바꾸는 것도 됨. POST /api/server/<id>/move/ (dry_run 으로 먼저 검사:
 *    U 겹침·랙 높이·옮길 건물의 같은 호스트명 → 겹치면 새 호스트명 칸, 다른 건물이면 H/W 현황 단지·현장도 바뀜)
 *  · 랙 옮기기: 왼쪽 랙을 통째로 오른쪽 건물로 끌어 놓기 (또는 「여기로 옮기기」 칸 누르기). 장비는 U 그대로 따라감.
 *    POST /api/rack/<id>/move/ (dry_run: 같은 이름 랙이면 「새 랙 이름」 칸 → new_name 으로 이름 바꿔 옮김,
 *    같은 호스트명은 경고만 — 랙이 달라 구분됨, H/W 현황 바뀌는 목록)
 *  아래 확인 칸에서 「옮기기」를 눌러야 저장. 옮긴 뒤 두 구성도가 바로 새 자리로 바뀐다.
 */
const PX_MIN = 7, PX_MAX = 17;

function findBuilding(siteData, id) {
  for (const c of siteData) {
    const b = (c.buildings || []).find(x => x.id === id);
    if (b) return { b, c };
  }
  return null;
}
const busyAt = (rack, start, size, exceptId) => {
  const total = rack.total_u_space || 42;
  if (start < 1 || start + size - 1 > total) return `랙 높이(${total}U)를 벗어납니다.`;
  const hit = (rack.servers || []).find(s => s.id !== exceptId && s.start_u != null && start <= s.start_u + (s.size_u || 1) - 1 && start + size - 1 >= s.start_u);
  return hit ? `[${hit.hostname}] 장비와 겹칩니다.` : null;
};
const usedU = (rack) => (rack.servers || []).reduce((t, s) => t + (s.size_u || 1), 0);
const STATUS_BAR = { OPER: '#10b981', MAINT: '#ef4444', WAIT: '#f59e0b', SETUP: '#0ea5e9', HOLD: '#f97316', IDLE: '#94a3b8' };

// 랙 구성도 (U 그림). 장비 줄: 왼쪽 색 = 상태
function Elevation({ rack, px, width = 260, picked, ghost, dragKind, onServerDragStart, onDragEnd, onServerClick, onOver, onLeave, onDrop, onEmptyClick, small }) {
  const total = rack.total_u_space || 42;
  const uAt = (e) => total - Math.floor((e.clientY - e.currentTarget.getBoundingClientRect().top) / px);
  return (
    <div className="flex gap-1" style={{ width }}>
      {!small && (
        <div className="relative w-5 shrink-0 text-[9px] text-slate-400 text-right" style={{ height: total * px }} aria-hidden="true">
          {Array.from({ length: total }, (_, i) => total - i).filter(u => u === 1 || u % 5 === 0).map(u => (
            <span key={u} className="absolute right-0" style={{ top: (total - u) * px + px / 2 - 6 }}>{u}</span>
          ))}
        </div>
      )}
      <div data-elevation={rack.id} className="relative flex-1 bg-slate-800 rounded-md ring-1 ring-slate-900/10" style={{ height: total * px }}
        onDragOver={onOver ? (e) => onOver(e, uAt(e)) : undefined} onDragLeave={onLeave} onDrop={onDrop ? (e) => onDrop(e, uAt(e)) : undefined}
        onClick={onEmptyClick ? (e) => { if (e.target === e.currentTarget) onEmptyClick(uAt(e)); } : undefined}>
        {(rack.servers || []).filter(s => s.start_u != null).map(s => {
          const size = s.size_u || 1;
          const on = picked === s.id;
          return (
            <button key={s.id} type="button" draggable={!!onServerDragStart} data-server={s.hostname}
              onDragStart={onServerDragStart ? (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', `s${s.id}`); onServerDragStart(s); } : undefined}
              onDragEnd={onDragEnd} onClick={onServerClick ? (e) => { e.stopPropagation(); onServerClick(s); } : undefined}
              title={`${s.hostname} · U${s.start_u}${size > 1 ? `~U${s.start_u + size - 1}` : ''} · ${s.model_name || ''}`}
              className={`absolute left-[3px] right-[3px] rounded-[3px] text-left pl-2 pr-1 overflow-hidden whitespace-nowrap font-semibold transition-shadow ${onServerDragStart ? 'cursor-grab active:cursor-grabbing' : 'cursor-default'} ${
                on ? 'bg-blue-500 text-white ring-2 ring-blue-300' : size >= 3 ? 'bg-indigo-100 text-indigo-900' : 'bg-slate-100 text-slate-800'} ${onServerClick && !on ? 'hover:ring-2 hover:ring-blue-400' : ''} ${dragKind === 'server' && on ? 'opacity-40' : ''}`}
              style={{ top: (total - (s.start_u + size - 1)) * px + 1, height: size * px - 2, lineHeight: `${size * px - 2}px`, fontSize: small ? Math.min(9, size * px - 3) : Math.min(11.5, size * px - 3) }}>
              <span className="absolute left-0 top-0 bottom-0 w-[3px]" style={{ background: STATUS_BAR[s.status] || '#cbd5e1' }} />
              {s.hostname}
            </button>
          );
        })}
        {ghost && (
          <div className={`absolute left-[3px] right-[3px] rounded-[3px] border-2 border-dashed pointer-events-none text-[11px] font-bold px-2 overflow-hidden whitespace-nowrap ${ghost.error ? 'border-red-400 text-red-200 bg-red-500/15' : 'border-sky-300 text-sky-100 bg-sky-400/20'}`}
            style={{ top: Math.max(0, (total - (ghost.start + ghost.size - 1)) * px + 1), height: ghost.size * px - 2, lineHeight: `${ghost.size * px - 4}px` }}>
            {ghost.label} · {ghost.start}U
          </div>
        )}
      </div>
    </div>
  );
}

// 구성도가 창 높이에 맞도록 1U 높이를 정한다
function useFit(maxTotal) {
  const ref = useRef(null);
  const [px, setPx] = useState(12);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const fit = () => setPx(Math.max(PX_MIN, Math.min(PX_MAX, Math.floor(((el.clientHeight - 8) / maxTotal) * 2) / 2)));
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [maxTotal]);
  return [ref, px];
}

function RackTabs({ racks, value, onChange, label, exclude }) {
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto pb-1">
      {racks.length === 0 && <span className="text-xs text-slate-400 py-1">랙 없음</span>}
      {racks.map(r => (
        <button key={r.id} role="tab" aria-selected={value === r.id} onClick={() => onChange(r.id)} disabled={exclude === r.id}
          className={`shrink-0 px-2.5 py-1 rounded-lg text-xs whitespace-nowrap border ${value === r.id ? 'bg-slate-900 text-white border-slate-900 font-semibold' : 'bg-white text-slate-600 border-slate-200 hover:border-slate-400'} disabled:opacity-40`}>
          {r.name} <span className={value === r.id ? 'text-slate-300' : 'text-slate-400'}>{(r.servers || []).length}</span>
        </button>
      ))}
    </div>
  );
}

export default function RackMoveModal({ siteData, building, initialRackId, initialMode = 'server', onClose, onMoved, showToast, onOpenFieldAsset }) {
  const [mode, setMode] = useState(initialMode);
  // 출발 건물도 바꿀 수 있다 (현황판에 여러 건물 랙이 함께 보이므로)
  const [srcBId, setSrcBId] = useState(building.id);
  const here = findBuilding(siteData, srcBId) || { b: building, c: { name: building.campusName } };
  const srcRacks = here.b.racks || [];
  const [srcId, setSrcId] = useState(initialRackId && srcRacks.some(r => r.id === initialRackId) ? initialRackId : srcRacks[0]?.id);
  const src = srcRacks.find(r => r.id === srcId) || srcRacks[0] || null;

  const groups = useMemo(() => buildingGroups(siteData), [siteData]);
  const [dstBId, setDstBId] = useState(initialMode === 'server' ? building.id : null);
  const dst = dstBId ? findBuilding(siteData, dstBId) : null;
  const dstRacks = dst?.b.racks || [];
  const [dstRId, setDstRId] = useState(() => (srcRacks.find(r => r.id !== srcId) || srcRacks[0])?.id);
  const dstRack = dstRacks.find(r => r.id === dstRId) || null;

  const [picked, setPicked] = useState(null);   // 서버 (서버 옮기기에서 누른 장비)
  const [drag, setDrag] = useState(null);       // 'server' | 'rack'
  const [hover, setHover] = useState(null);     // 서버: { start, error } / 랙: true
  const [plan, setPlan] = useState(null);
  const [rename, setRename] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const onEsc = (e) => { if (e.key === 'Escape' && !saving) { if (plan) setPlan(null); else onClose(); } };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [saving, plan, onClose]);

  const maxTotal = Math.max(42, src?.total_u_space || 42, ...dstRacks.map(r => r.total_u_space || 42));
  const [bodyRef, px] = useFit(maxTotal);

  const switchMode = (m) => { setMode(m); setPlan(null); setPicked(null); setHover(null); if (m === 'rack' && dstBId === srcBId) setDstBId(null); };
  const pickSrcBuilding = (id) => {
    setSrcBId(id); setPicked(null); setPlan(null);
    setSrcId(findBuilding(siteData, id)?.b.racks?.[0]?.id);
    if (mode === 'rack' && dstBId === id) setDstBId(null);
  };
  const pickDstBuilding = (id) => {
    setDstBId(id); setPlan(null);
    const f = findBuilding(siteData, id);
    const rs = f?.b.racks || [];
    setDstRId((rs.find(r => r.id !== src?.id) || rs[0])?.id);
  };

  // ── 서버 옮기기
  const size = picked?.size_u || 1;
  const startFor = (u) => u - Math.floor((size - 1) / 2);
  const proposeServer = (server, toRack, start) => {
    const err = busyAt(toRack, start, server.size_u || 1, server.id);
    if (err) { showToast(err, 'error'); return; }
    if (toRack.id === server.rack_id_ && start === server.start_u) return;
    setRename(null);
    setPlan({ kind: 'server', server, fromRack: src, toRack, start, check: null });
  };
  // 검사 (dry_run) — 새 호스트명을 바꾸면 다시
  useEffect(() => {
    if (plan?.kind !== 'server') return undefined;
    let live = true;
    const t = setTimeout(() => {
      apiJson(`/api/server/${plan.server.id}/move/`, jsonBody('POST', { rack_id: plan.toRack.id, start_u: plan.start, dry_run: true, ...(rename !== null ? { new_hostname: rename } : {}) }))
        .then(check => live && setPlan(p => (p && p.server.id === plan.server.id ? { ...p, check } : p)))
        .catch(e => live && setPlan(p => (p ? { ...p, check: { problems: [e.message] } } : p)));
    }, rename !== null ? 300 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [plan?.kind, plan?.server?.id, plan?.toRack?.id, plan?.start, rename]);

  // ── 랙 옮기기
  const [rackRename, setRackRename] = useState(null);   // 옮길 건물에 같은 이름 랙이 있으면 받는 새 랙 이름
  const proposeRack = () => {
    if (!src || !dst || dst.b.id === srcBId) return;
    setRackRename(null);
    setPlan({ kind: 'rack', rack: src, to: dst, check: null });
  };
  // 랙 검사 (dry_run) — 새 랙 이름을 바꾸면 다시
  useEffect(() => {
    if (plan?.kind !== 'rack') return undefined;
    let live = true;
    const t = setTimeout(() => {
      apiJson(`/api/rack/${plan.rack.id}/move/`, jsonBody('POST', { building_id: plan.to.b.id, dry_run: true, ...(rackRename !== null ? { new_name: rackRename } : {}) }))
        .then(check => live && setPlan(p => (p?.kind === 'rack' && p.rack.id === plan.rack.id ? { ...p, check } : p)))
        .catch(e => live && setPlan(p => (p ? { ...p, check: { problems: [e.message], field_changes: [] } } : p)));
    }, rackRename !== null ? 300 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [plan?.kind, plan?.rack?.id, plan?.to?.b?.id, rackRename]);

  const run = () => {
    setSaving(true);
    const req = plan.kind === 'server'
      ? apiJson(`/api/server/${plan.server.id}/move/`, jsonBody('POST', { rack_id: plan.toRack.id, start_u: plan.start, ...(rename !== null ? { new_hostname: rename } : {}) }))
        .then(r => showToast(`${r.renamed ? `이름 ${r.renamed} · ` : `${plan.server.hostname}: `}${r.from} → ${r.to}${r.field_asset_changed ? ` (H/W 현황: ${r.field_asset_changed})` : ''}`))
      : apiJson(`/api/rack/${plan.rack.id}/move/`, jsonBody('POST', { building_id: plan.to.b.id, ...(rackRename !== null ? { new_name: rackRename } : {}) }))
        .then(r => { showToast(r.field_changed ? `${r.message} (H/W 현황 ${r.field_changed}대 위치도 바뀜)` : r.message); setSrcId(srcRacks.find(x => x.id !== plan.rack.id)?.id); });
    req.then(() => { setPlan(null); setPicked(null); setRename(null); setRackRename(null); onMoved(); })
      .catch(e => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };

  const check = plan?.check;
  const ok = check && check.problems.length === 0;
  const askName = plan?.kind === 'server' && (rename !== null || check?.hostname_clash);
  const askRackName = plan?.kind === 'rack' && (rackRename !== null || check?.name_clash);
  const placeLabel = (c, b, r) => `${c.name} › ${b.name}${r ? ` › ${r.name}` : ''}`;

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-2 sm:p-5">
      <div className="absolute inset-0 bg-slate-900/45 backdrop-blur-[2px]" onClick={() => !saving && onClose()} />
      <div role="dialog" aria-modal="true" aria-label="옮기기" className="relative w-full max-w-[1280px] h-[min(940px,96vh)] bg-white rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        {/* 머리 */}
        <div className="px-5 py-3 border-b border-slate-200 flex items-center gap-3">
          <MoveRight className="text-blue-600" size={20} />
          <h2 className="text-base font-bold text-slate-900">옮기기</h2>
          <div role="tablist" aria-label="옮길 것" className="ml-2 inline-flex p-0.5 bg-slate-100 rounded-lg">
            {[['server', '서버 옮기기', Server], ['rack', '랙 옮기기', Rows3]].map(([k, label, Icon]) => (
              <button key={k} role="tab" aria-selected={mode === k} onClick={() => switchMode(k)}
                className={`px-3 py-1.5 rounded-md text-sm inline-flex items-center gap-1.5 ${mode === k ? 'bg-white shadow-sm font-semibold text-slate-900' : 'text-slate-500 hover:text-slate-800'}`}>
                <Icon size={14} /> {label}
              </button>
            ))}
          </div>
          <p className="hidden lg:block text-xs text-slate-500 ml-2">
            {mode === 'server' ? '왼쪽 장비를 오른쪽 랙의 빈 U로 끌어 놓으세요 (또는 장비를 누르고 빈 U를 누르기).' : '왼쪽 랙을 오른쪽 건물로 끌어 놓으세요 (또는 「여기로 옮기기」 누르기). 장비는 U 그대로 따라갑니다.'}
          </p>
          <button onClick={onClose} disabled={saving} className="ml-auto p-2 rounded-xl text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={20} /></button>
        </div>

        {/* 출발 | 도착 */}
        <div className="flex-1 min-h-0 grid grid-cols-[minmax(0,1fr)_40px_minmax(0,1.35fr)]">
          {/* 출발 */}
          <section aria-label="출발" className="min-h-0 flex flex-col bg-slate-50 p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-[11px] font-bold text-white bg-slate-500 rounded px-1.5 py-0.5">출발</span>
              <select aria-label="출발 건물" value={srcBId} onChange={(e) => pickSrcBuilding(Number(e.target.value))}
                className="border border-slate-300 rounded-lg px-2 py-1 text-sm bg-white min-w-[200px]">
                {groups.map(g => (
                  <optgroup key={g.key} label={g.label}>
                    {g.items.map(({ b, label }) => <option key={b.id} value={b.id}>{label}</option>)}
                  </optgroup>
                ))}
              </select>
              <span className="text-xs text-slate-500 truncate">{here.c.name} · 랙 {srcRacks.length}개</span>
            </div>
            <RackTabs racks={srcRacks} value={src?.id} onChange={(id) => { setSrcId(id); setPicked(null); setPlan(null); }} label="출발 랙" />
            <div ref={bodyRef} className="flex-1 min-h-0 mt-2 flex justify-center overflow-hidden">
              {!src ? <p className="text-sm text-slate-400 self-center">이 건물에 랙이 없습니다.</p> : mode === 'server' ? (
                <div>
                  <div className="text-[11px] text-slate-500 mb-1 pl-6">{src.name} · {usedU(src)}/{src.total_u_space || 42}U · {(src.servers || []).length}대</div>
                  <Elevation rack={src} px={px} picked={picked?.id} dragKind={drag}
                    onServerDragStart={(s) => { setPicked({ ...s, rack_id_: src.id }); setDrag('server'); setPlan(null); }}
                    onDragEnd={() => { setDrag(null); setHover(null); }}
                    onServerClick={(s) => { setPicked(p => (p?.id === s.id ? null : { ...s, rack_id_: src.id })); setPlan(null); }} />
                </div>
              ) : (
                <div draggable onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', `r${src.id}`); setDrag('rack'); setPlan(null); }}
                  onDragEnd={() => { setDrag(null); setHover(null); }}
                  className={`rounded-xl border-2 p-2 bg-white cursor-grab active:cursor-grabbing ${drag === 'rack' ? 'opacity-40 border-dashed border-slate-400' : 'border-blue-400 shadow-[0_8px_24px_-12px_rgba(37,99,235,0.5)]'}`}>
                  <div className="flex items-center gap-1 text-[12px] font-semibold text-slate-800 mb-1"><GripVertical size={14} className="text-slate-400" /> {src.name} <span className="font-normal text-slate-500">· {(src.servers || []).length}대 통째로</span></div>
                  <Elevation rack={src} px={Math.max(PX_MIN, px - 1.5)} width={230} />
                </div>
              )}
            </div>
          </section>

          <div className="flex items-center justify-center bg-gradient-to-r from-slate-50 to-white" aria-hidden="true">
            <span className="w-8 h-8 rounded-full bg-blue-600 text-white flex items-center justify-center shadow"><ArrowRight size={16} /></span>
          </div>

          {/* 도착 */}
          <section aria-label="도착" className="min-h-0 flex flex-col p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-[11px] font-bold text-white bg-blue-600 rounded px-1.5 py-0.5">도착</span>
              <select aria-label="도착 건물" value={dstBId || ''} onChange={(e) => pickDstBuilding(Number(e.target.value))}
                className="border border-slate-300 rounded-lg px-2 py-1 text-sm bg-white min-w-[220px]">
                <option value="" disabled>건물을 고르세요</option>
                {groups.map(g => (
                  <optgroup key={g.key} label={g.label}>
                    {g.items.map(({ b, label }) => <option key={b.id} value={b.id} disabled={mode === 'rack' && b.id === srcBId}>{label}{b.id === srcBId ? ' (출발 건물)' : ''}</option>)}
                  </optgroup>
                ))}
              </select>
              {dst && <span className="text-xs text-slate-500 truncate">{dst.c.name} · 랙 {dstRacks.length}개</span>}
            </div>
            {!dst ? (
              <div className="flex-1 flex items-center justify-center text-sm text-slate-400">옮길 건물을 고르세요.</div>
            ) : mode === 'server' ? (
              <>
                <RackTabs racks={dstRacks} value={dstRack?.id} onChange={(id) => { setDstRId(id); setPlan(null); }} label="도착 랙" />
                <div className="flex-1 min-h-0 mt-2 flex justify-center overflow-hidden">
                  {!dstRack ? <p className="text-sm text-slate-400 self-center">이 건물에 랙이 없습니다. 랙을 먼저 만들거나 「랙 옮기기」를 쓰세요.</p> : (
                    <div>
                      <div className="text-[11px] text-slate-500 mb-1 pl-6">{dstRack.name} · {usedU(dstRack)}/{dstRack.total_u_space || 42}U · 빈 U에 놓으세요</div>
                      <Elevation rack={dstRack} px={px} width={300}
                        ghost={picked && (hover || (plan?.kind === 'server' && plan.toRack.id === dstRack.id))
                          ? { start: hover ? hover.start : plan.start, size, error: hover?.error, label: (rename?.trim() || picked.hostname) } : null}
                        onOver={drag === 'server' ? (e, u) => { e.preventDefault(); const st = startFor(u); if (hover?.start !== st) setHover({ start: st, error: busyAt(dstRack, st, size, picked.id) }); } : undefined}
                        onLeave={() => setHover(null)}
                        onDrop={(e, u) => { e.preventDefault(); setDrag(null); setHover(null); if (picked) proposeServer(picked, dstRack, startFor(u)); }}
                        onEmptyClick={picked ? (u) => proposeServer(picked, dstRack, startFor(u)) : undefined} />
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="flex-1 min-h-0 mt-1 flex gap-2 overflow-x-auto overflow-y-hidden pb-2"
                onDragOver={drag === 'rack' && dst.b.id !== srcBId ? (e) => { e.preventDefault(); setHover(true); } : undefined}
                onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setHover(null); }}
                onDrop={(e) => { e.preventDefault(); setDrag(null); setHover(null); proposeRack(); }}>
                {/* 놓을 자리 */}
                <button type="button" onClick={proposeRack} disabled={dst.b.id === srcBId}
                  className={`shrink-0 w-[150px] rounded-xl border-2 border-dashed flex flex-col items-center justify-center gap-2 text-sm transition-colors ${
                    hover || plan?.kind === 'rack' ? 'border-blue-500 bg-blue-50 text-blue-700' : 'border-slate-300 text-slate-500 hover:border-blue-400 hover:text-blue-600'}`}
                  style={{ height: Math.min(maxTotal * (px - 1.5) + 40, 9999) }}>
                  <Rows3 size={22} />
                  <span className="font-semibold">{src?.name}</span>
                  <span className="text-xs">여기로 옮기기</span>
                </button>
                {dstRacks.map(r => (
                  <div key={r.id} className="shrink-0">
                    <div className="text-[11px] font-semibold text-slate-700 mb-1 truncate" style={{ width: 120 }}>{r.name} <span className="font-normal text-slate-400">{(r.servers || []).length}</span></div>
                    <Elevation rack={r} px={Math.max(PX_MIN, px - 1.5)} width={120} small />
                  </div>
                ))}
                {dstRacks.length === 0 && <p className="self-center text-sm text-slate-400 pl-2">이 건물에는 아직 랙이 없습니다.</p>}
              </div>
            )}
          </section>
        </div>

        {/* 확인 칸 */}
        <div className="border-t border-slate-200 bg-white px-5 py-3 min-h-[64px]">
          {!plan ? (
            <p className="text-sm text-slate-500 py-2">
              {mode === 'server' ? (picked ? <>고른 장비 <b className="text-slate-800">{picked.hostname}</b> ({picked.size_u || 1}U) — 오른쪽 랙의 빈 U를 누르거나 끌어 놓으세요.</> : '옮길 장비를 고르세요.')
                : src ? <>옮길 랙 <b className="text-slate-800">{src.name}</b> — 오른쪽에서 건물을 고르고 끌어 놓으세요.</> : ''}
            </p>
          ) : (
            <div className="flex flex-wrap items-start gap-x-6 gap-y-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  {plan.kind === 'server' ? (
                    <>
                      <b className="font-mono text-slate-900">{plan.server.hostname}</b>
                      <span className="text-slate-500">{placeLabel(here.c, here.b, plan.fromRack)} · {plan.server.start_u}–{plan.server.start_u + size - 1}U</span>
                      <ArrowRight size={15} className="text-blue-600" />
                      <b className="text-blue-700">{placeLabel(dst.c, dst.b, plan.toRack)} · {plan.start}–{plan.start + size - 1}U</b>
                    </>
                  ) : (
                    <>
                      <b className="text-slate-900">{plan.rack.name}</b>{rackRename?.trim() && <span className="text-blue-700">→ {rackRename.trim()}</span>}<span className="text-slate-500">(장비 {(plan.rack.servers || []).length}대)</span>
                      <span className="text-slate-500">{here.c.name} › {here.b.name}</span>
                      <ArrowRight size={15} className="text-blue-600" />
                      <b className="text-blue-700">{plan.to.c.name} › {plan.to.b.name}</b>
                    </>
                  )}
                </div>
                <div className="mt-1 text-sm">
                  {!check ? <span className="text-slate-400 inline-flex items-center gap-1"><Loader2 size={13} className="animate-spin" /> 옮길 수 있는지 확인하는 중…</span>
                    : ok ? <span className="text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={14} /> 옮길 수 있습니다.{check.warnings?.length ? ' (아래 경고 확인)' : ''}</span>
                      : check.problems.map(p => <div key={p} className="text-rose-700 flex items-start gap-1"><AlertTriangle size={13} className="mt-0.5 shrink-0" />{p}</div>)}
                </div>
                {plan.kind === 'server' && ok && check.cross_building && check.field_asset?.new_complex && (
                  <div className="mt-1 text-xs text-blue-800">H/W 현황도 바뀜: {check.field_asset.complex} › {check.field_asset.site_group} → <b>{check.field_asset.new_complex} › {check.field_asset.new_site_group}</b>
                    {onOpenFieldAsset && <button className="ml-2 text-blue-600 hover:underline" onClick={() => onOpenFieldAsset(check.field_asset.id)}>기록 열기</button>}</div>
                )}
                {plan.kind === 'rack' && check?.warnings?.length > 0 && (
                  <ul className="mt-1 space-y-0.5">
                    {check.warnings.map(w => <li key={w} className="text-xs text-amber-700 flex items-start gap-1"><AlertTriangle size={12} className="mt-0.5 shrink-0" />{w}</li>)}
                  </ul>
                )}
                {plan.kind === 'rack' && check?.field_changes?.length > 0 && (
                  <details className="mt-1 text-xs text-slate-600">
                    <summary className="cursor-pointer">H/W 현황 {check.field_changes.length}대의 단지·현장이 함께 바뀝니다</summary>
                    <ul className="mt-1 max-h-20 overflow-y-auto pl-4 list-disc">{check.field_changes.map(f => <li key={f.hostname + f.from}><b>{f.hostname}</b> · {f.from} → {f.to}</li>)}</ul>
                  </details>
                )}
                {askRackName && (
                  <label className="mt-2 flex items-center gap-2 text-sm">
                    <span className="text-slate-600 shrink-0">새 랙 이름</span>
                    <input autoFocus value={rackRename ?? ''} onChange={(e) => setRackRename(e.target.value)} placeholder={`${plan.rack.name}-2`} aria-label="새 랙 이름"
                      className={`border rounded-lg px-2 py-1 text-sm w-56 ${check?.name_clash ? 'border-red-400 bg-red-50/40' : 'border-slate-300'}`} />
                    <span className="text-xs text-slate-500">옮기면서 이 이름으로 바뀝니다</span>
                  </label>
                )}
                {askName && (
                  <label className="mt-2 flex items-center gap-2 text-sm">
                    <span className="text-slate-600 shrink-0">새 호스트명</span>
                    <input autoFocus value={rename ?? ''} onChange={(e) => setRename(e.target.value)} placeholder={`${plan.server.hostname}-2`}
                      className={`border rounded-lg px-2 py-1 font-mono text-sm w-56 ${check?.hostname_clash ? 'border-red-400 bg-red-50/40' : 'border-slate-300'}`} />
                    <span className="text-xs text-slate-500">랙 장비·H/W 현황 이름이 함께 바뀝니다</span>
                  </label>
                )}
              </div>
              <div className="flex gap-2 shrink-0 self-center">
                <button onClick={() => { setPlan(null); setRename(null); setRackRename(null); }} disabled={saving} className="px-4 py-2 rounded-xl border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50">취소</button>
                <button onClick={run} disabled={saving || !ok} className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:bg-slate-300 text-white text-sm font-bold inline-flex items-center gap-1.5">
                  {saving && <Loader2 size={14} className="animate-spin" />} 옮기기
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
