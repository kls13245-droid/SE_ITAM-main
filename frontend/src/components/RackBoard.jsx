import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Plus, Edit, Trash2, Loader2, ArrowRight, CheckCircle2, AlertTriangle, MoveRight, MapPin, LayoutGrid, Server, Image as ImageIcon } from 'lucide-react';
import { faceKey, readFacePref, useRackFaces, writeFacePref } from './rackFaces';
import KvmFace from './KvmFace';
import RackMoveModal from './RackMoveModal';
import { apiJson, jsonBody } from '../api/client';
import MenuIcon from './MenuIcon';
import FaceCheckButton from './FaceCheck';
import RackFloorMap from './RackFloorMap';
import { findBuilding, rackPlace } from './rackShared';

/*
 * 랙 현황판 (2026-12-09): 랙 U 그림을 나란히. (2026-12-16) 사이드바에서 체크한 랙을 건물과 상관없이 모두, 건물별로 묶어 보여 준다. 서버를 다른 랙(또는 같은 랙)의 빈 U로 끌어 놓으면
 * 확인 창 → POST /api/server/<id>/move/. 다른 건물이면 H/W 현황 단지·현장도 바뀜(FieldChange로 미리 보여 줌). 놓을 자리는 파란 점선, 랙 밖이면 빨간 점선(놓아도 안 옮김).
 * (2026-12-21) 다른 장비가 있는 자리면 주황 점선 — 그 장비를 끌어 온 장비가 비운 자리로 자동으로 맞바꾼다 (서버가 자리 계산·검사).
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

// 놓을 자리 검사: 랙 밖이면 error, 다른 장비가 있으면 swap(그 장비들과 자리 바꾸기)
const spot = (rack, start, size, exceptId) => {
  const total = rack.total_u_space || 42;
  if (start < 1 || start + size - 1 > total) return { error: `랙 높이(${total}U)를 벗어납니다.`, swap: [] };
  const swap = (rack.servers || []).filter((s) => s.id !== exceptId && s.start_u != null
    && start <= s.start_u + (s.size_u || 1) - 1 && start + size - 1 >= s.start_u);
  return { error: null, swap };
};

// 다른 건물로 옮기면 연결된 H/W 현황 기록의 단지·현장도 함께 바뀐다 (현장의 제품 부분은 유지)
export function FieldChange({ fa, onOpen }) {
  return (
    <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">
      <b>H/W 현황도 함께 바뀝니다.</b>
      <div className="mt-1 grid grid-cols-[auto_1fr] gap-x-2">
        <span className="text-blue-700">단지</span><span>{fa.complex || '—'} → <b>{fa.new_complex}</b></span>
        <span className="text-blue-700">현장</span><span>{fa.site_group || '—'} → <b>{fa.new_site_group}</b></span>
      </div>
      <button className="block mt-1 text-blue-700 hover:underline" onClick={() => onOpen(fa.id)}>H/W 현황 기록 열기 →</button>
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
      .then((r) => { showToast(`${server.hostname}: ${r.from} → ${r.to}${r.swapped?.length ? ` · 자리 바꾸기: ${r.swapped.map((x) => `${x.hostname} → ${x.to_u}U`).join(', ')}` : ''}${r.field_asset_changed ? ` (H/W 현황: ${r.field_asset_changed})` : ''}`); onMoved(r); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };
  const ok = check && check.problems.length === 0;
  const swap = (ok && check.swap) || [];
  // 본문(main)은 z-0 쌓임 맥락이라 그 안의 창은 상단 바 아래에 깔린다 → body에 직접 그린다
  return createPortal(
    <div className="fixed inset-0 bg-slate-900/45 z-[70] flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="서버 옮기기 확인" className="bg-white rounded-2xl shadow-2xl w-full max-w-md overflow-hidden" onMouseDown={(e) => e.stopPropagation()}>
        <div className="p-5">
          <h3 className="text-lg font-bold text-slate-800">{swap.length ? '자리를 바꿀까요?' : '서버를 옮길까요?'}</h3>
          <p className="mt-2"><b className="font-mono">{server.hostname}</b> <span className="text-sm text-slate-500">({server.model_name || '모델 미상'}, {size}U)</span></p>
          <div className="mt-3 grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-sm">
            <div className="bg-slate-100 rounded-lg p-2.5">{fromLabel || fromRack.name}<br /><span className="text-slate-500">{server.start_u}–{server.start_u + size - 1}U</span></div>
            <ArrowRight className="text-blue-600" size={20} />
            <div className="bg-blue-50 border border-blue-200 rounded-lg p-2.5">{toLabel || toRack.name}<br /><span className="text-blue-700">{start}–{start + size - 1}U</span></div>
          </div>
          <div className="mt-3 text-sm min-h-[24px]">
            {!check ? <span className="text-slate-400 inline-flex items-center gap-1"><Loader2 size={14} className="animate-spin" /> 확인 중…</span>
              : ok && swap.length ? (
                <div className="rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-amber-900">
                  <b>그 자리의 장비는 비는 자리로 옮깁니다.</b>
                  {swap.map((x) => (
                    <div key={x.id} className="mt-1 flex items-center gap-1.5"><span className="font-mono font-semibold">{x.hostname}</span>
                      <span className="text-amber-700">{toRack.name} {x.from_u}–{x.from_u + x.size_u - 1}U → {x.to_rack} {x.to_u}–{x.to_u + x.size_u - 1}U</span></div>
                  ))}
                </div>
              )
              : ok ? <span className="text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={15} /> 빈 자리, 랙 높이 안{check.cross_building ? ', 옮길 건물에 같은 호스트명 없음' : ''}</span>
                : check.problems.map((p, i) => <div key={i} className="text-red-600 flex items-start gap-1"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{p}</div>)}
          </div>
          {ok && check.cross_building && check.field_asset?.new_complex && <FieldChange fa={check.field_asset} onOpen={onOpenFieldAsset} />}
          <p className="mt-3 text-xs text-slate-500">IP·스위치 포트는 그대로 둡니다. 옮긴 기록(누가·언제·어디서 어디로)은 변경 이력에 남습니다.</p>
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 bg-slate-50 border-t">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-sm font-medium">취소</button>
          <button onClick={go} disabled={!ok || saving} className="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-bold disabled:opacity-50 inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} {swap.length ? '자리 바꾸기' : '옮기기'}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

export default function RackBoard({ building, siteData = [], shown = [], onShowRacks, onOpenRack, onOpenServer, onRenameRack, onDeleteRack, onAddRack, onMoved, showToast, onOpenFieldAsset }) {
  const [movingRacks, setMovingRacks] = useState(false); // 옮기기 창 (RackMoveModal)
  const [drag, setDrag] = useState(null);     // { server, rack, where }
  const [hover, setHover] = useState(null);   // { rackId, start, error }
  const [move, setMove] = useState(null);
  // 보기: 랙 구성도 | 위치 배치도 (2026-12-18, 브라우저에 기억)
  const [mode, setModeRaw] = useState(() => { try { return localStorage.getItem('rackBoardMode') || 'rack'; } catch { return 'rack'; } });
  const setMode = (m) => { setModeRaw(m); try { localStorage.setItem('rackBoardMode', m); } catch { /* 저장 못 해도 괜찮음 */ } };
  const racks = shown.map((x) => x.rack);
  // 장비 앞면 그림 (2026-12-18): 서버 데이터 폴더에 Visio 그림이 있으면 모델별로 깐다. 켜고 끄기는 브라우저에 기억
  const [showFaces, setShowFaces] = useState(readFacePref);
  const faces = useRackFaces(racks.flatMap((r) => r.servers || []), showFaces && mode === 'rack');
  const toggleFaces = () => { writeFacePref(!showFaces); setShowFaces(!showFaces); };
  const count = racks.reduce((n, r) => n + (r.servers || []).length, 0);
  const [boardRef, PX] = useFitPx(Math.max(1, ...racks.map((r) => r.total_u_space || 42)), racks.length > 0);
  // 건물별로 묶기 (순서 = 사이트 기준표)
  const groups = [];
  for (const x of shown) {
    const g = groups[groups.length - 1];
    if (g && g.b.id === x.b.id) g.items.push(x); else groups.push({ b: x.b, c: x.c, items: [x] });
  }
  const where = (x) => `${x.c.name} › ${x.b.name}`;
  // 옮기기 창의 출발 건물: 지금 고른 건물, 없으면 첫 번째로 보이는 랙의 건물
  const moveFrom = building || (shown[0] && { ...shown[0].b, campusName: shown[0].c.name });
  // 위치 배치도에 그릴 건물: 고른 랙들의 건물 + 지금 고른 건물
  const mapBuildings = [];
  for (const id of [...(building ? [building.id] : []), ...groups.map((g) => g.b.id)]) {
    const hit = findBuilding(siteData, id);
    if (hit && !mapBuildings.some((x) => x.b.id === id)) mapBuildings.push(hit);
  }
  const shownIds = new Set(racks.map((r) => r.id));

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
    setHover({ rackId: rack.id, start, ...spot(rack, start, drag.server.size_u || 1, drag.server.id) });
  };
  const drop = (e, x) => {
    e.preventDefault();
    if (!drag) return;
    const rack = x.rack;
    const start = startAt(e, rack);
    const { error: err } = spot(rack, start, drag.server.size_u || 1, drag.server.id);
    const same = rack.id === drag.rack.id && start === drag.server.start_u;
    if (err) showToast(err, 'error');
    else if (!same) setMove({ server: drag.server, fromRack: drag.rack, toRack: rack, start,
      fromLabel: `${where(drag.where)} · ${drag.rack.name}`, toLabel: `${where(x)} · ${rack.name}` });
    setDrag(null); setHover(null);
  };

  return (
    <div className="flex-1 min-w-0 animate-in fade-in duration-300">
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <h2 className="text-xl font-bold text-slate-800 flex items-center"><MenuIcon view="topology" size={20} className="mr-2" /> 랙 현황판</h2>
        <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5" role="radiogroup" aria-label="보기">
          {[['rack', '랙 구성도', Server], ['map', '위치 배치도', LayoutGrid]].map(([k, l, Icon]) => (
            <button key={k} role="radio" aria-checked={mode === k} onClick={() => setMode(k)}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-sm ${mode === k ? 'bg-white shadow-sm font-bold text-slate-800' : 'text-slate-500 hover:text-slate-700'}`}><Icon size={14} /> {l}</button>
          ))}
        </div>
        {mode === 'rack' && (
          <>
          <button onClick={toggleFaces} aria-pressed={showFaces}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-sm ${showFaces ? 'border-blue-300 bg-blue-50 text-blue-700 font-semibold' : 'border-slate-200 text-slate-500 hover:text-slate-700'}`}
            title="장비 앞면 그림(Visio 스텐실)을 모델별로 보여 줍니다. 맞는 그림이 없는 모델은 지금처럼 이름만">
            <ImageIcon size={14} /> 장비 그림
          </button>
          <FaceCheckButton className="-ml-1.5" />
          </>
        )}
        <span className="text-sm text-slate-500">고른 랙 {racks.length}개{groups.length > 1 ? ` (건물 ${groups.length}곳)` : ''} · 장비 {count}대 · 서버를 다른 랙의 빈 U로 끌어 놓으면 옮깁니다</span>
        <span className="flex-1" />
        {moveFrom && (
          <button onClick={() => setMovingRacks(true)} className="inline-flex items-center gap-1 text-sm font-semibold border border-blue-200 text-blue-700 bg-blue-50 rounded-lg px-3 py-1.5 hover:bg-blue-100" title="서버를 다른 랙·건물로, 또는 랙을 통째로 다른 건물로">
            <MoveRight size={14} /> 옮기기 (서버·랙)
          </button>
        )}
        <button onClick={onAddRack} disabled={!building} title={building ? `${building.name}에 랙 추가` : '왼쪽에서 건물을 먼저 고르세요'}
          className="inline-flex items-center gap-1 text-sm border border-slate-300 bg-white rounded-lg px-3 py-1.5 hover:bg-slate-50 disabled:opacity-50"><Plus size={14} /> 랙 추가{building ? ` (${building.name})` : ''}</button>
      </div>
      {movingRacks && moveFrom && (
        <RackMoveModal siteData={siteData} building={moveFrom} initialRackId={shown.find((x) => x.b.id === moveFrom.id)?.rack.id} showToast={showToast} onOpenFieldAsset={onOpenFieldAsset}
          onClose={() => setMovingRacks(false)} onMoved={onMoved} />
      )}
      {mode === 'map' ? (
        <RackFloorMap buildings={mapBuildings} shownIds={shownIds} onToggle={(r) => onShowRacks?.([r.id], !shownIds.has(r.id))} onEdit={onRenameRack} />
      ) : racks.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
          <p className="text-sm text-slate-600">볼 랙을 고르세요. 왼쪽에서 건물을 펼쳐 랙을 체크하면 여기에 모두 나옵니다 (다른 건물 랙도 같이).</p>
          {building && (building.racks || []).length > 0 && (
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {(building.racks || []).map((r) => (
                <button key={r.id} onClick={() => onShowRacks?.([r.id], true)} className="px-3 py-1.5 rounded-lg border border-slate-200 text-sm hover:border-blue-400 hover:text-blue-700">
                  {r.name} <span className="text-slate-400">{(r.servers || []).length}대</span>
                </button>
              ))}
              <button onClick={() => onShowRacks?.((building.racks || []).map((r) => r.id), true)} className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-sm font-semibold">{building.name} 전체 보기</button>
            </div>
          )}
        </div>
      ) : (
        <div ref={boardRef} className="flex gap-6 overflow-x-auto pb-3 items-start">
          {groups.map((g) => (
            <section key={g.b.id} aria-label={`${g.c.name} ${g.b.name}`} className="shrink-0">
              <div className="flex items-center gap-1.5 mb-1.5 text-[13px]">
                <span className="font-semibold text-slate-500">{g.c.name}</span><span className="text-slate-300">›</span>
                <b className="text-slate-800">{g.b.name}</b>
                <button onClick={() => onShowRacks?.(g.items.map((x) => x.rack.id), false)} className="ml-1 text-[11px] text-slate-400 hover:text-slate-700" title="이 건물 랙 숨기기">숨기기</button>
              </div>
              <div className="flex gap-3.5 items-start">
          {g.items.map((x) => {
            const { rack } = x;
            const total = rack.total_u_space || 42;
            const used = (rack.servers || []).reduce((n, s) => n + (s.size_u || 1), 0);
            const target = hover?.rackId === rack.id;
            return (
              <div key={rack.id} className={`shrink-0 w-[240px] bg-white rounded-xl p-3 border ${target ? (hover.error ? 'border-red-400' : hover.swap?.length ? 'border-amber-500 ring-4 ring-amber-500/10' : 'border-blue-500 ring-4 ring-blue-500/10') : 'border-slate-200'}`}>
                <div className="flex items-baseline justify-between gap-1">
                  <button onClick={() => onOpenRack(rack, x.b, x.c)} className="text-base font-bold text-blue-700 hover:underline truncate" title="랙 하나 크게 보기">{rack.name}</button>
                  <span className="flex gap-1 shrink-0">
                    <button onClick={() => onShowRacks?.([rack.id], false)} className="text-slate-300 hover:text-slate-600 text-xs" title="현황판에서 숨기기" aria-label={`${rack.name} 숨기기`}>✕</button>
                    <button onClick={() => onRenameRack(rack)} className="text-slate-400 hover:text-blue-600" title="랙 수정" aria-label={`${rack.name} 수정`}><Edit size={15} /></button>
                    <button onClick={() => onDeleteRack(rack)} className="text-slate-400 hover:text-red-600" title="랙 삭제" aria-label={`${rack.name} 삭제`}><Trash2 size={15} /></button>
                  </span>
                </div>
                <div className="text-xs text-slate-500 truncate flex items-center gap-1" title={[rackPlace(rack), rack.location].filter(Boolean).join(' · ') || '위치 미입력 — 수정에서 넣으세요'}>
                  <MapPin size={12} className={rackPlace(rack) ? 'text-rose-500 shrink-0' : 'text-slate-300 shrink-0'} />
                  <span className={`truncate ${rackPlace(rack) ? 'text-slate-700 font-semibold' : 'text-slate-400'}`}>{rackPlace(rack) || rack.location || '위치 미입력'}</span>
                </div>
                <div className="text-xs text-slate-500 mb-2 truncate">{used}/{total}U · {(rack.servers || []).length}대{rackPlace(rack) && rack.location ? ` · ${rack.location}` : ''}</div>
                <div data-rack-body className="relative bg-slate-800 rounded-md" style={{ height: total * PX }}
                  onDragOver={(e) => over(e, rack)} onDragLeave={() => setHover((h) => (h?.rackId === rack.id ? null : h))} onDrop={(e) => drop(e, x)}>
                  {(rack.servers || []).filter((s) => s.start_u != null).map((s) => {
                    const size = s.size_u || 1;
                    const dragging = drag?.server.id === s.id;
                    if (s.specs?.asset_type === 'kvm') {   // KVM 은 랙 크게 보기와 같은 KVM 콘솔 그림 (2026-12-28)
                      const h = size * PX - 2;
                      return (
                        <button key={s.id} draggable title={`KVM${s.hostname ? ` · ${s.hostname}` : ''} · U${s.start_u}`}
                          onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(s.id)); setDrag({ server: s, rack, where: x }); }}
                          onDragEnd={() => { setDrag(null); setHover(null); }}
                          onClick={() => onOpenServer(rack, s, x.b, x.c)}
                          className={`absolute left-1 right-1 rounded-[2px] overflow-hidden cursor-grab bg-slate-900 hover:ring-2 hover:ring-blue-400 ${dragging ? 'opacity-35 outline outline-2 outline-dashed outline-slate-400' : ''}`}
                          style={{ top: (total - (s.start_u + size - 1)) * PX + 1, height: h }}>
                          <KvmFace status={s.status} className="absolute inset-0 w-full h-full pointer-events-none select-none" />
                          <span className="absolute left-1 top-1/2 -translate-y-1/2 max-w-[80%] truncate rounded-[3px] bg-black/70 text-white font-semibold px-1 leading-tight"
                            style={{ fontSize: Math.min(11, Math.max(9, h - 4)) }}>{s.status === 'MAINT' ? 'KVM 사용 불가' : 'KVM'}</span>
                        </button>
                      );
                    }
                    const face = faces[faceKey(s)];
                    if (face) {
                      const h = size * PX - 2;
                      return (
                        <button key={s.id} draggable title={`${s.hostname} · U${s.start_u}${size > 1 ? `~U${s.start_u + size - 1}` : ''} · ${s.model_name || ''}\n그림: ${face.name}${face.generic ? ' (같은 제조사 기본 베젤)' : face.similar ? ' (비슷한 모델 그림)' : ''}`}
                          onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(s.id)); setDrag({ server: s, rack, where: x }); }}
                          onDragEnd={() => { setDrag(null); setHover(null); }}
                          onClick={() => onOpenServer(rack, s, x.b, x.c)}
                          className={`absolute left-1 right-1 rounded-[2px] overflow-hidden cursor-grab bg-slate-900 hover:ring-2 hover:ring-blue-400 ${dragging ? 'opacity-35 outline outline-2 outline-dashed outline-slate-400' : ''}`}
                          style={{ top: (total - (s.start_u + size - 1)) * PX + 1, height: h }}>
                          <img src={face.url} alt="" draggable={false} className="absolute inset-0 w-full h-full object-fill pointer-events-none select-none" />
                          <span className="absolute left-1 top-1/2 -translate-y-1/2 max-w-[80%] truncate rounded-[3px] bg-black/70 text-white font-semibold px-1 leading-tight"
                            style={{ fontSize: Math.min(11, Math.max(9, h - 4)) }}>{s.hostname}</span>
                        </button>
                      );
                    }
                    return (
                      <button key={s.id} draggable title={`${s.hostname} · U${s.start_u}${size > 1 ? `~U${s.start_u + size - 1}` : ''} · ${s.model_name || ''}`}
                        onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(s.id)); setDrag({ server: s, rack, where: x }); }}
                        onDragEnd={() => { setDrag(null); setHover(null); }}
                        onClick={() => onOpenServer(rack, s, x.b, x.c)}
                        className={`absolute left-1 right-1 rounded-[3px] text-left px-2 font-semibold overflow-hidden whitespace-nowrap cursor-grab ${dragging ? 'opacity-35 outline outline-2 outline-dashed outline-slate-400' : ''} ${size >= 3 ? 'bg-indigo-100 text-indigo-900' : 'bg-blue-100 text-blue-900'} hover:ring-2 hover:ring-blue-400`}
                        style={{ top: (total - (s.start_u + size - 1)) * PX + 1, height: size * PX - 2, lineHeight: `${size * PX - 2}px`, fontSize: Math.min(12, size * PX - 3) }}>
                        {s.hostname}
                      </button>
                    );
                  })}
                  {target && drag && (
                    <div className={`absolute left-1 right-1 rounded-[3px] border-2 border-dashed pointer-events-none text-xs font-bold px-2 overflow-hidden whitespace-nowrap ${hover.error ? 'border-red-400 text-red-300 bg-red-500/10' : hover.swap?.length ? 'border-amber-400 text-amber-900 bg-amber-300/60' : 'border-blue-400 text-blue-200 bg-blue-500/10'}`}
                      style={{ top: Math.max(0, (total - (hover.start + (drag.server.size_u || 1) - 1)) * PX + 1), height: (drag.server.size_u || 1) * PX - 2 }}>
                      {hover.swap?.length ? `⇄ ${hover.swap.map((x) => x.hostname).join(', ')}와 바꾸기` : `${drag.server.hostname} · ${hover.start}U`}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
              </div>
            </section>
          ))}
        </div>
      )}
      {move && <MoveDialog move={move} showToast={showToast} onOpenFieldAsset={onOpenFieldAsset}
        onClose={() => setMove(null)} onMoved={(r) => { setMove(null); onMoved(r); }} />}
    </div>
  );
}
