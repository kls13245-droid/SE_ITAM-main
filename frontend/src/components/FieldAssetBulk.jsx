import { useEffect, useMemo, useState } from 'react';
import { X, ClipboardCheck, Loader2, Search, Check, Plus } from 'lucide-react';
import { FIELD_STATUSES, HEALTH_VALUES, IPMI_STATUSES, PARTS, PM_STATUSES } from './fieldAssetConstants';

/*
 * 서버 여러 대 한꺼번에 바꾸기 (PM 때 여러 대를 한 번에 점검한 경우)
 *  - PM 점검 기록: 고른 서버 모두에 같은 점검일·결과·작업자·내용으로 기록을 넣는다.
 *    부품 상태는 고른 부품만 바꾸고, '그대로'인 부품은 서버마다 지금 값을 유지한다.
 *  - 정보 변경: 체크한 항목만 고른 서버 모두 같은 값으로 바꾼다.
 */

const inputCls = 'w-full border border-slate-300 rounded-lg px-2.5 py-2 text-sm outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100 disabled:text-slate-400';
const labelCls = 'block text-xs font-bold text-slate-600 mb-1';
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const currentUser = () => { try { return localStorage.getItem('itam_user') || ''; } catch { return ''; } };
const tone = { '정상': 'bg-emerald-600 text-white', Fault: 'bg-red-600 text-white', Disable: 'bg-slate-500 text-white' };

// 한꺼번에 바꿀 수 있는 항목 (백엔드 BULK_FIELDS와 맞춤)
const FIELDS = [
  ['hw_type', '종류 (서버/스토리지)', 'select', ['서버', '스토리지']],
  ['status', '상태', 'select', FIELD_STATUSES],
  ['ipmi_status', 'IPMI 상태', 'select', IPMI_STATUSES],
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

const countValues = (list, key) => {
  const m = new Map();
  for (const a of list) { const v = (a[key] || '').trim(); if (v) m.set(v, (m.get(v) || 0) + 1); }
  return [...m.entries()].sort((x, y) => x[0].localeCompare(y[0], 'ko', { numeric: true }));
};

export default function FieldAssetBulk({ assets, pool = [], onCancel, onSave }) {
  // 고를 값: 지금 H/W 현황에 있는 값 (현장·단지·제품은 서버·스토리지 전체, Model 은 고른 장비와 같은 종류만)
  const pickValues = useMemo(() => {
    const types = new Set(assets.map(a => (a.hw_type === 'storage' ? 'storage' : 'server')));
    const sameType = pool.filter(a => types.has(a.hw_type === 'storage' ? 'storage' : 'server'));
    return { site_group: countValues(pool, 'site_group'), complex: countValues(pool, 'complex'),
      product: countValues(pool, 'product'), model_name: countValues(sameType, 'model_name') };
  }, [assets, pool]);
  const [doPm, setDoPm] = useState(true);
  const [pm, setPm] = useState({
    pm_date: today(), pm_status: '완료', worker: currentUser(), note: '',
    health: Object.fromEntries(PARTS.map(([k]) => [k, ''])), // '' = 그대로
  });
  const [on, setOn] = useState({}); // 바꿀 항목 체크
  const [fields, setFields] = useState({ status: '가동', ipmi_status: '접속 가능', hw_type: '스토리지' });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCancel(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const setHealth = (k, v) => setPm(p => ({ ...p, health: { ...p.health, [k]: p.health[k] === v ? '' : v } }));
  const allHealth = (v) => setPm(p => ({ ...p, health: Object.fromEntries(PARTS.map(([k]) => [k, v])) }));
  const chosenFields = Object.fromEntries(FIELDS.filter(([k]) => on[k]).map(([k]) => [k, fields[k] ?? '']));
  const nothing = !doPm && Object.keys(chosenFields).length === 0;

  const summary = [
    doPm && `PM 기록 ${pm.pm_date} ${pm.pm_status}`,
    ...FIELDS.filter(([k]) => on[k]).map(([k, label]) => `${label.replace(' (덮어씀)', '')} → ${fields[k] || '(비움)'}`),
  ].filter(Boolean);

  const submit = (e) => {
    e.preventDefault();
    if (nothing) return;
    if (!window.confirm(`서버 ${assets.length}대에 아래 내용을 적용할까요?\n\n${summary.join('\n')}`)) return;
    setSaving(true);
    Promise.resolve(onSave({ ids: assets.map(a => a.id), fields: chosenFields, pm: doPm ? pm : null }))
      .finally(() => setSaving(false));
  };

  return (
    <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center z-[70] p-4">
      <form onSubmit={submit} className="bg-white rounded-2xl shadow-2xl w-full max-w-3xl max-h-[92vh] flex flex-col">
        <div className="p-5 border-b border-slate-100 flex items-start justify-between">
          <div>
            <h3 className="text-lg font-bold text-slate-800 flex items-center"><ClipboardCheck size={18} className="mr-2 text-blue-600" /> 서버 {assets.length}대 한꺼번에 바꾸기</h3>
            <p className="text-xs text-slate-500 mt-1 max-h-12 overflow-y-auto font-mono">{assets.map(a => a.hostname).join(', ')}</p>
          </div>
          <button type="button" onClick={onCancel} className="p-1 rounded hover:bg-slate-100"><X size={18} /></button>
        </div>

        <div className="p-5 overflow-y-auto space-y-5">
          {/* PM 점검 기록 */}
          <section className={`border rounded-xl p-4 ${doPm ? 'border-blue-200 bg-blue-50/40' : 'border-slate-200'}`}>
            <label className="flex items-center gap-2 font-bold text-sm text-slate-800 mb-3 cursor-pointer">
              <input type="checkbox" checked={doPm} onChange={(e) => setDoPm(e.target.checked)} /> PM 점검 기록 추가
              <span className="font-normal text-xs text-slate-500">고른 서버 모두에 같은 점검 기록이 한 건씩 들어갑니다</span>
            </label>
            {doPm && (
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
                  <div className="flex items-center justify-between mb-1">
                    <label className={labelCls}>부품 상태 <span className="font-normal text-slate-400">(누르지 않은 부품은 서버마다 지금 값 그대로)</span></label>
                    <span className="flex gap-1">
                      <button type="button" onClick={() => allHealth('정상')} className="text-[11px] font-bold text-emerald-700 hover:bg-emerald-50 px-1.5 py-0.5 rounded">모두 정상</button>
                      <button type="button" onClick={() => allHealth('')} className="text-[11px] font-bold text-slate-500 hover:bg-slate-100 px-1.5 py-0.5 rounded">모두 그대로</button>
                    </span>
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-3 gap-1.5">
                    {PARTS.map(([k, label]) => (
                      <div key={k} className="flex items-center justify-between bg-white border border-slate-200 rounded-lg px-2 py-1">
                        <span className="text-[11px] font-bold text-slate-600 w-10">{label}</span>
                        <div className="flex gap-0.5">
                          {HEALTH_VALUES.map(v => (
                            <button type="button" key={v} onClick={() => setHealth(k, v)}
                              className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${pm.health[k] === v ? tone[v] : 'text-slate-400 hover:bg-slate-100'}`}>
                              {v === 'Disable' ? '미사용' : v}
                            </button>
                          ))}
                          {!pm.health[k] && <span className="text-[10px] text-slate-400 px-1 py-0.5">그대로</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <label className={labelCls}>작업 내용</label>
                  <textarea rows={2} value={pm.note} onChange={(e) => setPm({ ...pm, note: e.target.value })} className={inputCls}
                    placeholder="예: 정기 PM, 펌웨어 점검, 로그 확인" />
                </div>
              </div>
            )}
          </section>

          {/* 정보 변경 */}
          <section className="border border-slate-200 rounded-xl p-4">
            <div className="font-bold text-sm text-slate-800 mb-1">정보 변경 <span className="font-normal text-xs text-slate-500">체크한 항목만 고른 서버 모두 같은 값으로 바뀝니다</span></div>
            <p className="text-xs text-slate-400 mb-3">호스트명·S/N·IP처럼 서버마다 다른 값은 한 대씩 고쳐 주세요.</p>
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
          </section>
        </div>

        <div className="p-4 border-t border-slate-100 flex items-center justify-between gap-2">
          <span className="text-xs text-slate-500 truncate">{nothing ? '바꿀 내용을 고르세요' : summary.join(' · ')}</span>
          <div className="flex gap-2 shrink-0">
            <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm font-bold text-slate-600 hover:bg-slate-100">취소</button>
            <button type="submit" disabled={saving || nothing} className="px-4 py-2 rounded-lg text-sm font-bold bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40 flex items-center gap-1.5">
              {saving && <Loader2 size={14} className="animate-spin" />} {assets.length}대에 적용
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
