import { useMemo, useState } from 'react';
import { MapPin, Server, X, Loader2 } from 'lucide-react';
import { apiJson } from '../api/client';
import { rackPlace, COORD_RE, cleanCoord } from './rackShared';

/*
 * 랙 추가·수정 창 (2026-12-18 강민수: 데이터센터 안 실제 위치를 적고 보이게)
 * 이름 · 높이 + 위치 좌표 X · Y (숫자 예: 12, 또는 s숫자 예: s12 — 데이터센터마다 다름) + 선택: 층 · 실/구역 · 상세 위치 메모.
 * 같은 건물의 다른 랙에 쓴 층·실 이름은 고르기 목록으로 보여 이름이 제각각이 되지 않게 한다.
 * 같은 건물·층·실·X·Y 에 다른 랙이 있으면 저장은 되고 알림만 (서버 _place_warnings).
 */
const input = 'w-full border border-slate-300 rounded-lg px-2.5 py-2 text-sm focus:ring-2 focus:ring-blue-500 outline-none';
const label = 'block text-xs font-bold text-slate-700 mb-1';
const COORDS = [['x', 'X'], ['y', 'Y']];

export default function RackInfoModal({ rack, building, onClose, onSaved, showToast }) {
  const isNew = !rack?.id;
  const [f, setF] = useState(() => ({
    name: rack?.name || '', total_u_space: rack?.total_u_space || 42,
    floor: rack?.floor || '', room: rack?.room || '', x: rack?.x || '', y: rack?.y || '', location: rack?.location || '',
  }));
  const [saving, setSaving] = useState(false);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  const others = useMemo(() => (building?.racks || []).filter((r) => r.id !== rack?.id), [building, rack]);
  const opts = (k) => [...new Set(others.map((r) => r[k]).filter(Boolean))].sort();
  const key = (r) => [r.floor, r.room, cleanCoord(r.x), cleanCoord(r.y)].map((v) => String(v || '').toLowerCase()).join('|');
  const clash = f.x && f.y && others.find((r) => key(r) === key(f));
  const badXY = COORDS.filter(([k]) => cleanCoord(f[k]) && !COORD_RE.test(cleanCoord(f[k]))).map(([, l]) => l);

  const save = () => {
    if (!f.name.trim()) { showToast('랙 이름을 입력해 주세요.', 'error'); return; }
    if (badXY.length) { showToast(`${badXY.join('·')} 좌표는 숫자 또는 s숫자로 입력해 주세요. (예: 12, s12)`, 'error'); return; }
    setSaving(true);
    const req = isNew
      ? apiJson('/api/rack/add/', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...f, building_id: building.id }) })
      : apiJson(`/api/rack/update/${rack.id}/`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(f) });
    req.then((r) => { (r.warnings || []).forEach((w) => showToast(w, 'warning')); onSaved(r, isNew); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setSaving(false));
  };

  return (
    <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center z-[70] p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg flex flex-col overflow-hidden" role="dialog" aria-label={isNew ? '랙 추가' : '랙 수정'}>
        <div className="p-5 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
          <h3 className="text-lg font-bold text-slate-800 flex items-center gap-2"><Server className="text-blue-500" size={20} />
            {isNew ? `랙 추가${building ? ` · ${building.name}` : ''}` : `랙 수정 · ${rack.name}`}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 hover:bg-slate-200 p-1.5 rounded-full" aria-label="닫기"><X size={20} /></button>
        </div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-2"><label className={label}>랙 이름 (필수)</label>
              <input className={input} value={f.name} onChange={set('name')} placeholder="예: NRD-K DAQ Rack 3" autoFocus /></div>
            <div><label className={label}>높이 (U)</label>
              <input className={input} type="number" min={1} max={60} value={f.total_u_space} onChange={(e) => setF((p) => ({ ...p, total_u_space: parseInt(e.target.value, 10) || '' }))} /></div>
          </div>
          <section className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
            <div className="flex items-center gap-1.5 text-sm font-bold text-slate-700 mb-2"><MapPin size={15} className="text-rose-500" /> 데이터센터 안 위치</div>
            <div className="flex items-center gap-3">
              {COORDS.map(([k, l]) => (
                <div key={k} className="w-36">
                  <div className="flex items-center gap-1.5">
                    <span className="text-sm font-bold text-slate-600 whitespace-nowrap">{l} :</span>
                    <input className={`${input} font-mono ${cleanCoord(f[k]) && !COORD_RE.test(cleanCoord(f[k])) ? 'border-red-400 ring-2 ring-red-200' : ''}`} value={f[k]} onChange={set(k)}
                      placeholder={k === 'x' ? '12 / s12' : '5 / s5'} maxLength={10} aria-label={`${l} 좌표`} />
                  </div>
                </div>
              ))}
              <p className="text-[11px] text-slate-500 leading-tight">숫자 또는 s숫자<br />(데이터센터 표기대로)</p>
            </div>
            <div className="grid grid-cols-3 gap-2 mt-2">
              <div><label className={label}>층 <span className="font-normal text-slate-400">(선택)</span></label>
                <input className={input} value={f.floor} onChange={set('floor')} placeholder="예: 3F" maxLength={20} list="rack-floor-opts" aria-label="층" />
                <datalist id="rack-floor-opts">{opts('floor').map((v) => <option key={v} value={v} />)}</datalist></div>
              <div className="col-span-2"><label className={label}>실·구역 <span className="font-normal text-slate-400">(선택)</span></label>
                <input className={input} value={f.room} onChange={set('room')} placeholder="예: 전산실 A" maxLength={50} list="rack-room-opts" aria-label="실·구역" />
                <datalist id="rack-room-opts">{opts('room').map((v) => <option key={v} value={v} />)}</datalist></div>
            </div>
            <div className="mt-2"><label className={label}>상세 위치 메모</label>
              <input className={input} value={f.location} onChange={set('location')} placeholder="예: 출입문 옆, 냉각기 앞" maxLength={100} /></div>
            <p className={`mt-2 text-xs ${clash ? 'text-amber-700 font-bold' : 'text-slate-500'}`}>
              {clash ? `⚠ 같은 위치에 ${clash.name} 랙이 이미 있습니다 (저장은 됩니다)` : rackPlace(f) ? `표시: ${building?.name ? `${building.name} · ` : ''}${rackPlace({ ...f, x: cleanCoord(f.x), y: cleanCoord(f.y) })}` : 'X·Y 좌표를 넣으면 사이트 현황 「위치 배치도」에 그 자리로 그려집니다.'}
            </p>
          </section>
        </div>
        <div className="p-5 border-t border-slate-100 bg-slate-50 flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-bold text-slate-600 hover:bg-slate-200 rounded-lg">취소</button>
          <button onClick={save} disabled={saving} className="px-4 py-2 text-sm font-bold bg-blue-600 hover:bg-blue-700 text-white rounded-lg shadow-sm inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />}{isNew ? '추가하기' : '저장'}</button>
        </div>
      </div>
    </div>
  );
}
