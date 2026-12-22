import { Fragment, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ChevronDown, ChevronRight, CloudDownload, FileSpreadsheet, Loader2, Search } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, fmtDateTime, input } from './masterUi';
import PjtImport from './PjtImport';

/*
 * 미래로 제품 (기준정보 탭, 2026-12-22)
 *  - 원본은 monday '제품 버전' 보드. 가져와서 보여 주기만 한다 (PJT 코드 탭과 같은 방식: monday 가져오기 / 엑셀로 넣기, 관리자만).
 *  - 제품 한 줄에 버전을 모두 보여 주고, 줄을 누르면 버전별 상태·BASE 버전·설명·PJT 코드 수가 펼쳐진다.
 *  - PJT 코드에는 있는데 보드에 없는 버전은 'PJT 코드에만 있음'으로 함께 보여 준다 (서버가 계산, 저장하지 않음).
 */
const th = 'px-3 py-2 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
const td = 'px-3 py-2 text-sm text-slate-700';
const select = 'border border-slate-200 rounded-lg px-3 py-2 text-sm bg-white';
const PJT_ONLY = 'PJT 코드에만 있음';
const NO_STATUS = '상태 없음';
const CHIP = {
  진행: 'bg-blue-50 text-blue-700 border-blue-200',
  완료: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  종료: 'bg-slate-100 text-slate-500 border-slate-200',
  [NO_STATUS]: 'bg-white text-slate-700 border-slate-300',
  [PJT_ONLY]: 'bg-amber-50 text-amber-700 border-amber-300 border-dashed',
};
const stateOf = (v) => (v.source === 'pjt' ? PJT_ONLY : (v.status || NO_STATUS));
const chip = (state) => `inline-block px-1.5 py-0.5 rounded border text-xs whitespace-nowrap ${CHIP[state] || CHIP[NO_STATUS]}`;
const uniq = (list) => [...new Set(list.filter(Boolean))];

// 제품 약어가 같은 버전끼리 묶는다. 제품명은 버전마다 조금씩 다를 수 있어 가장 많이 쓴 것을 보여 준다
function groupProducts(versions) {
  const map = new Map();
  versions.forEach(v => { if (!map.has(v.product)) map.set(v.product, []); map.get(v.product).push(v); });
  return [...map.entries()].map(([product, list]) => {
    const count = {};
    list.forEach(v => { if (v.name) count[v.name] = (count[v.name] || 0) + 1; });
    const name = Object.entries(count).sort((a, b) => b[1] - a[1])[0]?.[0] || '';
    return { product, list, name, families: uniq(list.map(v => v.family)), pjtCount: list.reduce((n, v) => n + v.pjt_count, 0) };
  });
}

export default function MireroProducts({ showToast, initialQ = '' }) {
  const [data, setData] = useState(null);
  const [q, setQ] = useState(initialQ);
  const [family, setFamily] = useState('');
  const [state, setState] = useState('');
  const [onlyUsed, setOnlyUsed] = useState(false);
  const [showGone, setShowGone] = useState(false);
  const [open, setOpen] = useState({});
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState(false);

  const load = (gone = showGone) => apiJson(`/api/core/products/?active=${gone ? 0 : 1}`).then(setData)
    .catch(err => showToast(err.message, 'error'));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const sync = () => {
    setBusy(true);
    apiJson('/api/core/pjt-codes/sync/', jsonBody('POST', {}))
      .then(({ sync: s }) => {
        const r = s.prod;
        showToast(r?.ok ? `제품 버전 ${r.total}건을 가져왔습니다. (추가 ${r.created} · 바뀜 ${r.updated} · 사라짐 ${r.deactivated}) PJT·고객사 코드도 함께 가져왔습니다.`
          : `제품 버전 가져오기 실패: ${r?.message}`, r?.ok ? undefined : 'error');
        return load();
      })
      .catch(err => { showToast(err.message, 'error'); load(); })
      .finally(() => setBusy(false));
  };

  const versions = useMemo(() => data?.products || [], [data]);
  const families = useMemo(() => uniq(versions.flatMap(v => v.family.split(',').map(f => f.trim()))).sort(), [versions]);
  const states = useMemo(() => uniq(versions.map(stateOf)), [versions]);
  const products = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return groupProducts(versions.filter(v => (!family || v.family.split(',').map(f => f.trim()).includes(family))
      && (!state || stateOf(v) === state) && (!onlyUsed || v.pjt_count > 0)
      && words.every(w => `${v.code} ${v.name} ${v.family} ${v.base_version} ${v.description}`.toLowerCase().includes(w))));
  }, [versions, q, family, state, onlyUsed]);

  if (!data) return <div className="flex items-center text-slate-500 text-sm"><Loader2 className="animate-spin mr-2" size={16} /> 불러오는 중...</div>;
  const inBoard = versions.filter(v => v.source === 'monday');
  const pjtOnly = versions.length - inBoard.length;
  const shown = products.reduce((n, p) => n + p.list.length, 0);
  const last = data.last_sync;

  return (
    <div className="flex flex-col min-w-0 gap-4">
      <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap items-center gap-4 justify-between">
        <div className="text-sm text-slate-600 space-y-1">
          <div>
            원본: monday <a className="text-blue-600 hover:underline" target="_blank" rel="noreferrer"
              href={`https://mirero-company.monday.com/boards/${data.board_id}`}>제품 버전</a> 보드 ·
            {' '}제품 <b className="text-slate-800">{new Set(inBoard.map(v => v.product)).size}</b>개 ·
            {' '}버전 <b className="text-slate-800">{inBoard.length}</b>개
            {pjtOnly > 0 && <button className="ml-2 text-amber-700 hover:underline" onClick={() => setState(PJT_ONLY)}>보드에 없고 PJT 코드에만 있는 버전 {pjtOnly}개</button>}
          </div>
          <div className="text-xs text-slate-500">
            {data.last_ok_sync ? <>마지막으로 가져온 시각 {fmtDateTime(data.last_ok_sync.started_at)} ({data.last_ok_sync.started_by || '-'})</> : '아직 제품 버전을 가져온 적이 없습니다.'}
          </div>
          {last && !last.ok && (
            <div className="text-xs text-red-600 flex items-start gap-1"><AlertTriangle size={14} className="mt-0.5 shrink-0" />
              {fmtDateTime(last.started_at)} 제품 버전 가져오기 실패: {last.message}</div>
          )}
        </div>
        {data.can_sync ? (
          <div className="flex flex-col items-end gap-1">
            <div className="flex gap-2">
              <button className={btnGhost} onClick={() => setImporting(true)} disabled={busy}><FileSpreadsheet size={16} /> 엑셀로 넣기</button>
              <button className={btnPrimary} onClick={sync} disabled={busy || !data.configured}
                title={data.configured ? 'PJT 코드·고객사 코드도 함께 가져옵니다' : '서버에 monday 토큰이 없어 쓸 수 없습니다. 엑셀로 넣기를 쓰세요.'}>
                {busy ? <Loader2 size={16} className="animate-spin" /> : <CloudDownload size={16} />} monday에서 가져오기
              </button>
            </div>
            {!data.configured && <span className="text-xs text-amber-700">서버에 monday 토큰이 없어 &apos;엑셀로 넣기&apos;만 쓸 수 있습니다.</span>}
          </div>
        ) : <span className="text-xs text-slate-400">monday에서 가져오기·엑셀로 넣기는 관리자만 할 수 있습니다.</span>}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-72">
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
          <input className={`${input} pl-9`} placeholder="제품·버전·제품명·설명 검색" value={q} onChange={e => setQ(e.target.value)} />
        </div>
        <select aria-label="제품군" className={select} value={family} onChange={e => setFamily(e.target.value)}>
          <option value="">제품군: 전체</option>
          {families.map(f => <option key={f}>{f}</option>)}
        </select>
        <select aria-label="상태" className={select} value={state} onChange={e => setState(e.target.value)}>
          <option value="">상태: 전체</option>
          {Object.keys(CHIP).filter(s => states.includes(s) || s === state).map(s => <option key={s}>{s}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-sm text-slate-600"><input type="checkbox" checked={onlyUsed} onChange={e => setOnlyUsed(e.target.checked)} /> PJT 코드가 있는 버전만</label>
        <label className="flex items-center gap-1.5 text-sm text-slate-600"><input type="checkbox" checked={showGone}
          onChange={e => { setShowGone(e.target.checked); load(e.target.checked); }} /> monday에서 사라진 버전도</label>
        <span className="text-xs text-slate-400 ml-auto">제품 {products.length}개 · 버전 {shown}개</span>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        <table className="min-w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr><th className={th}>제품</th><th className={th}>제품명</th><th className={th}>제품군</th><th className={`${th} w-1/2`}>버전</th><th className={th}>PJT 코드 수</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {products.map(p => (
              <Fragment key={p.product}>
                <tr className="hover:bg-slate-50 cursor-pointer" onClick={() => setOpen(o => ({ ...o, [p.product]: !o[p.product] }))}>
                  <td className={`${td} whitespace-nowrap`}>
                    <button className="flex items-center gap-1 font-mono font-semibold text-slate-800" aria-expanded={!!open[p.product]}>
                      {open[p.product] ? <ChevronDown size={14} className="text-slate-400" /> : <ChevronRight size={14} className="text-slate-400" />}{p.product}
                    </button>
                  </td>
                  <td className={td}>{p.name || <span className="text-slate-300">-</span>}</td>
                  <td className={`${td} whitespace-nowrap`}>{p.families.join(', ') || <span className="text-slate-300">-</span>}</td>
                  <td className={td}>
                    <div className="flex flex-wrap gap-1">
                      {p.list.map(v => (
                        <span key={v.id} title={`${v.code} · ${stateOf(v)}`} className={`${chip(stateOf(v))} font-mono ${v.is_active ? '' : 'line-through opacity-60'}`}>{v.version || '버전 없음'}</span>
                      ))}
                    </div>
                  </td>
                  <td className={td}>{p.pjtCount || ''}</td>
                </tr>
                {open[p.product] && (
                  <tr>
                    <td colSpan={5} className="bg-slate-50 px-8 py-3">
                      <table className="min-w-full bg-white border border-slate-200 rounded-lg">
                        <thead><tr><th className={th}>제품+버전</th><th className={th}>상태</th><th className={th}>BASE 버전</th><th className={th}>제품명</th>
                          <th className={th}>설명</th><th className={th}>PJT 코드 수</th><th className={th}>확인할 점</th></tr></thead>
                        <tbody className="divide-y divide-slate-100">
                          {p.list.map(v => (
                            <tr key={v.id} className={v.is_active ? '' : 'text-slate-400'}>
                              <td className={`${td} font-mono whitespace-nowrap`}>{v.code}</td>
                              <td className={td}><span className={chip(stateOf(v))}>{stateOf(v)}</span></td>
                              <td className={`${td} font-mono whitespace-nowrap`}>{v.base_version}</td>
                              <td className={td}>{v.name}</td>
                              <td className={`${td} whitespace-pre-line`}>{v.description}</td>
                              <td className={td}>{v.pjt_count || ''}</td>
                              <td className={`${td} text-amber-700`}>{[...(v.is_active ? [] : ['monday에서 사라짐']), ...v.issues].join(', ')}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
            {!products.length && (
              <tr><td colSpan={5} className="px-3 py-8 text-center text-sm text-slate-400">
                {versions.length ? '조건에 맞는 제품이 없습니다.' : "제품이 없습니다. 관리자가 '엑셀로 넣기'로 monday 제품 버전 보드를 올려 주세요."}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">버전 색:
        {Object.keys(CHIP).map(s => <span key={s} className={chip(s)}>{s}</span>)}</div>
      {importing && <PjtImport initialKind="prod" showToast={showToast} onClose={() => setImporting(false)} onApplied={() => load()} />}
    </div>
  );
}
