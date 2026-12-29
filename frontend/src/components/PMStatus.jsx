import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, CalendarClock, ChevronDown, ChevronUp, ClipboardCheck, Loader2, Search, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import FieldAssetBulk from './FieldAssetBulk';
import { PMRecordList } from './FieldAssetForm';
import { PARTS, PM_BASES, PM_CYCLES, syncText } from './fieldAssetConstants';
import MenuIcon from './MenuIcon';

/*
 * PM 현황 (2026-12-29 박정식): H/W 현황에서 PM 을 떼어 낸 화면
 *  - 위쪽 [전체 | PM 대상 | PM 완료 | PM 미완료]. 비대상은 '전체'에서 PM 구분 필터로 본다
 *  - 전체에서 장비를 골라 구분(유지보수 계약·영업 판단·비대상)·주기·예정일을 묶어서 지정
 *  - 완료·미완료는 서버(assets/pm.py)가 달력 기간으로 계산: 이번 기간(월·분기·반기·연)에 PM 기록이 있으면 완료
 *  - PM 결과가 확인 필요이거나 부품이 불량이면 장애·유지보수 보고에 'PM (후속 조치)' 건이 생기고, 줄의 배지로 바로 연다
 */
const BASE_LABEL = Object.fromEntries(PM_BASES);
const CYCLE_LABEL = Object.fromEntries(PM_CYCLES);
const HW_LABEL = { server: '서버', storage: '스토리지' };
const STATE = {
  DONE: ['완료', 'bg-emerald-100 text-emerald-700 border-emerald-200'],
  TODO: ['미완료', 'bg-amber-50 text-amber-800 border-amber-300'],
  LATE: ['미완료 · 예정일 지남', 'bg-red-50 text-red-700 border-red-200'],
  NONE: ['비대상', 'bg-slate-50 text-slate-500 border-slate-200'],
};
const isTarget = (a) => a.pm.state !== 'NONE';
const TABS = [
  ['all', '전체', () => true, '모든 H/W'],
  ['target', 'PM 대상', isTarget, '유지보수 계약 + 영업 판단'],
  ['done', 'PM 완료', (a) => a.pm.state === 'DONE', '이번 기간에 PM을 한 장비'],
  ['todo', 'PM 미완료', (a) => a.pm.state === 'TODO' || a.pm.state === 'LATE', '이번 기간에 아직 안 한 장비'],
];
const COLUMNS = [
  ['hostname', 'Hostname'], ['site_group', '현장'], ['complex', '단지'], ['product', '제품'], ['model_name', 'Model'],
  ['basis', 'PM 구분'], ['cycle', 'PM 주기'], ['period', '이번 기간'], ['plan', 'PM 예정일'], ['pm_date', '최근 PM'], ['state', 'PM 상태'], ['incidents', '장애·유지보수'],
];
const CYCLE_ORDER = Object.fromEntries(PM_CYCLES.map(([k], i) => [k, i + 1]));
const STATE_ORDER = { LATE: 1, TODO: 2, DONE: 3, NONE: 4 };
const sortValue = (a, k) => ({
  basis: a.pm_basis, cycle: CYCLE_ORDER[a.pm_cycle] || 0, period: a.pm.period, plan: a.pm.plan,
  state: STATE_ORDER[a.pm.state], incidents: a.open_incidents?.length || 0,
}[k] ?? a[k] ?? '');
const NO_FILTER = { q: '', basis: '', cycle: '', hw: '', complex: '', site_group: '', product: '' };
const uniq = (items, key) => [...new Set(items.map(i => i[key]).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ko'));
const inputCls = 'w-full border border-slate-300 rounded-lg px-2.5 py-2 text-sm outline-none focus:ring-2 focus:ring-blue-500';

const Badge = ({ state }) => <span className={`px-1.5 py-0.5 rounded border text-[11px] font-bold whitespace-nowrap ${STATE[state][1]}`}>{STATE[state][0]}</span>;

export default function PMStatus({ showToast, onOpenIncident }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState('all');
  const [filters, setFilters] = useState(NO_FILTER);
  const [sort, setSort] = useState({ key: 'site_group', dir: 1 });
  const [checked, setChecked] = useState(() => new Set());
  const [dialog, setDialog] = useState(null); // 'target' 대상·일정 지정 | 'pm' PM 등록
  const [openId, setOpenId] = useState(null);
  const anchor = useRef(null);

  useEffect(() => {
    apiJson('/api/field-assets/').then(d => setItems(d.items))
      .catch(err => showToast(err.message, 'error')).finally(() => setLoading(false));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const apply = (list) => {
    const byId = Object.fromEntries(list.map(a => [a.id, a]));
    setItems(prev => prev.map(a => byId[a.id] || a));
  };
  const options = useMemo(() => Object.fromEntries(['complex', 'site_group', 'product'].map(k => [k, uniq(items, k)])), [items]);
  // 숫자는 필터에 맞는 장비 기준 (예: 분기별만 보면 분기별 대상 중 완료 몇 대인지)
  const matched = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    return items.filter(a => (!filters.basis || (filters.basis === 'NONE' ? !isTarget(a) : a.pm_basis === filters.basis))
      && (!filters.cycle || a.pm_cycle === filters.cycle)
      && (!filters.hw || (a.hw_type || 'server') === filters.hw)
      && ['complex', 'site_group', 'product'].every(k => !filters[k] || a[k] === filters[k])
      && (!q || [a.hostname, a.serial_number, a.model_name, a.site_group, a.ipmi_ip].some(v => (v || '').toLowerCase().includes(q))));
  }, [items, filters]);
  const rows = useMemo(() => matched.filter(TABS.find(t => t[0] === tab)[2]).sort((a, b) => {
    const x = sortValue(a, sort.key), y = sortValue(b, sort.key);
    if (x !== y && (x === '' || y === '')) return x === '' ? 1 : -1;
    const c = typeof x === 'number' ? x - y : String(x).localeCompare(String(y), 'ko', { numeric: true });
    return c * sort.dir || a.hostname.localeCompare(b.hostname, 'ko', { numeric: true });
  }), [matched, tab, sort]);

  // 화면에 보이는 것만 바꾼다 (필터로 가려진 장비가 모르게 바뀌지 않도록)
  const picked = rows.filter(a => checked.has(a.id));
  const pickedNone = picked.filter(a => !isTarget(a)).length;
  const allOn = rows.length > 0 && picked.length === rows.length;
  const goTab = (k) => { setTab(k); setChecked(new Set()); if (k !== 'all' && filters.basis === 'NONE') setFilter('basis', ''); };
  const setFilter = (k, v) => setFilters(prev => ({ ...prev, [k]: v }));
  const toggle = (id, e) => {
    const from = e.shiftKey ? rows.findIndex(a => a.id === anchor.current) : -1;
    const to = rows.findIndex(a => a.id === id);
    setChecked(prev => {
      const next = new Set(prev), on = !prev.has(id);
      const list = from >= 0 ? rows.slice(Math.min(from, to), Math.max(from, to) + 1) : [rows[to]];
      list.forEach(a => (on ? next.add(a.id) : next.delete(a.id)));
      return next;
    });
    anchor.current = id;
  };

  const send = (url, payload, message) => apiJson(url, jsonBody('POST', payload)).then(r => {
    apply(r.items); setDialog(null); setChecked(new Set());
    showToast(message(r));
  }).catch(err => showToast(err.message, 'error'));

  const open = items.find(a => a.id === openId);
  const filtered = Object.values(filters).some(Boolean);
  const pick = (k, label, opts) => (
    <select key={k} aria-label={label} value={filters[k]} onChange={(e) => { setFilter(k, e.target.value); }}
      className={`border rounded-lg py-1.5 px-2 text-sm outline-none max-w-[200px] ${filters[k] ? 'border-blue-400 bg-blue-50 text-blue-800 font-bold' : 'border-slate-200 bg-slate-50 text-slate-600'}`}>
      <option value="">{label} 전체</option>
      {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );

  return (
    <div className="flex-1 flex flex-col gap-3 min-w-0 w-full">
      <div>
        <h2 className="text-xl font-bold text-slate-800 tracking-tight flex items-center"><MenuIcon view="pmstatus" className="mr-2" /> PM 현황</h2>
        <p className="text-slate-500 text-xs mt-0.5">주기는 달력 기준입니다 (월별 매월 1일, 분기·반기·연별 1월 1일부터). 이번 기간에 PM 기록이 있으면 완료, 새 기간이 시작되면 다시 미완료가 됩니다.</p>
      </div>

      <div role="tablist" aria-label="PM 현황 구분" className="grid grid-cols-2 lg:grid-cols-4 gap-2">
        {TABS.map(([k, label, test, hint]) => {
          const list = matched.filter(test), late = k === 'todo' ? list.filter(a => a.pm.state === 'LATE').length : 0;
          return (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => goTab(k)}
              className={`flex items-center justify-between gap-2 text-left bg-white px-4 py-2.5 rounded-xl border shadow-sm ${tab === k ? 'border-blue-500 ring-2 ring-blue-100' : 'border-slate-200 hover:border-slate-300'}`}>
              <span><span className={`block text-sm font-bold ${tab === k ? 'text-blue-700' : 'text-slate-700'}`}>{label}</span>
                <span className="block text-[11px] text-slate-500">{late ? <b className="text-red-600">예정일 지남 {late}대</b> : hint}</span></span>
              <span className="text-2xl font-black text-slate-800 leading-none">{list.length}<span className="text-xs font-medium text-slate-400 ml-1">대</span></span>
            </button>
          );
        })}
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-2 flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input value={filters.q} onChange={(e) => setFilter('q', e.target.value)} placeholder="Hostname, S/N, 모델, 현장, IPMI IP 검색" aria-label="PM 현황 검색"
            className="w-full bg-slate-50 border border-slate-200 rounded-lg py-1.5 pl-9 pr-3 text-sm outline-none focus:ring-2 focus:ring-blue-500" />
        </div>
        {pick('basis', 'PM 구분', [...PM_BASES, ...(tab === 'all' ? [['NONE', '비대상']] : [])])}
        {pick('cycle', 'PM 주기', PM_CYCLES)}
        {pick('hw', '종류', Object.entries(HW_LABEL))}
        {[['complex', '단지'], ['site_group', '현장'], ['product', '제품']].map(([k, l]) => pick(k, l, options[k].map(v => [v, v])))}
        {filtered && <button onClick={() => setFilters(NO_FILTER)} className="text-xs font-bold text-slate-500 hover:text-slate-800 px-2">필터 초기화</button>}
        <span className="text-xs text-slate-500 ml-auto"><b className="text-slate-800">{rows.length}</b> / {items.length}대</span>
      </div>

      {picked.length > 0 && (
        <div className="bg-blue-600 text-white rounded-xl px-4 py-2.5 flex flex-wrap items-center gap-3 shadow-sm sticky top-0 z-20">
          <span className="text-sm font-bold">{picked.length}대 선택</span>
          <button onClick={() => setDialog('target')} className="px-3 py-1.5 rounded-lg bg-white text-blue-700 text-xs font-bold flex items-center hover:bg-blue-50">
            <CalendarClock size={14} className="mr-1.5" /> PM 대상·일정 지정</button>
          <button onClick={() => setDialog('pm')} disabled={pickedNone > 0}
            className="px-3 py-1.5 rounded-lg bg-white text-blue-700 text-xs font-bold flex items-center hover:bg-blue-50 disabled:opacity-50">
            <ClipboardCheck size={14} className="mr-1.5" /> PM 등록</button>
          {pickedNone > 0 && <span className="text-xs text-blue-100">비대상 {pickedNone}대가 섞여 있어 PM을 등록할 수 없습니다. 먼저 대상으로 지정해 주세요.</span>}
          <button onClick={() => setChecked(new Set())} className="ml-auto text-xs font-bold text-blue-100 hover:text-white">선택 해제</button>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm flex-1 min-h-[300px] overflow-auto">
        <table className="w-full text-xs border-collapse">
          <thead className="sticky top-0 z-10 bg-white text-slate-500">
            <tr>
              <th className="border-b border-slate-200 px-2 py-2 w-8"><input type="checkbox" aria-label="보이는 목록 전체 선택" checked={allOn}
                onChange={() => setChecked(allOn ? new Set() : new Set(rows.map(a => a.id)))} /></th>
              {COLUMNS.map(([k, label]) => (
                <th key={k} aria-sort={sort.key === k ? (sort.dir === 1 ? 'ascending' : 'descending') : undefined} className="border-b border-slate-200 px-2 py-2.5 text-left font-medium whitespace-nowrap">
                  <button onClick={() => setSort(s => ({ key: k, dir: s.key === k ? -s.dir : 1 }))} className="inline-flex items-center hover:text-slate-800">{label}
                    {sort.key === k && (sort.dir === 1 ? <ChevronUp size={12} className="ml-0.5" /> : <ChevronDown size={12} className="ml-0.5" />)}</button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(a => (
              <tr key={a.id} onClick={() => setOpenId(a.id)} className={`cursor-pointer border-b border-slate-100 hover:bg-blue-50 ${checked.has(a.id) ? 'bg-blue-50' : ''}`}>
                <td className="px-2 py-1.5" title="Shift를 누르고 누르면 범위 선택" onMouseDown={(e) => { if (e.shiftKey) e.preventDefault(); }} onClick={(e) => e.stopPropagation()}>
                  <input type="checkbox" aria-label={`${a.hostname} 선택`} checked={checked.has(a.id)} onChange={() => {}} onClick={(e) => toggle(a.id, e)} />
                </td>
                <td className="px-2 py-1.5 font-mono font-bold text-blue-700 whitespace-nowrap">{a.hostname}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{a.site_group}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{a.complex}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{a.product}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{a.model_name}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{BASE_LABEL[a.pm_basis] || <span className="text-slate-400">비대상</span>}</td>
                <td className="px-2 py-1.5 whitespace-nowrap font-bold">{CYCLE_LABEL[a.pm_cycle] || <span className="text-slate-300">-</span>}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{a.pm.period || <span className="text-slate-300">-</span>}</td>
                <td className={`px-2 py-1.5 font-mono whitespace-nowrap ${a.pm.state === 'LATE' ? 'text-red-700 font-bold' : ''}`}>{a.pm.plan || <span className="text-slate-300">-</span>}</td>
                <td className="px-2 py-1.5 font-mono whitespace-nowrap">{a.pm_date || <span className="text-slate-300">-</span>}</td>
                <td className="px-2 py-1.5 whitespace-nowrap"><Badge state={a.pm.state} /></td>
                <td className="px-2 py-1.5 whitespace-nowrap">
                  {a.open_incidents?.length > 0 && (
                    <button onClick={(e) => { e.stopPropagation(); onOpenIncident(a.open_incidents[0].id); }} title={a.open_incidents.map(i => `#${i.id} ${i.title}`).join('\n')}
                      className="px-1.5 py-0.5 rounded text-[11px] font-bold text-red-700 bg-red-50 border border-red-200 hover:bg-red-100 inline-flex items-center">
                      <AlertTriangle size={11} className="mr-1" />진행 중 {a.open_incidents.length}건 열기</button>
                  )}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={COLUMNS.length + 1} className="p-10 text-center text-slate-500">
              {loading ? '불러오는 중...' : tab === 'all' || filtered ? '조건에 맞는 장비가 없습니다.'
                : matched.some(isTarget) ? '해당하는 장비가 없습니다.' : <>아직 PM 대상이 없습니다. <b>전체</b>에서 장비를 고른 뒤 <b>PM 대상·일정 지정</b>을 눌러 주세요.</>}
            </td></tr>}
          </tbody>
        </table>
      </div>

      {open && !dialog && createPortal(<Detail key={open.id} asset={open} onClose={() => setOpenId(null)} showToast={showToast} onChanged={(a) => apply([a])}
        onOpenIncident={onOpenIncident} onAct={(d) => { setChecked(new Set([open.id])); setOpenId(null); setDialog(d); }} />, document.body)}
      {dialog === 'target' && createPortal(<TargetDialog assets={picked} onCancel={() => setDialog(null)}
        onSave={(p) => send('/api/field-assets/pm-target/', { ...p, ids: picked.map(a => a.id) }, r => (p.basis === '' ? `${r.updated}대를 PM 비대상으로 바꿨습니다.` : `${r.updated}대의 PM 대상·일정을 지정했습니다.`))} />, document.body)}
      {dialog === 'pm' && createPortal(<FieldAssetBulk mode="pm" assets={picked} pool={items} onCancel={() => setDialog(null)}
        onSave={(p) => send('/api/field-assets/bulk/', p, r => `${r.updated}대의 PM을 등록했습니다.${syncText(r.incident_sync)}`)} />, document.body)}
    </div>
  );
}

const useEsc = (fn) => useEffect(() => {
  const onKey = (e) => { if (e.key === 'Escape') fn(); };
  window.addEventListener('keydown', onKey);
  return () => window.removeEventListener('keydown', onKey);
}, [fn]);

// PM 대상·일정을 묶어서 지정. 고른 장비의 지금 값이 모두 같으면 그 값으로 시작
function TargetDialog({ assets, onCancel, onSave }) {
  const same = (k) => (new Set(assets.map(a => a[k] || '')).size === 1 ? assets[0][k] || '' : '');
  const [basis, setBasis] = useState(same('pm_basis') || 'CONTRACT');
  const [cycle, setCycle] = useState(same('pm_cycle'));
  const [plan, setPlan] = useState('');
  const [saving, setSaving] = useState(false);
  useEsc(onCancel);
  const none = basis === '';
  const submit = (e) => {
    e.preventDefault(); setSaving(true);
    onSave(none ? { basis } : { basis, cycle, ...(plan ? { plan_date: plan } : {}) }).finally(() => setSaving(false));
  };
  const choices = (label, value, set, opts) => (
    <fieldset>
      <legend className="text-xs font-bold text-slate-600 mb-1.5">{label}</legend>
      <div className="grid gap-1.5" style={{ gridTemplateColumns: `repeat(${opts.length}, minmax(0, 1fr))` }}>
        {opts.map(([v, l]) => (
          <button key={v} type="button" aria-pressed={value === v} onClick={() => set(v)}
            className={`py-2 rounded-lg border text-sm font-bold ${value === v ? 'bg-blue-600 border-blue-600 text-white' : 'border-slate-300 text-slate-600 hover:bg-slate-50'}`}>{l}</button>
        ))}
      </div>
    </fieldset>
  );
  return (
    <div className="fixed inset-0 bg-slate-900/60 flex items-center justify-center z-[70] p-4">
      <form onSubmit={submit} role="dialog" aria-label="PM 대상·일정 지정" className="bg-white rounded-2xl shadow-2xl w-full max-w-lg">
        <div className="p-5 border-b border-slate-100 flex items-start justify-between">
          <div className="min-w-0"><h3 className="text-lg font-bold text-slate-800">PM 대상·일정 지정 · {assets.length}대</h3>
            <p className="text-xs text-slate-500 mt-1 max-h-12 overflow-y-auto font-mono">{assets.map(a => a.hostname).join(', ')}</p></div>
          <button type="button" onClick={onCancel} aria-label="닫기" className="p-1 rounded hover:bg-slate-100"><X size={18} /></button>
        </div>
        <div className="p-5 space-y-4">
          {choices('PM 구분', basis, setBasis, [...PM_BASES, ['', '비대상']])}
          {none ? <p className="text-sm text-slate-600 bg-slate-50 rounded-lg p-3">PM을 하지 않는 장비로 둡니다. 주기와 예정일은 비워지고, 지난 PM 기록은 남습니다.</p> : <>
            {choices('PM 주기', cycle, setCycle, PM_CYCLES)}
            <label className="block text-xs font-bold text-slate-600">PM 예정일 <span className="font-normal text-slate-500">(선택 · 비워 두면 지금 예정일 그대로)</span>
              <input type="date" value={plan} onChange={(e) => setPlan(e.target.value)} className={`${inputCls} mt-1.5 font-normal`} /></label>
          </>}
        </div>
        <div className="p-4 border-t border-slate-100 flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm font-bold text-slate-600 hover:bg-slate-100">취소</button>
          <button type="submit" disabled={saving || (!none && !cycle)} title={!none && !cycle ? 'PM 주기를 골라 주세요' : undefined}
            className="px-4 py-2 rounded-lg text-sm font-bold bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40 flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />} {assets.length}대에 지정</button>
        </div>
      </form>
    </div>
  );
}

function Detail({ asset: a, onClose, onAct, onChanged, onOpenIncident, showToast }) {
  const [records, setRecords] = useState(null);
  useEsc(onClose);
  useEffect(() => {
    apiJson(`/api/field-assets/${a.id}/pm/`).then(r => setRecords(r.records)).catch(err => { showToast(err.message, 'error'); setRecords([]); });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [a.id]);
  const remove = (rec) => {
    if (!window.confirm(`${rec.pm_date} 점검 기록을 삭제할까요?`)) return;
    apiJson(`/api/field-assets/pm/delete/${rec.id}/`, { method: 'DELETE' })
      .then(r => { setRecords(prev => prev.filter(x => x.id !== rec.id)); onChanged(r.asset); showToast('기록을 삭제했습니다.'); })
      .catch(err => showToast(err.message, 'error'));
  };
  const faults = PARTS.filter(([k]) => a.health?.[k] === 'Fault').map(([, l]) => l);
  const row = (label, value) => (
    <div className="flex justify-between gap-4 py-1.5 border-b border-slate-100 text-sm"><dt className="text-slate-500 shrink-0">{label}</dt><dd className="text-slate-800 font-medium text-right">{value || '-'}</dd></div>
  );
  return (
    <div className="fixed inset-0 z-[60] flex justify-end bg-slate-900/30" onClick={onClose}>
      <div role="dialog" aria-label={`${a.hostname} PM`} className="w-full max-w-md h-full bg-white shadow-2xl overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="p-5 border-b border-slate-200 bg-slate-50 flex items-start justify-between sticky top-0">
          <div className="min-w-0"><p className="text-xs text-slate-500">{[a.complex, a.site_group].filter(Boolean).join(' · ')}</p>
            <h3 className="text-xl font-bold font-mono text-slate-800 break-all mb-1">{a.hostname}</h3><Badge state={a.pm.state} /></div>
          <button onClick={onClose} aria-label="닫기" className="p-2 text-slate-400 hover:text-slate-700 hover:bg-slate-200 rounded-lg"><X size={18} /></button>
        </div>
        <div className="p-5 space-y-5">
          <div className="grid grid-cols-2 gap-2">
            <button onClick={() => onAct('target')} className="py-2 rounded-lg border border-slate-300 text-sm font-bold text-slate-700 hover:bg-slate-50">대상·일정 지정</button>
            <button onClick={() => onAct('pm')} disabled={!isTarget(a)} className="py-2 rounded-lg bg-blue-600 text-white text-sm font-bold hover:bg-blue-700 disabled:opacity-40">PM 등록</button>
          </div>
          <dl>{row('PM 구분', BASE_LABEL[a.pm_basis] || '비대상')}{row('PM 주기', CYCLE_LABEL[a.pm_cycle])}
            {row('이번 기간', a.pm.period && `${a.pm.period} (${a.pm.start} ~ ${a.pm.end})`)}{row('PM 예정일', a.pm.plan)}
            {row('최근 PM', a.pm_date && `${a.pm_date}${a.pm_status ? ` · ${a.pm_status}` : ''}`)}{row('부품 불량', faults.join(', '))}</dl>
          {a.open_incidents?.length > 0 && (
            <section><h4 className="text-xs font-bold text-slate-500 mb-1.5">진행 중 장애·유지보수</h4>
              {a.open_incidents.map(i => (
                <button key={i.id} onClick={() => onOpenIncident(i.id)} className="w-full mb-1 flex items-center justify-between gap-2 text-left bg-red-50 border border-red-200 rounded-lg px-3 py-2 hover:bg-red-100">
                  <span className="text-sm font-bold text-red-800 truncate">#{i.id} {i.title}</span><span className="text-xs font-bold text-red-700 shrink-0">작업하기</span></button>
              ))}</section>
          )}
          <section><h4 className="text-xs font-bold text-slate-500 mb-1.5">PM 점검 기록</h4><PMRecordList records={records} onDelete={remove} /></section>
        </div>
      </div>
    </div>
  );
}
