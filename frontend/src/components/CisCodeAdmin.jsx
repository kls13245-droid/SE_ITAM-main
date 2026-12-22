import { Fragment, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Clock, Download, FileText, Hash, Loader2, Pencil, Plus, RefreshCw, Save, Search, Tags, Trash2, Wand2 } from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import CisCompare from './CisCompare';
import MasterHistory from './MasterHistory';
import VendorUnify from './VendorUnify';
import { CATEGORIES, ETC_SUBTYPES, btnGhost, btnPrimary, fmtDateTime, input } from './masterUi';

/*
 * CIS 코드 관리
 *  - 품목별 CIS 코드 추가·수정·삭제. CIS 코드는 고객사가 주는 값이라 직접 입력한다.
 *  - 이름 관리자 이름(code_*)은 PPT·배포용 엑셀이 CIS 코드를 찾는 내부 열쇠라 화면에는 두지 않는다. 서버가 품목 이름으로 만든다.
 *  - 모든 변경은 이력에 남는다 (품목마다 / 전체).
 *  - 심의건 구매 사양에서 'CIS 확인'이 뜨는데 품목 자체가 없는 것은 '품목 없음' 줄로 맨 위에 보여 주고 바로 추가한다.
 *  - 분류(서버·스토리지·CPU…)는 monday 'SE파트 - CIS코드 관리' 보드의 그룹과 같다.
 *  - 출처: 코드를 어디서 넣었는지 (monday 보드 / 심의 PPT / 화면 입력 / 매크로 엑셀)와 기준일.
 *  - '품목 없음'·빈 코드는 모든 심의건 PPT를 한 번에 비교해 채운다. PPT에 코드가 없는 품목은 이유를 보여 준다.
 *  - 벤더는 등록된 목록에서 고른다. 새 벤더만 직접 적고, 갈라진 표기는 '벤더 정리'(VendorUnify)로 합친다.
 *  - ETC는 스위치·SAN 스위치·Rack·KVM·PDU로 나눠 보여 준다 (심의·monday 분류는 ETC 그대로).
 *  - monday 보드·심의 PPT와 비교해서 고른 줄만 반영 (CisCompare), 전체 엑셀 내려받기.
 */
const CIS_OK = /^Q4\w{2}-\w+$/;
const EMPTY = { name: '', cis_code: '', category: '', subtype: '', vendor: '', usage: '', verify: '', customer_name: '' };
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
const NEW_VENDOR = '__new__';
const SUB_LABEL = Object.fromEntries(ETC_SUBTYPES);
const absentId = (a) => `${a.key.toUpperCase()}|${a.vendor || ''}`;
const label = (p) => p.unit_name || p.name;   // DISK·메모리는 단위를 붙여 보여 줌
// 표기만 다른 이름 찾기 (서버 master_edit.same_name 과 같은 규칙)
const sameName = (v) => (v || '').toUpperCase().replace(/PLUS/g, '+').replace(/[\s\-_]/g, '').replace(/(\d)(GB|TB)$/, '$1');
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

  const [sub, setSub] = useState('');           // ETC 세부 구분
  const [vendors, setVendors] = useState([]);   // 등록된 벤더 (제조사 목록 + CIS 품목)
  const [groups, setGroups] = useState([]);     // 표기가 갈라진 벤더
  const [unify, setUnify] = useState(false);
  const [fill, setFill] = useState(null);       // PPT 일괄 비교 결과 { rows, unresolved }
  const [showAbsent, setShowAbsent] = useState(true);

  // PPT 비교는 파일을 읽느라 걸릴 수 있어 목록을 먼저 보여 주고 뒤에서 확인한다
  const loadFill = () => apiJson('/api/reviews/master/codes/fillable/').then(setFill).catch(() => setFill({ rows: [], unresolved: [], failed: true }));
  const load = () => {
    loadFill();
    return apiJson('/api/reviews/master/?missing=1').then(d => {
      setCodes(d.codes); setAbsent(d.missing_codes || []); setVendors(d.vendors || []); setGroups(d.vendor_groups || []);
    }).catch(err => showToast(err.message, 'error'));
  };
  const reload = () => { setFill(null); load(); };
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // 공통 줄은 비어 있어도 벤더별 줄에 코드가 있으면 확인할 것이 아니다 (필요한 벤더가 빠졌으면 '품목 없음'으로 따로 나옴)
  const byVendor = useMemo(() => new Set((codes || []).filter(p => p.vendor && CIS_OK.test(p.cis_code.trim())).map(p => p.key.toUpperCase())), [codes]);
  const covered = (p) => !p.vendor && !p.usage && !p.cis_code.trim() && byVendor.has(p.key.toUpperCase());
  const needsCode = (p) => !CIS_OK.test(p.cis_code.trim()) && !covered(p);
  const missing = (codes || []).filter(needsCode).length + absent.length;
  const hit = (words) => !q || words.join(' ').toLowerCase().includes(q.toLowerCase());
  const inCat = (p) => (cat === 'all' || (p.category || '') === cat) && (cat !== 'etc' || !sub || p.subtype === sub);
  const shownAbsent = showAbsent || onlyMissing
    ? absent.filter(a => inCat(a) && hit([a.name, a.unit_name, a.spec, a.vendor, a.key, ...a.cases.map(c => c.title)])) : [];
  const reasonOf = useMemo(() => Object.fromEntries((fill?.unresolved || []).map(u => [absentId(u), u.reason])), [fill]);
  const fillable = fill?.rows?.length || 0;
  const catCount = useMemo(() => (codes || []).reduce((m, p) => ({ ...m, [p.category || '']: (m[p.category || ''] || 0) + 1 }), {}), [codes]);
  const subCount = useMemo(() => (codes || []).filter(p => p.category === 'etc').reduce((m, p) => ({ ...m, [p.subtype]: (m[p.subtype] || 0) + 1 }), {}), [codes]);
  const shown = (codes || []).filter(p => hit([p.name, p.unit_name, p.spec, p.vendor, SUB_LABEL[p.subtype], p.key, p.cis_code, p.source_note, p.customer_name])
    && (!onlyMissing || needsCode(p)) && inCat(p));
  // 입력하는 동안 알려 줄 것: 표기만 다른 같은 품목 / 같은 CIS 코드를 쓰는 다른 품목
  const others = edit ? (codes || []).filter(p => p.id !== edit.id) : [];
  const editVendor = edit ? (edit.vendor === NEW_VENDOR ? edit.newVendor || '' : edit.vendor) : '';
  const twin = edit?.name ? others.find(p => sameName(p.name) === sameName(edit.name) && (p.vendor || '') === editVendor && (p.usage || '') === (edit.usage || '')) : null;
  const sameCis = edit?.cis_code && CIS_OK.test(edit.cis_code.trim()) ? others.filter(p => p.cis_code.trim() === edit.cis_code.trim()) : [];
  const fillCategory = () => apiJson('/api/reviews/master/codes/fill-category/', jsonBody('POST', {}))
    .then(d => { setCodes(d.codes); showToast(d.filled ? `${d.filled}개 품목에 분류를 채웠습니다. 맞지 않으면 품목별로 고쳐 주세요.` : '이름으로 분류를 알 수 있는 품목이 없습니다.'); })
    .catch(err => showToast(err.message, 'error'));

  const save = () => {
    setBusy(true);
    const { id, newVendor, ...payload } = edit;
    if (payload.vendor === NEW_VENDOR) { payload.vendor = (newVendor || '').trim(); payload.vendor_new = true; }
    const req = id ? apiJson(`/api/reviews/master/codes/${id}/`, jsonBody('PUT', payload))
      : apiJson('/api/reviews/master/codes/', jsonBody('POST', payload));
    req.then(p => {
      setCodes(cs => (id ? cs.map(x => (x.id === p.id ? p : x)) : [...cs, p].sort((a, b) => a.name.localeCompare(b.name))));
      setEdit(null);
      const fixed = payload.vendor && p.vendor !== payload.vendor ? ` 벤더 '${payload.vendor}'은(는) 등록된 표기 '${p.vendor}'(으)로 저장했습니다.` : '';
      showToast((id ? 'CIS 코드를 저장했습니다.' : `'${label(p)}' 품목을 추가했습니다.`) + fixed);
      reload();
    }).catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };
  const keys = (e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEdit(null); };
  const del = (p) => askDelete({
    title: 'CIS 코드 품목 삭제', target: `${label(p)} (${p.cis_code || '코드 없음'})`,
    url: `/api/reviews/master/codes/${p.id}/`,
    warnings: ['이 품목을 쓰는 PPT·배포용 엑셀에는 CIS 코드가 \'확인필요\'로 나옵니다.',
      '변경 이력에는 남고, 매크로 엑셀을 다시 가져와도 되살아나지 않습니다.'],
    onDone: () => { setCodes(cs => cs.filter(x => x.id !== p.id)); showToast('품목을 삭제했습니다.'); },
  });

  if (!codes) return <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;

  const catCell = (p) => (p.category === 'etc' && p.subtype
    ? <>ETC <span className="ml-0.5 px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">{SUB_LABEL[p.subtype]}</span></>
    : CAT_LABEL[p.category] || <span className="text-slate-300">-</span>);
  const put = (patch) => setEdit(s => ({ ...s, ...patch }));
  const vendorOptions = edit?.vendor && edit.vendor !== NEW_VENDOR && !vendors.includes(edit.vendor) ? [edit.vendor, ...vendors] : vendors;
  const editRow = (
    <tr className="border-t border-slate-100 bg-blue-50/40 align-top">
      <td className="px-3 py-1.5 space-y-1"><select aria-label="분류" className={cell} value={edit?.category || ''} onChange={e => put({ category: e.target.value })}>
        <option value="">-</option>{CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {edit?.category === 'etc' && <select aria-label="ETC 구분" className={cell} value={edit.subtype || ''} onChange={e => put({ subtype: e.target.value })}>
          <option value="">구분 자동</option>{ETC_SUBTYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}</td>
      <td className="px-3 py-1.5" colSpan={2}><input autoFocus aria-label="품목" className={cell} value={edit?.name || ''} placeholder="품목 (예: R670, SSD 480GB)" onKeyDown={keys}
        onChange={e => put({ name: e.target.value })} />
        {twin && <div className="mt-1 text-xs text-rose-600">이미 있는 품목입니다: {label(twin)}{twin.vendor && ` (${twin.vendor})`} {twin.cis_code}</div>}</td>
      <td className="px-3 py-1.5 space-y-1"><select aria-label="벤더" className={cell} value={edit?.vendor || ''} title="DISK·메모리처럼 벤더마다 CIS가 다르면 고릅니다" onChange={e => put({ vendor: e.target.value })}>
        <option value="">공통</option>{vendorOptions.map(v => <option key={v} value={v}>{v}</option>)}<option value={NEW_VENDOR}>+ 새 벤더 등록</option></select>
        {edit?.vendor === NEW_VENDOR && <input aria-label="새 벤더" className={cell} value={edit.newVendor || ''} placeholder="새 벤더 이름" onKeyDown={keys} onChange={e => put({ newVendor: e.target.value })} />}</td>
      <td className="px-3 py-1.5"><select aria-label="용도" className={cell} value={edit?.usage || ''} title="같은 용량이라도 서버용과 스토리지용 CIS가 다르면 나눠 등록"
        onChange={e => put({ usage: e.target.value })}>{USAGE.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td className="px-3 py-1.5"><input aria-label="CIS 코드" className={`${cell} font-mono`} value={edit?.cis_code || ''} placeholder="Q430-000000" onKeyDown={keys}
        onChange={e => put({ cis_code: e.target.value })} />
        {sameCis.length > 0 && <div className="mt-1 text-xs text-amber-700">같은 코드를 쓰는 품목: {sameCis.map(label).join(', ')}</div>}</td>
      <td className="px-3 py-1.5"><select aria-label="확인 상태" className={cell} value={edit?.verify || ''}
        onChange={e => put({ verify: e.target.value })}>{VERIFY.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td className="px-3 py-1.5"><input aria-label="고객사 등록명" className={cell} value={edit?.customer_name || ''} placeholder="고객사에 등록된 이름" onKeyDown={keys}
        onChange={e => put({ customer_name: e.target.value })} /></td>
      <td /><td />
      <td className="px-3 py-1.5 text-right whitespace-nowrap">
        <button onClick={save} disabled={busy || !!twin || (edit?.vendor === NEW_VENDOR && !edit.newVendor?.trim())} className="text-blue-600 hover:underline disabled:opacity-40 text-xs font-bold mr-2 inline-flex items-center gap-1">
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
        <button onClick={() => setCompare({ mode: 'ppt' })} className={btnGhost} title="심의건 하나 또는 새 PPT 파일을 골라 비용 표의 CIS CODE와 비교"><FileText size={14} /> PPT의 CIS 가져오기</button>
        <button onClick={() => setUnify(true)} className={btnGhost} title="PURE·PURESTORAGE·퓨어처럼 갈라진 벤더 표기를 하나로 합치기"><Tags size={14} /> 벤더 정리
          {groups.length > 0 && <span className="px-1.5 rounded-full bg-amber-100 text-amber-700 text-xs">{groups.length}</span>}</button>
        <a download href={`${API_BASE_URL}/api/reviews/master/codes/excel/`} className={btnGhost}><Download size={14} /> 엑셀 내려받기</a>
        <button onClick={() => setHistory({ title: '품목 CIS 코드 전체' })} className={btnGhost}><Clock size={14} /> 전체 변경 이력</button>
        <button onClick={() => setEdit({ ...EMPTY })} disabled={edit && !edit.id} className={btnPrimary}><Plus size={14} /> 새 품목</button>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm flex flex-col min-h-0 flex-1">
        <div className="p-4 border-b border-slate-100 flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[200px]">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="품목, Spec, 벤더, CIS 코드 검색" className={`${input} pl-8 py-1.5`} />
          </div>
          <label className="text-sm text-slate-600 flex items-center gap-1.5">
            <input type="checkbox" checked={onlyMissing} onChange={e => setOnlyMissing(e.target.checked)} /> 확인 필요만
          </label>
          <div className="w-full flex flex-wrap items-center gap-1.5 text-xs">
            {[['all', '전체', codes.length], ...CATEGORIES.map(([k, l]) => [k, l, catCount[k] || 0]), ['', '분류 없음', catCount[''] || 0]]
              .filter(([k, , n]) => k === 'all' || n > 0).map(([k, l, n]) => (
                <button key={k || 'none'} onClick={() => { setCat(k); setSub(''); }}
                  className={`px-2.5 py-1 rounded-full border ${cat === k ? 'bg-violet-600 border-violet-600 text-white' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l} {n}</button>))}
            {catCount[''] > 0 && <button onClick={fillCategory} className="ml-1 text-violet-600 hover:underline inline-flex items-center gap-1" title="선택 목록·이름으로 분류를 추측해 채웁니다 (변경 이력에 남음)"><Wand2 size={12} /> 분류 자동 채우기</button>}
          </div>
          {cat === 'etc' && (
            <div className="w-full flex flex-wrap items-center gap-1.5 text-xs pl-3 border-l-2 border-violet-200">
              {[['', 'ETC 전체', catCount.etc || 0], ...ETC_SUBTYPES.map(([k, l]) => [k, l, subCount[k] || 0])].filter(([k, , n]) => !k || n > 0).map(([k, l, n]) => (
                <button key={k || 'all'} onClick={() => setSub(k)}
                  className={`px-2.5 py-1 rounded-full border ${sub === k ? 'bg-violet-100 border-violet-300 text-violet-700 font-medium' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l} {n}</button>))}
            </div>)}
        </div>
        {(absent.length > 0 || fillable > 0) && (
          <div className="px-4 py-2.5 bg-amber-50 border-b border-amber-100 text-sm text-amber-800 flex flex-wrap items-center gap-2">
            <AlertTriangle size={14} />
            <span>심의건에서 쓰는데 등록되지 않은 품목 <b>{absent.length}개</b></span>
            <span className="text-amber-700">{!fill ? '· 심의 PPT에서 채울 수 있는지 확인하는 중…'
              : fill.failed ? '· 심의 PPT를 확인하지 못했습니다. 새로고침해 주세요.'
                : fillable > 0 ? `· 심의 PPT에서 찾은 코드 ${fillable}건`
                  : '· 심의 PPT에서 더 채울 코드가 없습니다. 고객사에서 받은 코드를 입력하거나 monday와 비교해 주세요.'}</span>
            {fillable > 0 && <button onClick={() => setCompare({ mode: 'all' })} className="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold inline-flex items-center gap-1"><FileText size={12} /> 한 번에 채우기</button>}
            {absent.length > 0 && !onlyMissing && <button onClick={() => setShowAbsent(v => !v)} className="ml-auto text-xs text-amber-800 underline">{showAbsent ? '목록 접기' : '목록 펴기'}</button>}
          </div>
        )}
        <div className="overflow-y-auto flex-1">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-500 text-xs sticky top-0">
              <tr><th className="text-left px-3 py-2 w-32">분류</th><th className="text-left px-3 py-2 w-1/5">품목</th><th className="text-left px-3 py-2" title="CPU·GPU 사양, 모델별 Spec 등 기준정보에서 자동으로 가져옵니다">Spec</th><th className="text-left px-3 py-2 w-36" title="같은 품목이라도 벤더마다 CIS가 다를 때. 비우면 공통">벤더</th>
                <th className="text-left px-3 py-2 w-24" title="서버용과 스토리지용 CIS가 다를 때. 비우면 공통">용도</th><th className="text-left px-3 py-2 w-40">CIS 코드</th>
                <th className="text-left px-3 py-2 w-28">확인 상태</th><th className="text-left px-3 py-2 w-36" title="고객사에 등록된 이름. 우리 분류와 달라도 분류는 바꾸지 않습니다">고객사 등록명</th>
                <th className="text-left px-3 py-2 w-48">출처·기준일</th><th className="text-left px-3 py-2 w-36">최근 수정</th><th className="w-28" /></tr>
            </thead>
            <tbody>
              {edit && !edit.id && editRow}
              {shownAbsent.map(a => (
                <tr key={`absent-${absentId(a)}`} className="border-t border-slate-50 bg-amber-50/50 hover:bg-amber-50">
                  <td className="px-3 py-2 text-xs text-slate-500">{catCell(a)}</td>
                  <td className="px-3 py-2 font-medium text-slate-800">{label(a)}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{a.spec}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{a.vendor}</td>
                  <td />
                  <td className="px-3 py-2"><span className="text-amber-600 flex items-center gap-1" title="등록된 품목이 없어 PPT·배포용 엑셀에 '확인필요'로 나옵니다."><AlertTriangle size={12} /> 품목 없음</span></td>
                  <td /><td />
                  <td className="px-3 py-2 text-xs text-slate-500">{!fill ? <span className="text-slate-300">확인 중</span> : fill.failed ? '' : reasonOf[absentId(a)] || <span className="text-emerald-700">PPT에서 코드 찾음</span>}</td>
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
                  <td className="px-3 py-2 text-xs text-slate-500">{catCell(p)}</td>
                  <td className="px-3 py-2 font-medium text-slate-800">{label(p)}
                    {MONDAY_STYLE[p.monday_status] && <span className={`ml-1.5 text-[10px] px-1.5 py-0.5 rounded-full ${MONDAY_STYLE[p.monday_status]}`} title="monday 보드 상태">{p.monday_status}</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{p.spec || <span className="text-slate-300">-</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.vendor || <span className="text-slate-300" title="공통 (벤더 줄이 없을 때 씀)">공통</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.usage ? USAGE_LABEL[p.usage] : <span className="text-slate-300">공통</span>}</td>
                  <td className="px-3 py-2 font-mono">
                    {CIS_OK.test(p.cis_code.trim()) ? p.cis_code
                      : covered(p) ? <span className="text-xs text-slate-400 font-sans" title="이 품목은 벤더마다 CIS 코드가 다릅니다. 아래 벤더별 줄의 코드를 씁니다.">벤더별 코드 사용</span>
                      : <span className="text-amber-600 flex items-center gap-1"><AlertTriangle size={12} /> {p.cis_code || '없음'}</span>}
                  </td>
                  <td className="px-3 py-2">{verifyOf(p) && !covered(p) && <span className={`text-[11px] px-2 py-0.5 rounded-full whitespace-nowrap ${verifyOf(p)[1]}`}>{verifyOf(p)[0]}</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">{p.customer_name}</td>
                  <td className="px-3 py-2 text-xs" title={p.source_note || ''}>
                    {p.source ? <><span className={`px-1.5 py-0.5 rounded-full ${SOURCE_STYLE[p.source]}`}>{p.source_label}</span>
                      {p.source_date && <span className="ml-1 text-slate-400">{p.source_date}</span>}</>
                      : <span className="text-slate-300" title="출처를 기록하기 전에 넣은 코드">-</span>}</td>
                  <td className="px-3 py-2 text-xs text-slate-400">{fmtDateTime(p.updated_at)}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap space-x-1">
                    <button title="수정" onClick={() => setEdit({ id: p.id, name: p.name, cis_code: p.cis_code, category: p.category, subtype: p.subtype_auto ? '' : p.subtype, vendor: p.vendor, usage: p.usage, verify: p.verify, customer_name: p.customer_name })} className="p-1 text-slate-400 hover:text-blue-600"><Pencil size={14} /></button>
                    <button title="변경 이력" onClick={() => setHistory({ id: p.id, title: label(p) })} className="p-1 text-slate-400 hover:text-blue-600"><Clock size={14} /></button>
                    <button title="삭제" onClick={() => del(p)} className="p-1 text-slate-400 hover:text-red-600"><Trash2 size={14} /></button>
                  </td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      </div>
      {compare && <CisCompare mode={compare.mode} initialCase={compare.caseId} showToast={showToast} onClose={() => setCompare(null)}
        onApplied={(cs) => { setCodes(cs); setCompare(null); reload(); }} />}
      {unify && <VendorUnify groups={groups} vendors={vendors} codes={codes} showToast={showToast} onClose={() => setUnify(false)}
        onDone={(d) => { setCodes(d.codes); setVendors(d.vendors); setGroups(d.vendor_groups); reload(); }} />}
      {history && <MasterHistory kind="codes" id={history.id} title={history.title} showToast={showToast} onClose={() => setHistory(null)} />}
    </div>
  );
}
