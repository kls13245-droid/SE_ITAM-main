import { useEffect, useMemo, useState } from 'react';
import { X, ClipboardCheck, Loader2, Search, Check, Plus } from 'lucide-react';
import { FIELD_STATUSES, HEALTH_VALUES, IPMI_STATUSES, PARTS, PM_STATUSES } from './fieldAssetConstants';

/*
 * 서버 여러 대 한꺼번에 바꾸기
 *  (2026-12-29 박정식) mode 'info' = H/W 현황의 정보 바꾸기, 'pm' = PM 현황의 PM 등록 (점검 기록 + 장비별 상태만)
 *  - PM 점검 기록: 고른 서버 모두에 같은 점검일·결과·작업자·내용으로 기록을 넣는다.
 *    부품 상태는 고른 부품만 바꾸고, '그대로'인 부품은 서버마다 지금 값을 유지한다.
 *  - 장비별 상태 (2026-12-17 강민수): 고른 장비마다 상태가 다를 수 있어 상태·IPMI·부품 상태는 한 줄씩 고친다.
 *    맨 윗줄 「전체」에서 고르면 모든 줄에 같은 값이 들어가고, 그 뒤 줄마다 따로 바꿀 수 있다. 바꾼 칸만 보낸다.
 *    부품이 Fault·미사용이 되거나 상태가 문제 상태가 되면 장애·유지보수 보고에 자동 등록된다 (서버 incidents/sync.py).
 *  - 정보 변경: 체크한 항목만 고른 서버 모두 같은 값으로 바꾼다.
 */

const inputCls = 'w-full border border-slate-300 rounded-lg px-2.5 py-2 text-sm outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100 disabled:text-slate-400';
const labelCls = 'block text-xs font-bold text-slate-600 mb-1';
const cellCls = 'w-full border border-slate-200 rounded px-1 py-1 text-xs bg-white outline-none focus:ring-2 focus:ring-blue-500';
const partCls = 'appearance-none text-center cursor-pointer';
const PART_KEYS = Object.fromEntries(PARTS.map(([k]) => [k, true]));
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const currentUser = () => { try { return localStorage.getItem('itam_user') || ''; } catch { return ''; } };

// 한꺼번에 바꿀 수 있는 항목 (백엔드 BULK_FIELDS와 맞춤)
const FIELDS = [
  ['hw_type', '종류 (서버/스토리지)', 'select', ['서버', '스토리지']],
  ['warranty_end', '워런티 종료', 'date'],
  ['site_group', '현장', 'pick'],
  ['complex', '단지', 'pick'],
  ['product', '제품', 'pick'],
  ['model_name', 'Model', 'pick'],
  ['note', '비고 (덮어씀)', 'textarea'],
];

// 지금 데이터에 있는 값 목록에서 스크롤해 고르기 (2026-12-16 강민수): 찾기 칸 + 값(대수) 목록, 목록에 없으면 「＋ 새 값」
function PickList({ label, values, value, onPick, disabled }) {
  const [q, setQ] = useState('');
  const t = q.trim().toLowerCase();
  const shown = t ? values.filter(([v]) => v.toLowerCase().includes(t)) : values;
  const exact = values.some(([v]) => v.toLowerCase() === t);
  const row = (v, n, extra) => {
    const on = !disabled && value === v;
    return (
      <li key={extra || v}>
        <button type="button" role="option" aria-selected={on} onClick={() => onPick(v)}
          className={`w-full flex items-center gap-2 px-2.5 py-1.5 text-left text-sm ${on ? 'bg-blue-600 text-white' : 'hover:bg-blue-50 text-slate-700'}`}>
          <span className="w-3.5 shrink-0">{on && <Check size={14} />}</span>
          <span className={`truncate ${extra === 'empty' ? 'italic text-slate-400' : ''} ${on && extra === 'empty' ? 'text-white' : ''}`}>{extra === 'empty' ? '(비움)' : v}</span>
          {n != null && <span className={`ml-auto text-xs shrink-0 ${on ? 'text-blue-100' : 'text-slate-400'}`}>{n}대</span>}
        </button>
      </li>
    );
  };
  return (
    <div className={`rounded-lg border ${disabled ? 'border-slate-200 bg-slate-50' : 'border-blue-300 bg-white'}`}>
      <div className="flex items-center gap-1.5 px-2.5 border-b border-slate-200">
        <Search size={13} className="text-slate-400 shrink-0" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={`${label} 찾기 · 없으면 새로 입력`} aria-label={`${label} 찾기`}
          className="flex-1 min-w-0 py-1.5 text-sm outline-none bg-transparent" />
        {!disabled && value && <span className="text-xs text-blue-700 font-semibold truncate max-w-[45%]" title={value}>→ {value}</span>}
      </div>
      <ul role="listbox" aria-label={`${label} 값`} className="max-h-40 overflow-y-auto py-1">
        {t && !exact && (
          <li>
            <button type="button" onClick={() => onPick(q.trim())} className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left text-sm text-blue-700 hover:bg-blue-50">
              <Plus size={14} className="shrink-0" /> 새 값으로: <b className="truncate">{q.trim()}</b>
            </button>
          </li>
        )}
        {shown.map(([v, n]) => row(v, n))}
        {!shown.length && !t && <li className="px-2.5 py-1.5 text-xs text-slate-400">값이 없습니다</li>}
        {!t && row('', null, 'empty')}
      </ul>
    </div>
  );
}

const PROBLEM = ['Parts 교체 필요', '확인 필요', '사용불가'];
const BAD = ['Fault', 'Disable'];
const hTone = { '정상': 'text-emerald-700', Fault: 'bg-red-50 text-red-700 font-bold', Disable: 'text-slate-500', '': 'text-slate-300' };
const IP_COLS = [['ipmi_ip', 'IPMI IP'], ['public_ip', 'Public IP'], ['private_ip', 'Private IP']];   // 2026-12-24 강민수
const rowOf = (a) => ({ hostname: a.hostname || '', ipmi_ip: a.ipmi_ip || '', public_ip: a.public_ip || '', private_ip: a.private_ip || '', status: a.status || '', ipmi_status: a.ipmi_status || '', health: Object.fromEntries(PARTS.map(([k]) => [k, (a.health || {})[k] || ''])) });

// 줄마다 장애·유지보수 보고에 어떻게 반영될지 (서버 incidents/sync.asset_changed 와 같은 규칙)
function syncHint(a, r, pmResult = '') {
  const before = rowOf(a);
  const newBad = PARTS.filter(([k]) => BAD.includes(r.health[k]) && !BAD.includes(before.health[k]));
  const problem = PROBLEM.includes(r.status) && !PROBLEM.includes(before.status);
  const open = a.open_incidents || [];
  if (newBad.length || problem) return open.length ? { cls: 'text-amber-700', text: `기록 추가 #${open[0].id}` } : { cls: 'text-red-700', text: '장애 새로 등록' };
  if (pmResult === '확인 필요') return open.length ? { cls: 'text-amber-700', text: `기록 추가 #${open[0].id}` } : { cls: 'text-red-700', text: '장애 새로 등록' };
  const ok = r.status === '가동' && !PARTS.some(([k]) => BAD.includes(r.health[k]));
  const wasBad = before.status !== '가동' || PARTS.some(([k]) => BAD.includes(before.health[k]));
  if (ok && wasBad && open.length) return { cls: 'text-emerald-700', text: '자동 등록 건 완료' };
  return open.length ? { cls: 'text-slate-400', text: `진행 중 #${open[0].id}` } : null;
}

const countValues = (list, key) => {
  const m = new Map();
  for (const a of list) { const v = (a[key] || '').trim(); if (v) m.set(v, (m.get(v) || 0) + 1); }
  return [...m.entries()].sort((x, y) => x[0].localeCompare(y[0], 'ko', { numeric: true }));
};

export default function FieldAssetBulk({ assets, pool = [], mode = 'info', onCancel, onSave }) {
  const doPm = mode === 'pm';
  // 고를 값: 지금 H/W 현황에 있는 값 (현장·단지·제품은 서버·스토리지 전체, Model 은 고른 장비와 같은 종류만)
  const pickValues = useMemo(() => {
    const types = new Set(assets.map(a => (a.hw_type === 'storage' ? 'storage' : 'server')));
    const sameType = pool.filter(a => types.has(a.hw_type === 'storage' ? 'storage' : 'server'));
    return { site_group: countValues(pool, 'site_group'), complex: countValues(pool, 'complex'),
      product: countValues(pool, 'product'), model_name: countValues(sameType, 'model_name') };
  }, [assets, pool]);
  const [pm, setPm] = useState({ pm_date: today(), pm_status: '완료', worker: currentUser(), note: '' });
  const [on, setOn] = useState({}); // 바꿀 항목 체크
  const [fields, setFields] = useState({ hw_type: '스토리지' });
  const [rows, setRows] = useState(() => Object.fromEntries(assets.map(a => [a.id, rowOf(a)])));  // 장비별 상태
  const [saving, setSaving] = useState(false);
  const ipCols = doPm ? [] : IP_COLS;   // PM 등록 때는 이름·IP 를 고치지 않음

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCancel(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const setCell = (id, k, v) => setRows(rs => ({ ...rs, [id]: k in PART_KEYS ? { ...rs[id], health: { ...rs[id].health, [k]: v } } : { ...rs[id], [k]: v } }));
  const setAll = (k, v) => { if (v === '') return; setRows(rs => Object.fromEntries(Object.entries(rs).map(([id, r]) => [id, k in PART_KEYS ? { ...r, health: { ...r.health, [k]: v } } : { ...r, [k]: v }]))); };
  const resetRows = () => setRows(Object.fromEntries(assets.map(a => [a.id, rowOf(a)])));
  // 바뀐 칸만 보냄
  const perAsset = useMemo(() => {
    const out = {};
    for (const a of assets) {
      const r = rows[a.id], b = rowOf(a), d = {};
      if (r.hostname.trim() !== b.hostname) d.hostname = r.hostname.trim();
      for (const [k] of IP_COLS) if (r[k].trim() !== b[k]) d[k] = r[k].trim();
      if (r.status !== b.status) d.status = r.status;
      if (r.ipmi_status !== b.ipmi_status) d.ipmi_status = r.ipmi_status;
      const h = Object.fromEntries(PARTS.filter(([k]) => r.health[k] !== b.health[k] && r.health[k]).map(([k]) => [k, r.health[k]]));
      if (Object.keys(h).length) d.health = h;
      if (Object.keys(d).length) out[a.id] = d;
    }
    return out;
  }, [assets, rows]);
  const changedRows = Object.keys(perAsset).length;
  // 호스트명 확인: 비었거나, 이번에 두 대에 같은 이름이거나, 다른 장비가 이미 쓰는 이름 (2026-12-24 강민수)
  const nameIssue = useMemo(() => {
    const mine = new Set(assets.map(a => a.id));
    const others = new Set(pool.filter(p => !mine.has(p.id)).map(p => (p.hostname || '').trim().toUpperCase()).filter(Boolean));
    const count = new Map();
    for (const a of assets) { const n = rows[a.id].hostname.trim().toUpperCase(); if (n) count.set(n, (count.get(n) || 0) + 1); }
    return Object.fromEntries(assets.map(a => {
      const raw = rows[a.id].hostname.trim(), n = raw.toUpperCase();
      if (!raw) return [a.id, { block: true, text: '호스트명을 비워 둘 수 없습니다' }];
      if (count.get(n) > 1) return [a.id, { block: true, text: '이번에 다른 장비에도 같은 이름을 넣었습니다' }];
      if (raw !== (a.hostname || '') && others.has(n)) return [a.id, { block: false, text: '다른 장비가 이미 쓰는 이름입니다' }];
      return [a.id, null];
    }));
  }, [assets, pool, rows]);
  const nameBlocked = Object.values(nameIssue).some(x => x?.block);
  const renamed = Object.values(perAsset).filter(d => 'hostname' in d).length;
  const hints = assets.map(a => syncHint(a, rows[a.id], doPm ? pm.pm_status : ''));
  const willCreate = hints.filter(h => h?.text === '장애 새로 등록').length;
  const willLog = hints.filter(h => h?.text.startsWith('기록 추가')).length;
  const willClose = hints.filter(h => h?.text === '자동 등록 건 완료').length;
  const chosenFields = Object.fromEntries(FIELDS.filter(([k]) => on[k]).map(([k]) => [k, fields[k] ?? '']));
  const nothing = !doPm && Object.keys(chosenFields).length === 0 && changedRows === 0;

  const summary = [
    doPm && `PM 기록 ${pm.pm_date} ${pm.pm_status}`,
    renamed > 0 && `호스트명 변경 ${renamed}대`,
    changedRows > 0 && `장비별 값 ${changedRows}대`,
    willCreate > 0 && `장애 자동 등록 ${willCreate}건`,
    willLog > 0 && `진행 중 건 기록 ${willLog}건`,
    willClose > 0 && `자동 완료 ${willClose}건`,
    ...FIELDS.filter(([k]) => on[k]).map(([k, label]) => `${label.replace(' (덮어씀)', '')} → ${fields[k] || '(비움)'}`),
  ].filter(Boolean);

  const submit = (e) => {
    e.preventDefault();
    if (nothing || nameBlocked) return;
    if (!window.confirm(`${assets.length}대에 아래 내용을 적용할까요?\n\n${summary.join('\n')}`)) return;
    setSaving(true);
    Promise.resolve(onSave({ ids: assets.map(a => a.id), fields: chosenFields, per_asset: perAsset, pm: doPm ? { ...pm, health: {} } : null }))
      .finally(() => setSaving(false));
  };

  return (
    <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center z-[70] p-4">
      <form onSubmit={submit} className="bg-white rounded-2xl shadow-2xl w-full max-w-7xl max-h-[94vh] flex flex-col">
        <div className="p-5 border-b border-slate-100 flex items-start justify-between">
          <div>
            <h3 className="text-lg font-bold text-slate-800 flex items-center"><ClipboardCheck size={18} className="mr-2 text-blue-600" /> {doPm ? `PM 등록 · ${assets.length}대` : `서버 ${assets.length}대 한꺼번에 바꾸기`}</h3>
            <p className="text-xs text-slate-500 mt-1 max-h-12 overflow-y-auto font-mono">{assets.map(a => a.hostname).join(', ')}</p>
          </div>
          <button type="button" onClick={onCancel} className="p-1 rounded hover:bg-slate-100"><X size={18} /></button>
        </div>

        <div className="p-5 overflow-y-auto space-y-5">
          {/* PM 점검 기록 */}
          {doPm && (
            <section className="border rounded-xl p-4 border-blue-200 bg-blue-50/40">
              <div className="font-bold text-sm text-slate-800 mb-3">점검 기록 <span className="font-normal text-xs text-slate-500">고른 장비 모두에 한 건씩 들어갑니다 · 장비마다 다른 상태는 아래 표에서</span></div>
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className={labelCls}>점검일 *</label>
                    <input type="date" required value={pm.pm_date} onChange={(e) => setPm({ ...pm, pm_date: e.target.value })} className={inputCls} />
                  </div>
                  <div>
                    <label className={labelCls}>결과</label>
                    <select value={pm.pm_status} onChange={(e) => setPm({ ...pm, pm_status: e.target.value })} className={inputCls}>
                      {PM_STATUSES.map(v => <option key={v}>{v}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className={labelCls}>작업자</label>
                    <input value={pm.worker} onChange={(e) => setPm({ ...pm, worker: e.target.value })} className={inputCls} />
                  </div>
                </div>
                <div>
                  <label className={labelCls}>작업 내용</label>
                  <textarea rows={2} value={pm.note} onChange={(e) => setPm({ ...pm, note: e.target.value })} className={inputCls}
                    placeholder="예: 정기 PM, 펌웨어 점검, 로그 확인" />
                </div>
              </div>
            </section>
          )}

          {/* 장비별 상태 (2026-12-17) */}
          <section className="border border-slate-200 rounded-xl p-4">
            <div className="flex items-center justify-between mb-1">
              <div className="font-bold text-sm text-slate-800">장비별 상태 <span className="font-normal text-xs text-slate-500">지금 값이 채워져 있습니다{doPm ? '' : ' · 호스트명·IP도 고칠 수 있음'} · 바꾼 칸만 저장</span></div>
              <button type="button" onClick={resetRows} disabled={!changedRows} className="text-[11px] font-bold text-slate-500 hover:bg-slate-100 px-1.5 py-0.5 rounded disabled:opacity-30">처음 값으로</button>
            </div>
            <p className="text-xs text-slate-400 mb-2">부품이 Fault·미사용이 되거나 상태가 확인 필요·Parts 교체 필요·사용불가가 되면 <b className="text-slate-500">장애·유지보수 보고</b>에 자동 등록됩니다.</p>
            <div className="max-h-72 overflow-auto border border-slate-200 rounded-lg">
              <table className="w-full text-xs" aria-label="장비별 상태">
                <thead className="bg-slate-50 text-slate-500 sticky top-0 z-10">
                  <tr>
                    <th className="text-left px-2 py-1.5">호스트명</th>
                    {ipCols.map(([k, l]) => <th key={k} className="px-1 py-1.5 min-w-[8.5rem]">{l}</th>)}
                    <th className="px-1 py-1.5 w-36">상태</th>
                    <th className="px-1 py-1.5 w-24">IPMI</th>
                    {PARTS.map(([k, l]) => <th key={k} className="px-0.5 py-1.5 w-[4.25rem]">{l}</th>)}
                    <th className="text-left px-2 py-1.5 w-32">장애·유지보수</th>
                  </tr>
                  <tr className="bg-blue-50/70 border-t border-slate-200">
                    <td className="px-2 py-1 font-bold text-blue-700">전체 적용</td>
                    {ipCols.map(([k]) => <td key={k} />)}
                    <td className="px-1 py-1"><select aria-label="전체 상태" value="" onChange={(e) => setAll('status', e.target.value)} className={cellCls}><option value="">—</option>{FIELD_STATUSES.map(v => <option key={v}>{v}</option>)}</select></td>
                    <td className="px-1 py-1"><select aria-label="전체 IPMI" value="" onChange={(e) => setAll('ipmi_status', e.target.value)} className={cellCls}><option value="">—</option>{IPMI_STATUSES.map(v => <option key={v}>{v}</option>)}</select></td>
                    {PARTS.map(([k, l]) => (
                      <td key={k} className="px-0.5 py-1"><select aria-label={`전체 ${l}`} value="" onChange={(e) => setAll(k, e.target.value)} className={`${cellCls} ${partCls}`}><option value="">—</option>{HEALTH_VALUES.map(v => <option key={v} value={v}>{v === 'Disable' ? '미사용' : v}</option>)}</select></td>
                    ))}
                    <td />
                  </tr>
                </thead>
                <tbody>
                  {assets.map((a, i) => {
                    const r = rows[a.id], b = rowOf(a), h = hints[i];
                    const ch = (k) => (k in PART_KEYS ? r.health[k] !== b.health[k] : r[k] !== b[k]) ? ' ring-2 ring-amber-400 bg-amber-50' : '';
                    return (
                      <tr key={a.id} className="border-t border-slate-100" data-host={a.hostname}>
                        <td className="px-1 py-1 min-w-[10rem]">
                          {doPm ? <span className="px-1 font-mono text-slate-700">{a.hostname}</span> : <input aria-label={`${a.hostname} 호스트명`} value={r.hostname} onChange={(e) => setCell(a.id, 'hostname', e.target.value)}
                            title={nameIssue[a.id]?.text || (r.hostname.trim() !== b.hostname ? `원래 이름: ${b.hostname}` : '')}
                            className={`${cellCls} font-mono text-slate-700${nameIssue[a.id]?.block ? ' ring-2 ring-red-400 bg-red-50' : nameIssue[a.id] ? ' ring-2 ring-orange-300 bg-orange-50' : r.hostname.trim() !== b.hostname ? ' ring-2 ring-amber-400 bg-amber-50' : ''}`} />}
                          {!doPm && nameIssue[a.id] && <div className={`text-[10.5px] mt-0.5 ${nameIssue[a.id].block ? 'text-red-600' : 'text-orange-600'}`}>{nameIssue[a.id].text}</div>}
                        </td>
                        {ipCols.map(([k, l]) => (
                          <td key={k} className="px-1 py-1"><input aria-label={`${a.hostname} ${l}`} value={r[k]} onChange={(e) => setCell(a.id, k, e.target.value)}
                            title={r[k].trim() !== b[k] ? `원래 값: ${b[k] || '(비어 있음)'}` : ''} placeholder="-"
                            className={`${cellCls} font-mono${r[k].trim() !== b[k] ? ' ring-2 ring-amber-400 bg-amber-50' : ''}`} /></td>
                        ))}
                        <td className="px-1 py-1"><select aria-label={`${a.hostname} 상태`} value={r.status} onChange={(e) => setCell(a.id, 'status', e.target.value)}
                          className={`${cellCls} ${PROBLEM.includes(r.status) ? 'text-red-700 font-bold' : ''}${ch('status')}`}><option value="">-</option>{FIELD_STATUSES.map(v => <option key={v}>{v}</option>)}</select></td>
                        <td className="px-1 py-1"><select aria-label={`${a.hostname} IPMI`} value={r.ipmi_status} onChange={(e) => setCell(a.id, 'ipmi_status', e.target.value)}
                          className={`${cellCls}${ch('ipmi_status')}`}><option value="">-</option>{IPMI_STATUSES.map(v => <option key={v}>{v}</option>)}</select></td>
                        {PARTS.map(([k, l]) => (
                          <td key={k} className="px-0.5 py-1"><select aria-label={`${a.hostname} ${l}`} value={r.health[k]} onChange={(e) => setCell(a.id, k, e.target.value)}
                            className={`${cellCls} ${partCls} ${hTone[r.health[k]] || ''}${ch(k)}`}>
                            {!b.health[k] && <option value="">-</option>}
                            {HEALTH_VALUES.map(v => <option key={v} value={v}>{v === 'Disable' ? '미사용' : v}</option>)}</select></td>
                        ))}
                        <td className={`px-2 py-1 whitespace-nowrap font-bold ${h?.cls || ''}`}>{h ? `↻ ${h.text}` : ''}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* 정보 변경 */}
          {!doPm && <section className="border border-slate-200 rounded-xl p-4">
            <div className="font-bold text-sm text-slate-800 mb-1">정보 변경 <span className="font-normal text-xs text-slate-500">체크한 항목만 고른 서버 모두 같은 값으로 바뀝니다</span></div>
            <p className="text-xs text-slate-400 mb-3">호스트명·IP는 위 장비별 표에서 줄마다, S/N은 한 대씩 고쳐 주세요.</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-2">
              {FIELDS.map(([k, label, type, opts]) => (
                <div key={k} className={type === 'textarea' ? 'md:col-span-2' : ''}>
                  <label className="flex items-center gap-1.5 text-xs font-bold text-slate-600 mb-1 cursor-pointer">
                    <input type="checkbox" checked={!!on[k]} onChange={(e) => setOn({ ...on, [k]: e.target.checked })} /> {label}
                  </label>
                  {type === 'select' ? (
                    <select disabled={!on[k]} value={fields[k] ?? ''} onChange={(e) => setFields({ ...fields, [k]: e.target.value })} className={inputCls}>
                      <option value="">(비움)</option>
                      {opts.map(v => <option key={v}>{v}</option>)}
                    </select>
                  ) : type === 'pick' ? (
                    <PickList label={label} values={pickValues[k] || []} value={fields[k] ?? ''} disabled={!on[k]}
                      onPick={(v) => { setFields({ ...fields, [k]: v }); setOn({ ...on, [k]: true }); }} />
                  ) : type === 'textarea' ? (
                    <textarea rows={2} disabled={!on[k]} value={fields[k] ?? ''} onChange={(e) => setFields({ ...fields, [k]: e.target.value })} className={inputCls} />
                  ) : (
                    <input type={type} disabled={!on[k]} value={fields[k] ?? ''} onChange={(e) => setFields({ ...fields, [k]: e.target.value })} className={inputCls} />
                  )}
                </div>
              ))}
            </div>
          </section>}
        </div>

        <div className="p-4 border-t border-slate-100 flex items-center justify-between gap-2">
          <span className="text-xs text-slate-500 truncate">{nothing ? '바꿀 내용을 고르세요' : summary.join(' · ')}</span>
          <div className="flex gap-2 shrink-0">
            <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm font-bold text-slate-600 hover:bg-slate-100">취소</button>
            <button type="submit" disabled={saving || nothing || nameBlocked} title={nameBlocked ? "빨간 호스트명 칸을 고쳐 주세요" : undefined} className="px-4 py-2 rounded-lg text-sm font-bold bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40 flex items-center gap-1.5">
              {saving && <Loader2 size={14} className="animate-spin" />} {assets.length}대에 적용
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
