import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Plus, Edit, Trash2, Loader2, ArrowRight, CheckCircle2, AlertTriangle, MoveRight } from 'lucide-react';
import RackMoveModal from './RackMoveModal';
import { apiJson, jsonBody } from '../api/client';
import MenuIcon from './MenuIcon';

/*
 * 랙 현황판 (2026-12-09): 건물의 모든 랙 U 그림을 나란히. 서버를 다른 랙(또는 같은 랙)의 빈 U로 끌어 놓으면
 * 확인 창 → POST /api/server/<id>/move/. 다른 건물이면 서버 현황 단지·현장도 바뀜(FieldChange로 미리 보여 줌). 놓을 자리는 파란 점선, 겹치거나 랙 밖이면 빨간 점선(놓아도 안 옮김).
 * 놓은 자리의 U가 새 시작 U(아래 끝)가 되도록, 커서가 장비 가운데에 오게 계산한다.
 */
// 1U 높이: 화면 높이에 맞춰 가장 높은 랙이 스크롤 없이 다 보이게 (1920×1080 모니터에서 약 15~17px).
// 너무 작으면 1U 장비 이름이 안 읽히므로 14px 아래로는 줄이지 않고(작은 화면은 스크롤), 큰 화면에서도 22px까지만.
const PX_MIN = 14, PX_MAX = 22, PX_START = 16;
const BOTTOM_GAP = 52; // 랙 그림 아래: 카드 안쪽 여백 + 테두리 + 줄 아래 여백 + 본문 아래 여백

function useFitPx(maxTotal, shown) {
  const ref = useRef(null);
  const [px, setPx] = useState(PX_START);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const fit = () => {
      const body = el.querySelector('[data-rack-body]');
      if (!body) return;
      const scroller = el.closest('main');
      const top = body.getBoundingClientRect().top + (scroller ? scroller.scrollTop : 0);
      const fitted = Math.floor(((window.innerHeight - top - BOTTOM_GAP) / maxTotal) * 2) / 2;
      setPx(Math.min(PX_MAX, Math.max(PX_MIN, fitted)));
    };
    const ro = new ResizeObserver(fit); // 처음 붙일 때도 한 번 불린다
    ro.observe(el);
    window.addEventListener('resize', fit);
    return () => { ro.disconnect(); window.removeEventListener('resize', fit); };
  }, [maxTotal, shown]);
  return [ref, px];
}

const busy = (rack, start, size, exceptId) => {
  const total = rack.total_u_space || 42;
  if (start < 1 || start + size - 1 > total) return `랙 높이(${total}U)를 벗어납니다.`;
  const hit = (rack.servers || []).find((s) => s.id !== exceptId && s.start_u != null
    && start <= s.start_u + (s.size_u || 1) - 1 && start + size - 1 >= s.start_u);
  return hit ? `[${hit.hostname}] 장비와 겹칩니다.` : null;
};

// 다른 건물로 옮기면 연결된 서버 현황 기록의 단지·현장도 함께 바뀐다 (현장의 제품 부분은 유지)
export function FieldChange({ fa, onOpen }) {
  return (
    <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">
      <b>서버 현황도 함께 바뀝니다.</b>
      <div className="mt-1 grid grid-cols-[auto_1fr] gap-x-2">
        <span className="text-blue-700">단지</span><span>{fa.complex || '—'} → <b>{fa.new_complex}</b></span>
        <span className="text-blue-700">현장</span><span>{fa.site_group || '—'} → <b>{fa.new_site_group}</b></span>
      </div>
      <button className="block mt-1 text-blue-700 hover:underline" onClick={() => onOpen(fa.id)}>서버 현황 기록 열기 →</button>
    </div>
  );
}

export function MoveDialog({ move, onClose, onMoved, showToast, onOpenFieldAsset }) {
  const { server, fromRack, toRack, start, fromLabel, toLabel } = move;
  const [check, setCheck] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    apiJson(`/api/server/${server.id}/move/`, jsonBody('POST', { rack_id: toRack.id, start_u: start, dry_run: true }))
      .then(setCheck).catch((e) => setCheck({ problems: [e.message] }));
  }, [server.id, toRack.id, start]);
  const size = server.size_u || 1;
  const go = () => {
    setSaving(true);
    apiJson(`/api/server/${server.id}/move/`, jsonBody('POST', { rack_id: toRack.id, start_u: start }))
      .then((r) => { showToast(`${server.hostname}: ${r.from} → ${r.to}${r.field_asset_changed ? ` (서버 현황: ${r.field_asset_changed})` : ''}`); onMoved(r); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };
  const ok = check && check.problems.length === 0;
  // 본문(main)은 z-0 쌓임 맥락이라 그 안의 창은 상단 바 아래에 깔린다 → body에 직접 그린다
  return createPortal(
    <div className="fixed inset-0 bg-slate-900/45 z-[70] flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="서버 옮기기 확인" className="bg-white rounded-2xl shadow-2xl w-full max-w-md overflow-hidden" onMouseDown={(e) => e.stopPropagation()}>
        <div className="p-5">
          <h3 className="text-lg font-bold text-slate-800">서버를 옮길까요?</h3>
          <p className="mt-2"><b className="font-mono">{server.hostname}</b> <span className="text-sm text-slate-500">({server.model_name || '모델 미상'}, {size}U)</span></p>
          <div className="mt-3 grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-sm">
            <div className="bg-slate-100 rounded-lg p-2.5">{fromLabel || fromRack.name}<br /><span className="text-slate-500">{server.start_u}–{server.start_u + size - 1}U</span></div>
            <ArrowRight className="text-blue-600" size={20} />
            <div className="bg-blue-50 border border-blue-200 rounded-lg p-2.5">{toLabel || toRack.name}<br /><span className="text-blue-700">{start}–{start + size - 1}U</span></div>
          </div>
          <div className="mt-3 text-sm min-h-[24px]">
            {!check ? <span className="text-slate-400 inline-flex items-center gap-1"><Loader2 size={14} className="animate-spin" /> 확인 중…</span>
              : ok ? <span className="text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={15} /> 빈 자리, 랙 높이 안{check.cross_building ? ', 옮길 건물에 같은 호스트명 없음' : ''}</span>
                : check.problems.map((p, i) => <div key={i} className="text-red-600 flex items-start gap-1"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{p}</div>)}
          </div>
          {ok && check.cross_building && check.field_asset?.new_complex && <FieldChange fa={check.field_asset} onOpen={onOpenFieldAsset} />}
          <p className="mt-3 text-xs text-slate-500">IP·스위치 포트는 그대로 둡니다. 옮긴 기록(누가·언제·어디서 어디로)은 변경 이력에 남습니다.</p>
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 bg-slate-50 border-t">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-sm font-medium">취소</button>
          <button onClick={go} disabled={!ok || saving} className="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-bold disabled:opacity-50 inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} 옮기기
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

export default function RackBoard({ building, siteData = [], onOpenRack, onOpenServer, onRenameRack, onDeleteRack, onAddRack, onMoved, showToast, onOpenFieldAsset }) {
  const [movingRacks, setMovingRacks] = useState(false); // 랙 옮기기 창 (RackMoveModal)
  const [drag, setDrag] = useState(null);     // { server, rack }
  const [hover, setHover] = useState(null);   // { rackId, start, error }
  const [move, setMove] = useState(null);
  const racks = building.racks || [];
  const count = racks.reduce((n, r) => n + (r.servers || []).length, 0);
  const [boardRef, PX] = useFitPx(Math.max(1, ...racks.map((r) => r.total_u_space || 42)), racks.length > 0);

  const startAt = (e, rack) => {
    const total = rack.total_u_space || 42;
    const y = e.clientY - e.currentTarget.getBoundingClientRect().top;
    const u = total - Math.floor(y / PX);
    const size = drag.server.size_u || 1;
    return u - Math.floor((size - 1) / 2);
  };
  const over = (e, rack) => {
    if (!drag) return;
    e.preventDefault();
    const start = startAt(e, rack);
    if (hover?.rackId === rack.id && hover.start === start) return;
    setHover({ rackId: rack.id, start, error: busy(rack, start, drag.server.size_u || 1, drag.server.id) });
  };
  const drop = (e, rack) => {
    e.preventDefault();
    if (!drag) return;
    const start = startAt(e, rack);
    const err = busy(rack, start, drag.server.size_u || 1, drag.server.id);
    const same = rack.id === drag.rack.id && start === drag.server.start_u;
    if (err) showToast(err, 'error');
    else if (!same) setMove({ server: drag.server, fromRack: drag.rack, toRack: rack, start,
      fromLabel: `${building.name} · ${drag.rack.name}`, toLabel: `${building.name} · ${rack.name}` });
    setDrag(null); setHover(null);
  };

  return (
    <div className="flex-1 min-w-0 animate-in fade-in duration-300">
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <h2 className="text-xl font-bold text-slate-800 flex items-center"><MenuIcon view="topology" size={20} className="mr-2" /> {building.name} 랙 현황판</h2>
        <span className="text-sm text-slate-500">랙 {racks.length}개 · 장비 {count}대 · 서버를 다른 랙의 빈 U로 끌어 놓으면 옮깁니다</span>
        <span className="flex-1" />
        {racks.length > 0 && (
          <button onClick={() => setMovingRacks(true)} className="inline-flex items-center gap-1 text-sm border border-slate-300 bg-white rounded-lg px-3 py-1.5 hover:bg-slate-50" title="랙을 통째로 다른 건물로">
            <MoveRight size={14} /> 랙 옮기기
          </button>
        )}
        <button onClick={onAddRack} className="inline-flex items-center gap-1 text-sm border border-slate-300 bg-white rounded-lg px-3 py-1.5 hover:bg-slate-50"><Plus size={14} /> 랙 추가</button>
      </div>
      {movingRacks && (
        <RackMoveModal siteData={siteData} building={building} showToast={showToast}
          onClose={() => setMovingRacks(false)} onMoved={onMoved} />
      )}
      {racks.length === 0 ? (
        <div className="text-slate-500 text-sm">랙이 없습니다. 「랙 추가」로 만드세요.</div>
      ) : (
        <div ref={boardRef} className="flex gap-3.5 overflow-x-auto pb-3 items-start">
          {racks.map((rack) => {
            const total = rack.total_u_space || 42;
            const used = (rack.servers || []).reduce((n, s) => n + (s.size_u || 1), 0);
            const target = hover?.rackId === rack.id;
            return (
              <div key={rack.id} className={`shrink-0 w-[240px] bg-white rounded-xl p-3 border ${target ? (hover.error ? 'border-red-400' : 'border-blue-500 ring-4 ring-blue-500/10') : 'border-slate-200'}`}>
                <div className="flex items-baseline justify-between gap-1">
                  <button onClick={() => onOpenRack(rack)} className="text-base font-bold text-blue-700 hover:underline truncate" title="랙 하나 크게 보기">{rack.name}</button>
                  <span className="flex gap-1 shrink-0">
                    <button onClick={() => onRenameRack(rack)} className="text-slate-400 hover:text-blue-600" title="랙 수정" aria-label={`${rack.name} 수정`}><Edit size={15} /></button>
                    <button onClick={() => onDeleteRack(rack)} className="text-slate-400 hover:text-red-600" title="랙 삭제" aria-label={`${rack.name} 삭제`}><Trash2 size={15} /></button>
                  </span>
                </div>
                <div className="text-xs text-slate-500 mb-2 truncate">{rack.location || '위치 미지정'} · {used}/{total}U · {(rack.servers || []).length}대</div>
                <div data-rack-body className="relative bg-slate-800 rounded-md" style={{ height: total * PX }}
                  onDragOver={(e) => over(e, rack)} onDragLeave={() => setHover((h) => (h?.rackId === rack.id ? null : h))} onDrop={(e) => drop(e, rack)}>
                  {(rack.servers || []).filter((s) => s.start_u != null).map((s) => {
                    const size = s.size_u || 1;
                    const dragging = drag?.server.id === s.id;
                    return (
                      <button key={s.id} draggable title={`${s.hostname} · U${s.start_u}${size > 1 ? `~U${s.start_u + size - 1}` : ''} · ${s.model_name || ''}`}
                        onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(s.id)); setDrag({ server: s, rack }); }}
                        onDragEnd={() => { setDrag(null); setHover(null); }}
                        onClick={() => onOpenServer(rack, s)}
                        className={`absolute left-1 right-1 rounded-[3px] text-left px-2 font-semibold overflow-hidden whitespace-nowrap cursor-grab ${dragging ? 'opacity-35 outline outline-2 outline-dashed outline-slate-400' : ''} ${size >= 3 ? 'bg-indigo-100 text-indigo-900' : 'bg-blue-100 text-blue-900'} hover:ring-2 hover:ring-blue-400`}
                        style={{ top: (total - (s.start_u + size - 1)) * PX + 1, height: size * PX - 2, lineHeight: `${size * PX - 2}px`, fontSize: Math.min(12, size * PX - 3) }}>
                        {s.hostname}
                      </button>
                    );
                  })}
                  {target && drag && (
                    <div className={`absolute left-1 right-1 rounded-[3px] border-2 border-dashed pointer-events-none text-xs font-bold px-2 overflow-hidden whitespace-nowrap ${hover.error ? 'border-red-400 text-red-300 bg-red-500/10' : 'border-blue-400 text-blue-200 bg-blue-500/10'}`}
                      style={{ top: Math.max(0, (total - (hover.start + (drag.server.size_u || 1) - 1)) * PX + 1), height: (drag.server.size_u || 1) * PX - 2 }}>
                      {drag.server.hostname} · {hover.start}U
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {move && <MoveDialog move={move} showToast={showToast} onOpenFieldAsset={onOpenFieldAsset}
        onClose={() => setMove(null)} onMoved={(r) => { setMove(null); onMoved(r); }} />}
    </div>
  );
}
