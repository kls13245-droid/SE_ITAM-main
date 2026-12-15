import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, Building, Server, ArrowRight, AlertTriangle, Loader2, GripVertical, MoveRight } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';

/*
 * 랙 옮기기 창 (2026-12-16, 강민수 요청) — 사이트 현황 랙 현황판의 「랙 옮기기」
 * 왼쪽: 지금 건물의 랙 카드 / 오른쪽: 캠퍼스별 건물 카드. 랙 카드를 건물 카드로 끌어 놓으면
 * (또는 랙을 누르고 건물을 누르면) 미리 검사(dry_run) → 아래 확인 칸 → 「옮기기」.
 * 랙 안 장비는 자리(U) 그대로 따라가고, 연결된 서버 현황 기록의 단지·현장이 바뀐다 (POST /api/rack/<id>/move/).
 */
const usedU = (rack) => (rack.servers || []).reduce((t, s) => t + (Number(s.size_u) || 1), 0);

function RackCard({ rack, picked, onPick, onDragStart, onDragEnd }) {
  const total = Number(rack.total_u_space) || 42;
  const used = usedU(rack);
  const pct = Math.min(100, Math.round((used / total) * 100));
  return (
    <button type="button" draggable onDragStart={onDragStart} onDragEnd={onDragEnd} onClick={onPick} aria-pressed={picked}
      className={`w-full text-left rounded-xl border p-3 flex items-center gap-3 cursor-grab active:cursor-grabbing transition-all ${
        picked ? 'border-blue-500 bg-blue-50 ring-4 ring-blue-500/10' : 'border-slate-200 bg-white hover:border-slate-400 hover:shadow-sm'}`}>
      <GripVertical size={16} className="text-slate-300 shrink-0" />
      <span className="w-10 h-12 rounded-md bg-slate-900 flex flex-col justify-end p-1 shrink-0" aria-hidden="true">
        <span className="block w-full rounded-sm bg-emerald-400" style={{ height: `${Math.max(pct, 4)}%` }} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block font-bold text-slate-900 truncate">{rack.name}</span>
        <span className="block text-xs text-slate-500 truncate">{rack.location || '위치 없음'}</span>
        <span className="block text-xs text-slate-600 mt-0.5">장비 {(rack.servers || []).length}대 · {used}/{total}U</span>
      </span>
    </button>
  );
}

export default function RackMoveModal({ siteData, building, onClose, onMoved, showToast }) {
  const racks = building.racks || [];
  const [pickedId, setPickedId] = useState(null);   // 고른 랙 (누르기 또는 끌기)
  const [dragId, setDragId] = useState(null);
  const [overId, setOverId] = useState(null);       // 끌고 있는 위치의 건물
  const [plan, setPlan] = useState(null);           // { rack, target, check, loading }
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onEsc = (e) => { if (e.key === 'Escape' && !busy) onClose(); };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [busy, onClose]);

  const campuses = useMemo(() => siteData.filter(c => (c.buildings || []).length), [siteData]);
  const rackById = (id) => racks.find(r => r.id === id);

  const propose = (rackId, target, campus) => {
    const rack = rackById(rackId);
    if (!rack || target.id === building.id) return;
    setPickedId(rack.id);
    setPlan({ rack, target: { ...target, campusName: campus.name }, check: null, loading: true });
    apiJson(`/api/rack/${rack.id}/move/`, jsonBody('POST', { building_id: target.id, dry_run: true }))
      .then(check => setPlan(p => (p && p.rack.id === rack.id && p.target.id === target.id ? { ...p, check, loading: false } : p)))
      .catch(err => { showToast(err.message, 'error'); setPlan(null); });
  };

  const run = () => {
    if (!plan?.check || plan.check.problems.length) return;
    setBusy(true);
    apiJson(`/api/rack/${plan.rack.id}/move/`, jsonBody('POST', { building_id: plan.target.id }))
      .then(r => {
        showToast(r.field_changed ? `${r.message} (서버 현황 ${r.field_changed}대 위치도 바뀜)` : r.message);
        setPlan(null); setPickedId(null);
        onMoved();
      })
      .catch(err => showToast(err.message, 'error'))
      .finally(() => setBusy(false));
  };

  const check = plan?.check;
  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-3 sm:p-6">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-[2px]" onClick={() => !busy && onClose()} />
      <div role="dialog" aria-modal="true" aria-label="랙 옮기기"
        className="relative w-full max-w-[1200px] h-[min(860px,92vh)] bg-white rounded-3xl shadow-2xl flex flex-col overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 flex items-center gap-3">
          <MoveRight className="text-blue-600" size={22} />
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-slate-900">랙 옮기기</h2>
            <p className="text-xs text-slate-500">랙을 오른쪽 건물로 끌어 놓으세요 (또는 랙을 누르고 건물을 누르기). 랙 안 장비는 자리 그대로 함께 옮겨집니다.</p>
          </div>
          <button onClick={onClose} disabled={busy} className="ml-auto p-2 rounded-xl text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={20} /></button>
        </div>

        <div className="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-[340px_minmax(0,1fr)]">
          {/* 왼쪽: 지금 건물의 랙 */}
          <section className="min-h-0 overflow-y-auto bg-slate-50 border-b md:border-b-0 md:border-r border-slate-200 p-4">
            <h3 className="text-xs font-bold text-slate-500 mb-2">{building.campusName} › {building.name} · 랙 {racks.length}개</h3>
            {racks.length === 0 ? <p className="text-sm text-slate-400 py-8 text-center">이 건물에 랙이 없습니다.</p> : (
              <div className="space-y-2">
                {racks.map(r => (
                  <RackCard key={r.id} rack={r} picked={pickedId === r.id}
                    onPick={() => { setPickedId(pickedId === r.id ? null : r.id); setPlan(null); }}
                    onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(r.id)); setDragId(r.id); setPickedId(r.id); setPlan(null); }}
                    onDragEnd={() => { setDragId(null); setOverId(null); }} />
                ))}
              </div>
            )}
          </section>

          {/* 오른쪽: 옮길 건물 */}
          <section className="min-h-0 overflow-y-auto p-4 sm:p-5">
            <h3 className="text-xs font-bold text-slate-500 mb-2">옮길 건물 {pickedId ? <span className="text-blue-600">— {rackById(pickedId)?.name}을(를) 놓을 건물을 고르세요</span> : ''}</h3>
            <div className="space-y-4">
              {campuses.map(c => (
                <div key={c.id}>
                  <div className="text-sm font-bold text-slate-800 mb-1.5">{c.name}</div>
                  <div className="grid grid-cols-[repeat(auto-fill,minmax(190px,1fr))] gap-2">
                    {c.buildings.map(b => {
                      const here = b.id === building.id;
                      const over = overId === b.id;
                      const chosen = plan?.target.id === b.id;
                      return (
                        <button key={b.id} type="button" disabled={here}
                          onClick={() => pickedId && propose(pickedId, b, c)}
                          onDragOver={(e) => { if (dragId && !here) { e.preventDefault(); setOverId(b.id); } }}
                          onDragLeave={() => setOverId(o => (o === b.id ? null : o))}
                          onDrop={(e) => { e.preventDefault(); const id = Number(e.dataTransfer.getData('text/plain')) || dragId; setOverId(null); setDragId(null); propose(id, b, c); }}
                          className={`text-left rounded-xl border-2 p-3 min-h-[76px] flex items-center gap-3 transition-all ${
                            here ? 'border-slate-200 bg-slate-50 opacity-60 cursor-not-allowed'
                              : over ? 'border-blue-500 border-dashed bg-blue-50 scale-[1.02]'
                                : chosen ? 'border-blue-500 bg-blue-50'
                                  : dragId || pickedId ? 'border-dashed border-slate-300 bg-white hover:border-blue-400' : 'border-slate-200 bg-white hover:border-slate-400'}`}>
                          <span className={`w-9 h-9 rounded-lg flex items-center justify-center shrink-0 ${over || chosen ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-500'}`}><Building size={18} /></span>
                          <span className="min-w-0">
                            <span className="block font-semibold text-slate-900 truncate">{b.name}</span>
                            <span className="block text-xs text-slate-500">{here ? '지금 건물' : `랙 ${(b.racks || []).length}개`}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>

        {/* 확인 칸 */}
        {plan && (
          <div className="border-t border-slate-200 bg-white px-6 py-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Server size={16} className="text-slate-500" />
              <b className="text-slate-900">{plan.rack.name}</b>
              <span className="text-slate-500">(장비 {(plan.rack.servers || []).length}대)</span>
              <span className="text-slate-600 ml-2">{building.campusName} › {building.name}</span>
              <ArrowRight size={16} className="text-blue-600" />
              <b className="text-blue-700">{plan.target.campusName} › {plan.target.name}</b>
            </div>
            {plan.loading ? (
              <p className="mt-2 text-sm text-slate-500 flex items-center gap-1.5"><Loader2 size={14} className="animate-spin" /> 옮길 수 있는지 확인하는 중…</p>
            ) : (
              <>
                {check.problems.length > 0 && (
                  <ul className="mt-2 space-y-1">
                    {check.problems.map(p => <li key={p} className="text-sm text-rose-700 flex items-start gap-1.5"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{p}</li>)}
                  </ul>
                )}
                {check.field_changes.length > 0 && (
                  <details className="mt-2 text-sm text-slate-600" open={check.field_changes.length <= 4}>
                    <summary className="cursor-pointer">서버 현황 {check.field_changes.length}대의 단지·현장이 함께 바뀝니다</summary>
                    <ul className="mt-1 max-h-28 overflow-y-auto pl-4 list-disc text-xs">
                      {check.field_changes.map(f => <li key={f.hostname + f.from}><b>{f.hostname}</b> · {f.from} → {f.to}</li>)}
                    </ul>
                  </details>
                )}
              </>
            )}
            <div className="mt-3 flex justify-end gap-2">
              <button onClick={() => setPlan(null)} disabled={busy} className="px-4 py-2 rounded-xl border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50">취소</button>
              <button onClick={run} disabled={busy || !check || check.problems.length > 0}
                className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:bg-slate-300 text-white text-sm font-bold inline-flex items-center gap-1.5">
                {busy && <Loader2 size={14} className="animate-spin" />} 옮기기
              </button>
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
