import { Fragment, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Clock, Download, FileText, Hash, Loader2, Pencil, Plus, RefreshCw, Save, Search, Trash2, Wand2 } from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import CisCompare from './CisCompare';
import MasterHistory from './MasterHistory';
import { CATEGORIES, btnGhost, btnPrimary, fmtDateTime, input } from './masterUi';

/*
 * CIS 코드 관리
 *  - 품목별 CIS 코드 추가·수정·삭제. CIS 코드는 고객사가 주는 값이라 직접 입력한다.
 *  - 이름 관리자 이름(code_*)은 PPT·배포용 엑셀이 CIS 코드를 찾을 때 쓰는 열쇠. 비우면 code_품목 으로 만든다.
 *  - 모든 변경은 이력에 남는다 (품목마다 / 전체).
 *  - 심의건 구매 사양에서 'CIS 확인'이 뜨는데 품목 자체가 없는 것은 '품목 없음' 줄로 맨 위에 보여 주고 바로 추가한다.
 *  - 분류(서버·스토리지·CPU…)는 monday 'SE파트 - CIS코드 관리' 보드의 그룹과 같다.
 *  - 출처: 코드를 어디서 넣었는지 (monday 보드 / 심의 PPT / 화면 입력 / 매크로 엑셀)와 기준일.
 *  - monday 보드·심의 PPT와 비교해서 고른 줄만 반영 (CisCompare), 전체 엑셀 내려받기.
 */
const CIS_OK = /^Q4\w{2}-\w+$/;
const EMPTY = { name: '', key: '', cis_code: '', category: '', vendor: '', usage: '', verify: '', customer_name: '' };
const USAGE = [['', '공통'], ['server', '서버'], ['storage', '스토리지']];
const USAGE_LABEL = Object.fromEntries(USAGE);
const VERIFY = [['', '확인 안 됨'], ['suspect', '오류 의심'], ['ok', '확정']];
// 확인 상태 표시. DISK는 늘 보여 주고, 다른 분류는 표시해 둔 것만 (2026-12-22)
const verifyOf = (p) => {
  if (!p.cis_code.trim()) return p.category === 'disk' ? ['코드 없음', 'bg-red-50 text-red-700'] : null;
  if (p.verify === 'ok') return ['확정', 'bg-emerald-50 text-emerald-700'];
  if (p.verify === 'suspect') return ['오류 의심', 'bg-orange-100 text-orange-800'];
  if (p.category !== 'disk') return null;
  return p.source === 'ppt' ? ['심의 사용', 'bg-sky-100 text-sky-800'] : ['확인 안 됨', 'bg-amber-50 text-amber-800'];
};
const CAT_LABEL = Object.fromEntries(CATEGORIES);
const SOURCE_STYLE = { monday: 'bg-violet-100 text-violet-700', ppt: 'bg-orange-100 text-orange-700', manual: 'bg-sky-100 text-sky-700', macro: 'bg-slate-100 text-slate-600' };
const MONDAY_STYLE = { 단종: 'bg-slate-200 text-slate-600', 불확실: 'bg-rose-100 text-rose-700' };
const cell = 'border border-slate-200 rounded px-2 py-1 text-sm outline-none focus:ring-2 focus:ring-blue-400 w-full';

export default function CisCodeAdmin({ showToast, askDelete, initialQ = '' }) {
  const [codes, setCodes] = useState(null);
  const [absent, setAbsent] = useState([]); // 심의건에서 쓰는데 품목이 없는 것 [{ name, key, cases }]
  const [q, setQ] = useState(initialQ);
  const [onlyMissing, setOnlyMissing] = useState(false);
  const [edit, setEdit] = useState(null); // { id?: 고치는 품목, name, key, cis_code }
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState(null); // { id?, title }
  const [cat, setCat] = useState('all');        // 분류 칸 ('all' / '' = 분류 없음 / server …)
  const [compare, setCompare] = useState(null); // { mode: 'monday' | 'ppt', caseId? }

  const load = () => apiJson('/api/reviews/master/?missing=1').then(d => { setCodes(d.codes); setAbsent(d.missing_codes || []); }).catch(err => showToast(err.message, 'error'));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const missing = useMemo(() => (codes || []).filter(p => !CIS_OK.test(p.cis_code.trim())).length + absent.length, [codes, absent]);
  const shownAbsent = absent.filter(a => !q || [a.name, a.key, ...a.cases.map(c => c.title)].join(' ').toLowerCase().includes(q.toLowerCase()));
  const catCount = useMemo(() => (codes || []).reduce((m, p) => ({ ...m, [p.category || '']: (m[p.category || ''] || 0) + 1 }), {}), [codes]);
  const shown = (codes || []).filter(p => (!q || [p.name, p.key, p.cis_code, p.source_note, p.customer_name].join(' ').toLowerCase().includes(q.toLowerCase()))
    && (!onlyMissing || !CIS_OK.test(p.cis_code.trim())) && (cat === 'all' || (p.category || '') === cat));
  const fillCategory = () => apiJson('/api/reviews/master/codes/fill-category/', jsonBody('POST', {}))
    .then(d => { setCodes(d.codes); showToast(d.filled ? `${d.filled}개 품목에 분류를 채웠습니다. 맞지 않으면 품목별로 고쳐 주세요.` : '이름으로 분류를 알 수 있는 품목이 없습니다.'); })
    .catch(err => showToast(err.message, 'error'));

  const save = () => {
    setBusy(true);
    const { id, ...payload } = edit;
    const req = id ? apiJson(`/api/reviews/master/codes/${id}/`, jsonBody('PUT', payload))
      : apiJson('/api/reviews/master/codes/', jsonBody('POST', payload));
    req.then(p => {
      setCodes(cs => (id ? cs.map(x => (x.id === p.id ? p : x)) : [...cs, p].sort((a, b) => a.name.localeCompare(b.name))));
      setEdit(null);
      if (!id) setAbsent(as => as.filter(a => a.key.toUpperCase() !== p.key.toUpperCase()));
      showToast(id ? 'CIS 코드를 저장했습니다.' : `'${p.name}' 품목을 추가했습니다.`);
    }).catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };
  const keys = (e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEdit(null); };
  const del = (p) => askDelete({
    title: 'CIS 코드 품목 삭제', target: `${p.name} (${p.cis_code || '코드 없음'})`,
    url: `/api/reviews/master/codes/${p.id}/`,
    warnings: ['이 품목을 쓰는 PPT·배포용 엑셀에는 CIS 코드가 \'확인필요\'로 나옵니다.',
      '변경 이력에는 남고, 매크로 엑셀을 다시 가져와도 되살아나지 않습니다.'],
    onDone: () => { setCodes(cs => cs.filter(x => x.id !== p.id)); showToast('품목을 삭제했습니다.'); },
  });

  if (!codes) return <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;

  const editRow = (
    <tr className="border-t border-slate-100 bg-blue-50/40">
      <td className="px-3 py-1.5"><select className={cell} value={edit?.category || ''} onChange={e => setEdit(s => ({ ...s, category: e.target.value }))}>
        <option value="">-</option>{CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td className="px-3 py-1.5"><input autoFocus className={cell} value={edit?.name || ''} placeholder="품목 (예: R670)" onKeyDown={keys}
        onChange={e => setEdit(s => ({ ...s, name: e.target.value }))} /></td>
      <td className="px-3 py-1.5"><input className={cell} value={edit?.vendor || ''} placeholder="공통" onKeyDown={keys} title="DISK·메모리처럼 벤더마다 CIS가 다르면 DELL·HPE 등. 비우면 공통"
        onChange={e => setEdit(s => ({ ...s, vendor: e.target.value }))} /></td>
      <td className="px-3 py-1.5"><select aria-label="용도" className={cell} value={edit?.usage || ''} title="같은 용량이라도 서버용과 스토리지용 CIS가 다르면 나눠 등록"
        onChange={e => setEdit(s => ({ ...s, usage: e.target.value }))}>{USAGE.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td className="px-3 py-1.5"><input className={`${cell} font-mono`} value={edit?.cis_code || ''} placeholder="Q430-000000" onKeyDown={keys}
        onChange={e => setEdit(s => ({ ...s, cis_code: e.target.value }))} /></td>
      <td className="px-3 py-1.5"><select aria-label="확인 상태" className={cell} value={edit?.verify || ''}
        onChange={e => setEdit(s => ({ ...s, verify: e.target.value }))}>{VERIFY.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td className="px-3 py-1.5"><input className={cell} value={edit?.customer_name || ''} placeholder="고객사에 등록된 이름" onKeyDown={keys}
        onChange={e => setEdit(s => ({ ...s, customer_name: e.target.value }))} /></td>
      <td className="px-3 py-1.5"><input className={`${cell} font-mono text-xs`} value={edit?.key || ''} onKeyDown={keys}
        placeholder={`비우면 code_${(edit?.name || '품목').replace(/[ .\-(]/g, '_')}`}
        onChange={e => setEdit(s => ({ ...s, key: e.target.value }))} /></td>
      <td /><td />
      <td className="px-3 py-1.5 text-right whitespace-nowrap">
        <button onClick={save} disabled={busy} className="text-blue-600 hover:underline text-xs font-bold mr-2 inline-flex items-center gap-1">
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />} 저장</button>
        <button onClick={() => setEdit(null)} className="text-slate-400 hover:underline text-xs">취소</button>
      </td>
    </tr>
  );

  return (
    <div className="flex-1 flex flex-col min-h-0 gap-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 flex flex-wrap items-center gap-3">
        <Hash size={18} className="text-violet-500" />
        <div className="text-sm text-slate-600 flex-1 min-w-[260px]">
          PPT·배포용 엑셀에 들어가는 품목별 CIS 코드입니다. <b>CIS 코드는 고객사에서 받은 값</b>을 그대로 입력해 주세요. 바꾼 내용은 모두 변경 이력에 남습니다.
          <span className="ml-2 text-slate-500">전체 {codes.length}개</span>
          {missing > 0 && <span className="ml-2 text-amber-600 font-medium">확인 필요 {missing}개</span>}
        </div>
        <button onClick={() => setCompare({ mode: 'monday' })} className={btnGhost} title="회사 monday 'SE파트 - CIS코드 관리' 보드와 비교해서 갱신"><RefreshCw size={14} /> monday와 비교</button>
        <button onClick={() => setCompare({ mode: 'ppt' })} className={btnGhost} title="심의 PPT 비용 표의 CIS CODE로 'CIS 확인'·빈 코드 채우기"><FileText size={14} /> PPT의 CIS 가져오기</button>
        <a download href={`${API_BASE_URL}/api/reviews/master/codes/excel/`} className={btnGhost}><Download size={14} /> 엑셀 내려받기</a>
        <button onClick={() => setHistory({ title: '품목 CIS 코드 전체' })} className={btnGhost}><Clock size={14} /> 전체 변경 이력</button>
        <button onClick={() => setEdit({ ...EMPTY })} disabled={edit && !edit.id} className={btnPrimary}><Plus size={14} /> 새 품목</button>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm flex flex-col min-h-0 flex-1">
        <div className="p-4 border-b border-slate-100 flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[200px]">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="품목, CIS 코드, 이름 관리자 검색" className={`${input} pl-8 py-1.5`} />
          </div>
          <label className="text-sm text-slate-600 flex items-center gap-1.5">
            <input type="checkbox" checked={onlyMissing} onChange={e => setOnlyMissing(e.target.checked)} /> 확인 필요만
          </label>
          <div className="w-full flex flex-wrap items-center gap-1.5 text-xs">
            {[['all', '전체', codes.length], ...CATEGORIES.map(([k, l]) => [k, l, catCount[k] || 0]), ['', '분류 없음', catCount[''] || 0]]
              .filter(([k, , n]) => k === 'all' || n > 0).map(([k, l, n]) => (
                <button key={k || 'none'} onClick={() => setCat(k)}
                  className={`px-2.5 py-1 rounded-full border ${cat === k ? 'bg-violet-600 border-violet-600 text-white' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l} {n}</button>))}
            {catCount[''] > 0 && <button onClick={fillCategory} className="ml-1 text-violet-600 hover:underline inline-flex items-center gap-1" title="선택 목록·이름으로 분류를 추측해 채웁니다 (변경 이력에 남음)"><Wand2 size={12} /> 분류 자동 채우기</button>}
          </div>
        </div>
        {absent.length > 0 && (
          <div className="px-4 py-2.5 bg-amber-50 border-b border-amber-100 text-sm text-amber-800 flex flex-wrap items-center gap-2">
            <AlertTriangle size={14} /> 심의건에서 'CIS 확인'으로 나오는 품목 없음 {absent.length}개.
            <span className="text-amber-700/80">하나씩 추가하지 않아도 PPT 비용 표나 monday 보드의 CIS로 한 번에 넣을 수 있습니다.</span>
            {[...new Map(absent.flatMap(a => a.cases).map(c => [c.id, c])).values()].map(c => (
              <button key={c.id} onClick={() => setCompare({ mode: 'ppt', caseId: c.id })} className="ml-1 px-2 py-0.5 rounded bg-white border border-amber-200 hover:bg-amber-100 text-xs font-bold inline-flex items-center gap-1">
                <FileText size={12} /> {c.title} PPT에서 채우기</button>))}
            <button onClick={() => setCompare({ mode: 'monday' })} className="px-2 py-0.5 rounded bg-white border border-amber-200 hover:bg-amber-100 text-xs font-bold inline-flex items-center gap-1"><RefreshCw size={12} /> monday에서 채우기</button>
          </div>
        )}
        <div className="overflow-y-auto flex-1">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-500 text-xs sticky top-0">
              <tr><th className="text-left px-3 py-2 w-24">분류</th><th className="text-left px-3 py-2 w-1/5">품목</th><th className="text-left px-3 py-2 w-24" title="같은 품목이라도 벤더마다 CIS가 다를 때. 비우면 공통">벤더</th>
                <th className="text-left px-3 py-2 w-24" title="서버용과 스토리지용 CIS가 다를 때. 비우면 공통">용도</th><th className="text-left px-3 py-2 w-36">CIS 코드</th>
                <th className="text-left px-3 py-2 w-28">확인 상태</th><th className="text-left px-3 py-2 w-36" title="고객사에 등록된 이름. 우리 분류와 달라도 분류는 바꾸지 않습니다">고객사 등록명</th>
                <th className="text-left px-3 py-2">이름 관리자</th><th className="text-left px-3 py-2 w-48">출처·기준일</th><th className="text-left px-3 py-2 w-36">최근 수정</th><th className="w-28" /></tr>
            </thead>
            <tbody>
              {edit && !edit.id && editRow}
              {shownAbsent.map(a => (
                <tr key={`absent-${a.key}`} className="border-t border-slate-50 bg-amber-50/50 hover:bg-amber-50">
                  <td className="px-3 py-2 text-xs text-slate-500">{CAT_LABEL[a.category] || <span className="text-slate-300">-</span>}</td>
                  <td className="px-3 py-2 font-medium text-slate-800">{a.name}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{a.vendor}</td>
                  <td />
                  <td className="px-3 py-2"><span className="text-amber-600 flex items-center gap-1" title="이름 관리자에 이 품목이 없어 PPT·배포용 엑셀에 '확인필요'로 나옵니다."><AlertTriangle size={12} /> 품목 없음</span></td>
                  <td /><td />
                  <td className="px-3 py-2 text-xs text-slate-400 font-mono">{a.key}</td>
                  <td />
                  <td className="px-3 py-2 text-xs text-slate-500" title={a.cases.map(c => c.title).join('\n')}>
                    심의건 {a.cases[0]?.title}{a.cases.length > 1 ? ` 외 ${a.cases.length - 1}건` : ''}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">
                    <button onClick={() => setEdit({ ...EMPTY, name: a.name, key: a.key, category: a.category || '', vendor: a.vendor || '' })} disabled={edit && !edit.id}
                      className="text-blue-600 hover:underline text-xs font-bold inline-flex items-center gap-1"><Plus size={12} /> 품목 추가</button>
                  </td>
                </tr>
              ))}
              {shown.length === 0 && shownAbsent.length === 0 && !edit && <tr><td colSpan={11} className="p-6 text-center text-slate-400">품목이 없습니다.</td></tr>}
              {shown.map(p => (edit?.id === p.id ? <Fragment key={p.id}>{editRow}</Fragment> : (
                <tr key={p.id} className="border-t border-slate-50 hover:bg-slate-50 group">
                  <td className="px-3 py-2 text-xs text-slate-500">{CAT_LABEL[p.category] || <span className="text-slate-300">-</span>}</td>
                  <td className="px-3 py-2 font-medium text-slate-800">{p.name}
                    {p.unit_name && <span className="ml-1.5 text-xs text-slate-400 font-normal" title="이름 관리자 규칙상 이름에는 단위가 없습니다. 크기로 추측한 단위입니다.">({p.unit_name})</span>}
                    {MONDAY_STYLE[p.monday_status] && <span className={`ml-1.5 text-[10px] px-1.5 py-0.5 rounded-full ${MONDAY_STYLE[p.monday_status]}`} title="monday 보드 상태">{p.monday_status}</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.vendor || <span className="text-slate-300" title="공통 (벤더 줄이 없을 때 씀)">공통</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.usage ? USAGE_LABEL[p.usage] : <span className="text-slate-300">공통</span>}</td>
                  <td className="px-3 py-2 font-mono">
                    {CIS_OK.test(p.cis_code.trim()) ? p.cis_code
                      : <span className="text-amber-600 flex items-center gap-1"><AlertTriangle size={12} /> {p.cis_code || '없음'}</span>}
                  </td>
                  <td className="px-3 py-2">{verifyOf(p) && <span className={`text-[11px] px-2 py-0.5 rounded-full whitespace-nowrap ${verifyOf(p)[1]}`}>{verifyOf(p)[0]}</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.customer_name}</td>
                  <td className="px-3 py-2 text-xs text-slate-400 font-mono">{p.key}</td>
                  <td className="px-3 py-2 text-xs" title={p.source_note || ''}>
                    {p.source ? <><span className={`px-1.5 py-0.5 rounded-full ${SOURCE_STYLE[p.source]}`}>{p.source_label}</span>
                      {p.source_date && <span className="ml-1 text-slate-400">{p.source_date}</span>}</>
                      : <span className="text-slate-300" title="출처를 기록하기 전에 넣은 코드">-</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-400">{fmtDateTime(p.updated_at)}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap space-x-1">
                    <button title="수정" onClick={() => setEdit({ id: p.id, name: p.name, key: p.key, cis_code: p.cis_code, category: p.category, vendor: p.vendor, usage: p.usage, verify: p.verify, customer_name: p.customer_name })} className="p-1 text-slate-400 hover:text-blue-600"><Pencil size={14} /></button>
                    <button title="변경 이력" onClick={() => setHistory({ id: p.id, title: p.name })} className="p-1 text-slate-400 hover:text-blue-600"><Clock size={14} /></button>
                    <button title="삭제" onClick={() => del(p)} className="p-1 text-slate-400 hover:text-red-600"><Trash2 size={14} /></button>
                  </td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      </div>
      {compare && <CisCompare mode={compare.mode} initialCase={compare.caseId} showToast={showToast} onClose={() => setCompare(null)}
        onApplied={(cs) => { setCodes(cs); setCompare(null); load(); }} />}
      {history && <MasterHistory kind="codes" id={history.id} title={history.title} showToast={showToast} onClose={() => setHistory(null)} />}
    </div>
  );
}
