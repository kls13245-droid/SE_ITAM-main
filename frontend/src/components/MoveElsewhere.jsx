import { useEffect, useState } from 'react';
import { X, Loader2, CheckCircle2, AlertTriangle } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { FieldChange } from './RackBoard';

/*
 * 서버 상세의 「다른 곳으로 옮기기」 (2026-12-09): 캠퍼스 → 건물 → 랙 → 시작 U.
 * 검사는 서버가 한다(POST …/move/ dry_run): U 겹침·랙 높이·옮길 건물의 같은 호스트명.
 * 호스트명이 겹치면 막지 않고 「새 호스트명」 칸을 띄워 새 이름으로 옮긴다(랙 장비·H/W 현황 이름 함께 변경).
 * 다른 건물로 옮기면 H/W 현황(현장 장비)의 단지·현장도 바뀐다: 단지 = 캠퍼스, 현장 = 건물 + 원래 제품 (사용자 결정).
 */
const PX = 8;
const sel = 'border border-slate-300 rounded-lg px-2 py-1.5 text-sm bg-white w-full';

const firstFree = (rack, size, exceptId) => {
  const total = rack?.total_u_space || 42;
  for (let u = 1; u + size - 1 <= total; u += 1) {
    const hit = (rack.servers || []).some((s) => s.id !== exceptId && s.start_u != null
      && u <= s.start_u + (s.size_u || 1) - 1 && u + size - 1 >= s.start_u);
    if (!hit) return u;
  }
  return 1;
};

const whereIs = (siteData, rackId) => {
  for (const c of siteData) for (const b of c.buildings || []) if ((b.racks || []).some((r) => r.id === rackId)) return { c, b };
  return { c: siteData[0], b: siteData[0]?.buildings?.[0] };
};

export default function MoveElsewhere({ server, rack, siteData, onClose, onMoved, onOpenFieldAsset, showToast }) {
  const size = server.size_u || 1;
  const here = whereIs(siteData, rack.id);
  const [campusId, setCampusId] = useState(here.c?.id);
  const [buildingId, setBuildingId] = useState(here.b?.id);
  const [rackId, setRackId] = useState(null);
  const [start, setStart] = useState('');
  const [check, setCheck] = useState(null);
  const [saving, setSaving] = useState(false);
  const [rename, setRename] = useState(null); // 호스트명이 겹치면 받는 새 이름 (null = 이름 그대로)

  const campus = siteData.find((c) => c.id === Number(campusId));
  const buildings = campus?.buildings || [];
  const building = buildings.find((b) => b.id === Number(buildingId));
  const racks = building?.racks || [];
  const target = racks.find((r) => r.id === Number(rackId));
  const startU = Number(start);

  const pickCampus = (id) => { setCampusId(id); setBuildingId(''); setRackId(null); setStart(''); };
  const pickBuilding = (id) => { setBuildingId(id); setRackId(null); setStart(''); setRename(null); };
  const pickRack = (id) => {
    setRename(null);
    setRackId(id);
    const r = racks.find((x) => x.id === Number(id));
    setStart(r ? String(firstFree(r, size, server.id)) : '');
  };

  const key = `${target?.id}:${startU}:${rename ?? ''}`;
  useEffect(() => {
    if (!target || !startU) return undefined;
    let live = true;
    const body = { rack_id: target.id, start_u: startU, dry_run: true, ...(rename !== null ? { new_hostname: rename } : {}) };
    const t = setTimeout(() => {
      apiJson(`/api/server/${server.id}/move/`, jsonBody('POST', body))
        .then((r) => { if (live) setCheck({ key, ...r }); })
        .catch((e) => { if (live) setCheck({ key, problems: [e.message] }); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [server.id, target, startU, rename, key]);

  const current = check && target && check.key === key ? check : null;
  const askName = rename !== null || !!current?.hostname_clash;
  const sameSpot = target?.id === rack.id && startU === server.start_u;
  const ok = current && current.problems.length === 0 && !sameSpot;
  const total = target?.total_u_space || 42;

  const go = () => {
    setSaving(true);
    apiJson(`/api/server/${server.id}/move/`, jsonBody('POST', { rack_id: target.id, start_u: startU, ...(rename !== null ? { new_hostname: rename } : {}) }))
      .then((r) => {
        showToast(`${r.renamed ? `이름 ${r.renamed} · ` : `${server.hostname}: `}${r.from} → ${r.to}${r.field_asset_changed ? ` (H/W 현황: ${r.field_asset_changed})` : ''}`);
        onMoved({ campus_id: campus.id, building_id: building.id, rack_id: target.id, server_id: server.id });
      })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };

  return (
    <div className="fixed inset-0 bg-slate-900/45 z-[70] flex items-center justify-center p-4" onMouseDown={onClose}>
      <div role="dialog" aria-label="다른 곳으로 옮기기" className="bg-white rounded-2xl shadow-2xl w-full max-w-3xl overflow-hidden" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between px-6 pt-5">
          <div>
            <h3 className="text-lg font-bold text-slate-800">다른 곳으로 옮기기 · <span className="font-mono">{server.hostname}</span></h3>
            <p className="text-sm text-slate-500 mt-1">지금: {here.c?.name} › {here.b?.name} › {rack.name} · {server.start_u}–{server.start_u + size - 1}U ({size}U)</p>
          </div>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="flex flex-wrap gap-5 px-6 py-4">
          <div className="flex-1 min-w-[280px] grid grid-cols-2 gap-3 content-start text-sm">
            <label className="flex flex-col gap-1 text-slate-600">캠퍼스
              <select className={sel} value={campusId ?? ''} onChange={(e) => pickCampus(e.target.value)}>
                {siteData.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select></label>
            <label className="flex flex-col gap-1 text-slate-600">건물
              <select className={sel} value={buildingId ?? ''} onChange={(e) => pickBuilding(e.target.value)}>
                <option value="">— 고르세요 —</option>
                {buildings.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select></label>
            <label className="flex flex-col gap-1 text-slate-600">랙
              <select className={sel} value={rackId ?? ''} onChange={(e) => pickRack(e.target.value)} disabled={!building}>
                <option value="">— 고르세요 —</option>
                {racks.map((r) => {
                  const free = (r.total_u_space || 42) - (r.servers || []).reduce((n, s) => n + (s.size_u || 1), 0);
                  return <option key={r.id} value={r.id}>{r.name} (빈 U {free})</option>;
                })}
              </select></label>
            <label className="flex flex-col gap-1 text-slate-600">시작 U
              <input type="number" min="1" className={sel} value={start} onChange={(e) => setStart(e.target.value)} disabled={!target} /></label>
            {askName && (
              <label className="col-span-2 flex flex-col gap-1 text-slate-600">
                <span>새 호스트명 <span className="text-xs text-slate-500">— 같은 이름이 있어 바꿔서 옮깁니다 (랙 장비·H/W 현황 이름 함께)</span></span>
                <input className={`${sel} font-mono ${current?.hostname_clash ? 'border-red-400 bg-red-50/40' : ''}`} value={rename ?? ''}
                  placeholder={`예: ${server.hostname}-${(building?.name || '').replace(/\s+/g, '')}`} autoFocus
                  onChange={(e) => setRename(e.target.value)} aria-label="새 호스트명" />
              </label>
            )}
            <div className="col-span-2 min-h-[24px]">
              {!target ? <span className="text-slate-400">옮길 랙을 고르세요.</span>
                : sameSpot ? <span className="text-slate-500">지금 자리와 같습니다.</span>
                  : !current ? <span className="text-slate-400 inline-flex items-center gap-1"><Loader2 size={14} className="animate-spin" /> 확인 중…</span>
                    : current.problems.length === 0
                      ? <span className="text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={15} /> {target.name} {startU}–{startU + size - 1}U 빈 자리{current.cross_building || rename !== null ? ` · ${building.name}에 ${current.hostname} 없음` : ''}</span>
                      : current.problems.map((p, i) => <div key={i} className="text-red-600 flex items-start gap-1"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{p}</div>)}
            </div>
            {ok && current.cross_building && current.field_asset?.new_complex && (
              <div className="col-span-2 -mt-3"><FieldChange fa={current.field_asset} onOpen={onOpenFieldAsset} /></div>
            )}
          </div>
          <div className="w-[150px] shrink-0">
            <div className="text-xs text-slate-500 mb-1">{target ? `${target.name} 미리보기` : '랙 미리보기'}</div>
            <div className="relative bg-slate-800 rounded-md" style={{ height: total * PX }}>
              {(target?.servers || []).filter((s) => s.start_u != null && s.id !== server.id).map((s) => (
                <div key={s.id} title={s.hostname} className="absolute left-1 right-1 bg-blue-200 rounded-[2px]"
                  style={{ top: (total - (s.start_u + (s.size_u || 1) - 1)) * PX + 1, height: (s.size_u || 1) * PX - 2 }} />
              ))}
              {target && startU > 0 && (
                <div className={`absolute left-1 right-1 border-2 border-dashed rounded-[2px] text-[10px] leading-none px-1 overflow-hidden ${ok ? 'border-blue-400 text-blue-200' : 'border-red-400 text-red-300'}`}
                  style={{ top: Math.max(0, (total - (startU + size - 1)) * PX + 1), height: Math.max(PX, size * PX - 2) }}>{rename?.trim() || server.hostname}</div>
              )}
            </div>
          </div>
        </div>
        <div className="flex justify-end gap-2 px-6 py-3 bg-slate-50 border-t">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-sm font-medium">취소</button>
          <button onClick={go} disabled={!ok || saving} className="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-bold disabled:opacity-50 inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} {target ? `${rename !== null && rename.trim() ? `${rename.trim()}(으)로 이름 바꿔 ` : ''}${building?.name} ${target.name}로 옮기기` : '옮기기'}
          </button>
        </div>
      </div>
    </div>
  );
}
