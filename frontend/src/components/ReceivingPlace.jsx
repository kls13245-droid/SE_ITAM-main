import { useState } from 'react';
import { LayoutGrid, Loader2, CheckCircle2, Server, HardDrive, Network, PackagePlus } from 'lucide-react';
import { apiJson } from '../api/client';
import PlaceModal from './PlaceModal';

/*
 * 납품 › ④ 사이트 현황 랙 배치 (2026-12-28 강민수)
 *  발주·납품 비교를 확정해 생긴 입고 장비를 사이트 현황 랙에 바로 넣는다. 랙에 배치 창(PlaceModal)을 같이 씀.
 *  서버·스토리지는 H/W 현황에도 생기고, 스위치는 랙에만. 사내 입고 랙에 있던 장비는 사내 입고에서 '넘긴 장비'로 남는다.
 */
const UNIT_TYPES = [['server', '서버', Server], ['storage', '스토리지', HardDrive], ['switch', '스위치', Network]];
const KIND = { server: ['서버', Server], storage: ['스토리지', HardDrive], switch: ['스위치', Network] };

export default function ReceivingPlace({ project, onPlaced, showToast }) {
  const units = (project.units || []).filter((u) => u.placeable);
  const [site, setSite] = useState(null);
  const [opening, setOpening] = useState(false);
  const waiting = units.filter((u) => !u.placed_at);
  const placed = units.filter((u) => u.placed_at);
  // 배치 창에 넘길 모양 (H/W 현황 장비와 같은 칸 이름)
  const assets = waiting.map((u) => ({
    id: u.id, hostname: u.name, hw_type: u.kind, model_name: u.model, size_u_guess: u.size_u_guess,
    site_group: u.in_intake_rack ? `사내 입고 랙 ${u.in_intake_rack}` : '셋업 대기', complex: '',
  }));

  if (!units.length) return null;
  const open = () => {
    setOpening(true);
    apiJson('/api/site-data/').then(setSite).catch((e) => showToast(e.message, 'error')).finally(() => setOpening(false));
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4" aria-label="사이트 현황 랙 배치">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold text-slate-500">④ 납품 완료 장비</div>
          <h3 className="font-bold text-slate-800">사이트 현황 랙 배치</h3>
          <p className="text-sm text-slate-600 mt-1">
            입고 장비 {units.length}대 · <b className="text-emerald-700">배치 {placed.length}</b> · <b className={waiting.length ? 'text-violet-700' : 'text-slate-500'}>남은 {waiting.length}</b>
          </p>
          <p className="text-xs text-slate-500 mt-0.5">서버·스토리지는 H/W 현황에도 함께 생기고, 스위치는 랙에만 들어갑니다. 호스트명이 없으면 「모델 #순번」으로 넣습니다.</p>
        </div>
        <button onClick={open} disabled={!waiting.length || opening}
          className="px-3 py-2 flex items-center gap-1.5 bg-violet-600 text-white hover:bg-violet-700 disabled:bg-slate-300 rounded-lg text-xs font-bold shrink-0">
          {opening ? <Loader2 size={14} className="animate-spin" /> : <LayoutGrid size={14} />} 랙에 배치{waiting.length ? ` (${waiting.length}대)` : ''}
        </button>
      </div>
      <div className="mt-3 max-h-64 overflow-y-auto border border-slate-100 rounded-lg">
        <table className="w-full text-xs">
          <thead className="bg-slate-50 text-slate-500 sticky top-0">
            <tr><th className="text-left px-2 py-1.5">종류</th><th className="text-left px-2 py-1.5">호스트명</th><th className="text-left px-2 py-1.5">모델</th>
              <th className="text-left px-2 py-1.5">S/N</th><th className="text-left px-2 py-1.5">위치</th></tr>
          </thead>
          <tbody>
            {units.map((u) => {
              const [label, Icon] = KIND[u.kind] || KIND.server;
              return (
                <tr key={u.id} className="border-t border-slate-100">
                  <td className="px-2 py-1 whitespace-nowrap text-slate-600"><Icon size={12} className="inline mr-1 -mt-0.5" />{label}</td>
                  <td className="px-2 py-1 font-mono">{u.hostname || <span className="text-slate-400">{u.name}</span>}</td>
                  <td className="px-2 py-1">{u.model}</td>
                  <td className="px-2 py-1 font-mono text-slate-500">{u.serial_number || '-'}</td>
                  <td className="px-2 py-1">
                    {u.placed_at ? <span className="text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 size={12} />{u.placed_at}</span>
                      : u.in_intake_rack ? <span className="text-teal-700 inline-flex items-center gap-1"><PackagePlus size={12} />사내 입고 랙 {u.in_intake_rack}</span>
                        : <span className="text-slate-400">배치 전</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {site && (
        <PlaceModal assets={assets} hwType={assets.some((a) => a.hw_type === 'server') ? 'server' : assets[0]?.hw_type || 'server'} siteData={site} showToast={showToast}
          endpoint={`/api/receiving/projects/${encodeURIComponent(project.project_code)}/place/`}
          title={`${project.project_code} 납품 장비 랙에 배치`} types={UNIT_TYPES}
          onClose={() => setSite(null)}
          onDone={() => { setSite(null); onPlaced?.(); }} />
      )}
    </section>
  );
}
