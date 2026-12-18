import { MapPin } from 'lucide-react';
import { natCmp, rackPlace } from './rackShared';

/*
 * 위치 배치도 (2026-12-18 강민수: 데이터센터 안 실제 랙 위치를 보이게)
 * 건물마다 (층 → 실·구역이 있으면 나누고) 좌표 X(가로) × Y(세로) 칸으로 그린다. 좌표는 숫자 또는 s숫자.
 * 현황판에서 고른 랙은 파란 테두리, 누르면 그 랙을 현황판에 보이기/숨기기. 위치를 안 넣은 랙은 아래에 따로.
 */
const usedU = (r) => (r.servers || []).reduce((n, s) => n + (s.size_u || 1), 0);

function RoomGrid({ racks, shownIds, onToggle, onEdit }) {
  const rows = [...new Set(racks.map((r) => r.y || '-'))].sort(natCmp);
  const cols = [...new Set(racks.map((r) => r.x || '-'))].sort(natCmp);
  const at = (row, col) => racks.filter((r) => (r.y || '-') === row && (r.x || '-') === col);
  return (
    <div className="overflow-x-auto">
      <table className="border-separate border-spacing-1.5">
        <thead><tr><th />{cols.map((c) => <th key={c} className="text-[11px] font-semibold text-slate-400 px-1">{c === '-' ? 'X 없음' : `X : ${c}`}</th>)}</tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row}>
              <th className="text-[11px] font-semibold text-slate-400 pr-1 text-right whitespace-nowrap">{row === '-' ? 'Y 없음' : `Y : ${row}`}</th>
              {cols.map((col) => {
                const here = at(row, col);
                if (!here.length) return <td key={col}><div className="w-[104px] h-[58px] rounded-md border border-dashed border-slate-200 bg-slate-50/50" /></td>;
                return (
                  <td key={col} className="align-top">
                    <div className="flex flex-col gap-1">
                      {here.map((r) => {
                        const on = shownIds.has(r.id);
                        const total = r.total_u_space || 42, used = usedU(r);
                        return (
                          <button key={r.id} onClick={() => onToggle(r)} onDoubleClick={() => onEdit?.(r)} data-place-rack={r.name}
                            title={`${r.name} · ${rackPlace(r) || '위치 미입력'}${r.location ? ` · ${r.location}` : ''}\n${used}/${total}U · ${(r.servers || []).length}대\n누르면 현황판에 ${on ? '숨기기' : '보이기'} · 두 번 누르면 수정`}
                            className={`w-[104px] h-[58px] rounded-md border-2 px-1.5 py-1 text-left transition ${here.length > 1 ? 'ring-2 ring-amber-400' : ''} ${on ? 'bg-blue-50 border-blue-500 text-blue-900' : 'bg-white border-slate-300 text-slate-500 hover:border-blue-400'}`}>
                            <div className="text-[11.5px] font-bold truncate">{r.name}</div>
                            <div className="mt-1 h-1.5 rounded-full bg-slate-200">
                              <div className={`h-full rounded-full ${used / total > 0.85 ? 'bg-rose-500' : 'bg-emerald-500'}`} style={{ width: `${Math.min(100, (used / total) * 100)}%` }} />
                            </div>
                            <div className={`text-[10px] mt-0.5 ${on ? 'text-blue-700' : 'text-slate-400'}`}>{used}/{total}U · {(r.servers || []).length}대</div>
                          </button>
                        );
                      })}
                    </div>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function RackFloorMap({ buildings, shownIds, onToggle, onEdit }) {
  if (!buildings.length) {
    return <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-600">왼쪽에서 건물을 고르거나 랙을 체크하면 그 건물의 위치 배치도가 나옵니다.</div>;
  }
  return (
    <div className="flex flex-col gap-4">
      {buildings.map(({ b, c }) => {
        const racks = b.racks || [];
        const placed = racks.filter((r) => r.x || r.y);
        const unplaced = racks.filter((r) => !placed.includes(r));
        const floors = [...new Set(placed.map((r) => r.floor || ''))].sort(natCmp);
        return (
          <section key={b.id} className="bg-white rounded-xl border border-slate-200 p-4" aria-label={`${b.name} 위치 배치도`}>
            <div className="flex items-center gap-1.5 text-[13px] mb-3">
              <MapPin size={15} className="text-rose-500" />
              <span className="font-semibold text-slate-500">{c.name}</span><span className="text-slate-300">›</span><b className="text-slate-800">{b.name}</b>
              <span className="text-slate-400 ml-1">랙 {racks.length}개 · 좌표 입력 {placed.length}개</span>
            </div>
            {floors.map((fl) => {
              const onFloor = placed.filter((r) => (r.floor || '') === fl);
              const rooms = [...new Set(onFloor.map((r) => r.room || ''))].sort(natCmp);
              return (
                <div key={fl || 'none'} className="mb-3 last:mb-0">
                  <div className="text-sm font-bold text-slate-700 mb-1.5"><span className="inline-block px-2 py-0.5 rounded bg-slate-800 text-white text-xs mr-1.5">{fl || '층 구분 없음'}</span></div>
                  <div className="flex flex-wrap gap-3">
                    {rooms.map((rm) => (
                      <div key={rm || 'none'} className="rounded-lg border border-slate-200 bg-slate-50/70 p-2">
                        <div className="text-xs font-bold text-slate-600 mb-1 px-1">{rm || (rooms.length > 1 ? '실·구역 없음' : '좌표')}</div>
                        <RoomGrid racks={onFloor.filter((r) => (r.room || '') === rm)} shownIds={shownIds} onToggle={onToggle} onEdit={onEdit} />
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
            {unplaced.length > 0 && (
              <div className="mt-3 pt-3 border-t border-slate-100">
                <div className="text-xs text-slate-500 mb-1.5">좌표 미입력 {unplaced.length}개 — 두 번 눌러 X·Y 를 넣으세요</div>
                <div className="flex flex-wrap gap-1.5">
                  {unplaced.map((r) => (
                    <button key={r.id} onClick={() => onToggle(r)} onDoubleClick={() => onEdit?.(r)} title="누르면 현황판에 보이기/숨기기 · 두 번 누르면 수정"
                      className={`px-2.5 py-1 rounded-md border text-xs ${shownIds.has(r.id) ? 'bg-blue-50 text-blue-900 border-blue-500' : 'bg-white border-dashed border-slate-300 text-slate-600 hover:border-blue-400'}`}>{r.name}</button>
                  ))}
                </div>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
