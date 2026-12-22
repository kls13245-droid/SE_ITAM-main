import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CloudDownload, FileSpreadsheet, Loader2, Search } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, fmtDateTime, input } from './masterUi';
import PjtImport from './PjtImport';

/*
 * PJT 코드 (기준정보 탭)
 *  - 원본은 monday. '프로젝트 코드' 보드(정한 그룹만, 기본 2026년 매출)와 '고객사 코드' 보드를 가져와 보여 주기만 한다.
 *  - 관리자만 'monday에서 가져오기'를 누를 수 있다 (서버도 관리자만 허용). 버튼 한 번에 두 보드를 같이 가져온다.
 *  - monday API를 쓸 수 없으면 관리자가 '엑셀로 넣기'로 monday 내보내기 파일을 올린다 (PjtImport).
 *  - PJT 코드 화면: PJT 코드 / 고객사 / 사이트 / 라인 … 사이트는 PJT의 고객사+라인으로 고객사 코드 표에서 찾는다.
 *    고객사 코드 표에 없으면 '없음', 같은 코드가 여러 사이트에 있으면 후보를 모두 보여 준다.
 *  - 고객사 코드 화면: monday '고객사 코드' 보드 그대로 + 그 코드를 쓰는 PJT 코드 수.
 *  - 사업장 화면: monday '사업장' 보드(사업장 이름 → 사이트 코드). PJT 화면의 사이트 옆에 사업장 이름을 붙인다.
 */
const PAGE = 300;
const th = 'px-3 py-2 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
const td = 'px-3 py-1.5 text-sm text-slate-700 whitespace-nowrap';
const mono = `${td} font-mono`;
const warn = 'text-amber-700 bg-amber-50 rounded px-1.5 py-0.5';
const SITE_FILTERS = [['all', '사이트: 전체'], ['ok', '사이트 연결됨'], ['multi', '사이트 여러 개'], ['none', '사이트 없음']];

const match = (words, values) => words.every(w => values.join(' ').toLowerCase().includes(w));
const toWords = (q) => q.trim().toLowerCase().split(/\s+/).filter(Boolean);

function SiteCell({ c }) {
  if (c.site_status === 'ok') {
    const names = c.site_offices.map(o => o.name);
    return (
      <span title={c.site_offices.map(o => `${o.name}${o.description ? ` (${o.description})` : ''}`).join('\n')}>
        <span className="font-mono">{c.site}</span>
        {names.length > 0 && <span className="text-xs text-slate-500 ml-1.5">{names[0]}{names.length > 1 ? ` 외 ${names.length - 1}` : ''}</span>}
      </span>
    );
  }
  if (c.site_status === 'multi') {
    return <span className={`${warn} font-mono`} title={`고객사 코드 보드에 ${c.customer_line}가 사이트 ${c.sites.length}개로 있습니다`}>{c.sites.join(' · ')}</span>;
  }
  return <span className={warn} title={c.customer ? `고객사 코드 보드에 ${c.customer_line}가 없습니다` : 'PJT 코드 형식이 맞지 않아 찾을 수 없습니다'}>없음</span>;
}

function ShowMore({ total, limit, onMore }) {
  if (total <= limit) return null;
  return (
    <div className="p-3 text-center border-t border-slate-100">
      <button className={btnGhost} onClick={onMore}>더 보기 ({(total - limit).toLocaleString()}건 남음)</button>
    </div>
  );
}

export default function PjtCodes({ showToast, initialView = 'pjt', initialQ = '' }) {
  const [view, setView] = useState(initialView);
  const [data, setData] = useState(null);
  const [customers, setCustomers] = useState(null);
  const [offices, setOffices] = useState(null);
  const [q, setQ] = useState(initialQ);
  const [type, setType] = useState('all');
  const [siteFilter, setSiteFilter] = useState('all');
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [showGone, setShowGone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [importing, setImporting] = useState(false);

  const load = (gone = showGone) => Promise.all([
    apiJson(`/api/core/pjt-codes/?active=${gone ? 0 : 1}`).then(setData),
    apiJson(`/api/core/customer-codes/?active=${gone ? 0 : 1}`).then(d => setCustomers(d.codes)),
    apiJson(`/api/core/site-offices/?active=${gone ? 0 : 1}`).then(d => setOffices(d.offices)),
  ]).catch(err => showToast(err.message, 'error'));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // 조건을 바꾸면 처음 300건부터 다시 보여 준다
  const reset = (fn) => (v) => { setLimit(PAGE); fn(v); };

  const sync = () => {
    setBusy(true);
    apiJson('/api/core/pjt-codes/sync/', jsonBody('POST', {}))
      .then(({ sync: s }) => {
        const part = (label, r) => (r?.ok ? `${label} ${r.total}건 (추가 ${r.created} · 바뀜 ${r.updated} · 사라짐 ${r.deactivated})` : `${label} 실패: ${r?.message}`);
        const failed = !s.pjt?.ok || !s.cust?.ok || !s.prod?.ok;
        showToast(`monday에서 가져왔습니다. ${part('PJT 코드', s.pjt)} / ${part('고객사 코드', s.cust)} / ${part('제품 버전', s.prod)}`, failed ? 'error' : undefined);
        return load();
      })
      .catch(err => { showToast(err.message, 'error'); load(); })
      .finally(() => setBusy(false));
  };

  const codes = useMemo(() => data?.codes || [], [data]);
  const types = useMemo(() => {
    const m = {};
    codes.forEach(c => { const k = c.code_type || '(없음)'; m[k] = (m[k] || 0) + 1; });
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [codes]);
  const siteCount = useMemo(() => codes.reduce((m, c) => ({ ...m, [c.site_status]: (m[c.site_status] || 0) + 1 }), {}), [codes]);
  const shownPjt = useMemo(() => {
    const words = toWords(q);
    return codes.filter(c => (type === 'all' || (c.code_type || '(없음)') === type)
      && (siteFilter === 'all' || c.site_status === siteFilter)
      && (!onlyIssues || c.issues.length)
      && match(words, [c.code, c.customer, c.sites.join(' '), c.site_offices.map(o => o.name).join(' '), c.line, c.customer_line, c.product + c.version, c.monday_group, c.code_type]));
  }, [codes, q, type, siteFilter, onlyIssues]);
  const shownCust = useMemo(() => {
    const words = toWords(q);
    return (customers || []).filter(c => (!onlyIssues || c.issues.length)
      && match(words, [c.code, c.customer, c.line, c.site, c.customer_group, c.description]));
  }, [customers, q, onlyIssues]);
  const shownOffices = useMemo(() => {
    const words = toWords(q);
    return (offices || []).filter(o => (!onlyIssues || o.issues.length) && match(words, [o.name, o.site, o.description]));
  }, [offices, q, onlyIssues]);

  if (!data || !customers || !offices) return <div className="flex items-center text-slate-500 text-sm"><Loader2 className="animate-spin mr-2" size={16} /> 불러오는 중...</div>;
  const failed = ['pjt', 'cust', 'site'].map(k => data.last_sync[k]).filter(s => s && !s.ok);
  const lastOk = [data.last_ok_sync.pjt, data.last_ok_sync.cust, data.last_ok_sync.site].filter(Boolean).sort((a, b) => (a.started_at < b.started_at ? 1 : -1))[0];
  const board = (id, label) => <a className="text-blue-600 hover:underline" target="_blank" rel="noreferrer" href={`https://mirero-company.monday.com/boards/${id}`}>{label}</a>;
  const shownCount = { pjt: shownPjt.length, cust: shownCust.length, site: shownOffices.length }[view];

  return (
    <div className="flex flex-col min-w-0 gap-4">
      <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap items-center gap-4 justify-between">
        <div className="text-sm text-slate-600 space-y-1">
          <div>
            원본: monday {board(data.board_id, '프로젝트 코드')} 보드 ({data.groups.length ? data.groups.join(', ') : '전체 그룹'})
            {' '}<b className="text-slate-800">{codes.length.toLocaleString()}</b>건 ·
            {' '}{board(data.customer_board_id, '고객사 코드')} 보드 <b className="text-slate-800">{customers.length.toLocaleString()}</b>건 ·
            {' '}사업장 <b className="text-slate-800">{offices.length.toLocaleString()}</b>건
          </div>
          <div className="text-xs text-slate-500">
            {lastOk ? <>마지막으로 가져온 시각 {fmtDateTime(lastOk.started_at)} ({lastOk.started_by || '-'})</> : '아직 monday에서 가져온 적이 없습니다.'}
          </div>
          {failed.map(s => (
            <div key={s.id} className="text-xs text-red-600 flex items-start gap-1"><AlertTriangle size={14} className="mt-0.5 shrink-0" />
              {fmtDateTime(s.started_at)} {{ pjt: 'PJT 코드', cust: '고객사 코드', site: '사업장' }[s.kind]} 가져오기 실패: {s.message}</div>
          ))}
        </div>
        {data.can_sync ? (
          <div className="flex flex-col items-end gap-1">
            <div className="flex gap-2">
              <button className={btnGhost} onClick={() => setImporting(true)} disabled={busy}>
                <FileSpreadsheet size={16} /> 엑셀로 넣기
              </button>
              <button className={btnPrimary} onClick={sync} disabled={busy || !data.configured}
                title={data.configured ? '' : '서버에 monday 토큰이 없어 쓸 수 없습니다. 엑셀로 넣기를 쓰세요.'}>
                {busy ? <Loader2 size={16} className="animate-spin" /> : <CloudDownload size={16} />} monday에서 가져오기
              </button>
            </div>
            {!data.configured && <span className="text-xs text-amber-700">서버에 monday 토큰이 없어 '엑셀로 넣기'만 쓸 수 있습니다.</span>}
          </div>
        ) : (
          <span className="text-xs text-slate-400">monday에서 가져오기·엑셀로 넣기는 관리자만 할 수 있습니다.</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex bg-white border border-slate-200 rounded-lg p-1">
          {[['pjt', `PJT 코드 (${codes.length})`], ['cust', `고객사 코드 (${customers.length})`], ['site', `사업장 (${offices.length})`]].map(([k, label]) => (
            <button key={k} onClick={() => reset(setView)(k)}
              className={`px-3 py-1 rounded-md text-sm ${view === k ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
          ))}
        </div>
        <div className="relative w-72">
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
          <input className={`${input} pl-9`} placeholder={{ pjt: '코드·고객사·사이트·사업장·라인·제품 검색', cust: '코드·고객사·사이트·라인 검색', site: '사업장·사이트·설명 검색' }[view]}
            value={q} onChange={e => reset(setQ)(e.target.value)} />
        </div>
        {view === 'pjt' && (
          <>
            <select className="border border-slate-200 rounded-lg px-3 py-2 text-sm bg-white" value={siteFilter} onChange={e => reset(setSiteFilter)(e.target.value)}>
              {SITE_FILTERS.map(([k, label]) => <option key={k} value={k}>{label}{k !== 'all' ? ` (${siteCount[k] || 0})` : ''}</option>)}
            </select>
            <select className="border border-slate-200 rounded-lg px-3 py-2 text-sm bg-white" value={type} onChange={e => reset(setType)(e.target.value)}>
              <option value="all">코드 구분: 전체</option>
              {types.map(([k, n]) => <option key={k} value={k}>{k} ({n})</option>)}
            </select>
          </>
        )}
        <label className="flex items-center gap-1.5 text-sm text-slate-600"><input type="checkbox" checked={onlyIssues} onChange={e => reset(setOnlyIssues)(e.target.checked)} /> 확인할 점만</label>
        <label className="flex items-center gap-1.5 text-sm text-slate-600"><input type="checkbox" checked={showGone}
          onChange={e => { reset(setShowGone)(e.target.checked); load(e.target.checked); }} /> monday에서 사라진 코드도</label>
        <span className="text-xs text-slate-400 ml-auto">{shownCount.toLocaleString()}건</span>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        {view === 'pjt' ? (
          <table className="min-w-full">
            <thead className="bg-slate-50 border-b border-slate-200">
              <tr>
                <th className={th}>PJT 코드</th><th className={th}>고객사</th><th className={th}>사이트</th><th className={th}>라인</th>
                <th className={th}>제품</th><th className={th}>버전</th><th className={th}>구분</th><th className={th}>연도</th>
                <th className={th}>코드 구분</th><th className={th}>monday 그룹</th><th className={th}>상태</th><th className={th}>확인할 점</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {shownPjt.slice(0, limit).map(c => (
                <tr key={c.id} className={c.is_active ? 'hover:bg-slate-50' : 'bg-slate-50 text-slate-400'}>
                  <td className={mono} title={c.raw_name !== c.code ? `monday 원래 이름: ${JSON.stringify(c.raw_name)}` : ''}>{c.code}</td>
                  <td className={mono}>{c.customer}</td>
                  <td className={td}><SiteCell c={c} /></td>
                  <td className={mono}>{c.line}</td>
                  <td className={mono}>{c.product}</td>
                  <td className={mono}>{c.version}</td>
                  <td className={mono}>{c.suffix}</td>
                  <td className={td}>{c.sales_year}</td>
                  <td className={td}>{c.code_type}</td>
                  <td className={td}>{c.monday_group}</td>
                  <td className={td}>{c.is_active ? c.monday_status : 'monday에서 사라짐'}</td>
                  <td className={`${td} text-amber-700`}>{c.issues.join(', ')}</td>
                </tr>
              ))}
              {!shownPjt.length && (
                <tr><td colSpan={12} className="px-3 py-8 text-center text-sm text-slate-400">
                  {codes.length ? '조건에 맞는 코드가 없습니다.' : '코드가 없습니다. 관리자가 monday에서 가져오기를 눌러 주세요.'}
                </td></tr>
              )}
            </tbody>
          </table>
        ) : view === 'site' ? (
          <table className="min-w-full">
            <thead className="bg-slate-50 border-b border-slate-200">
              <tr>
                <th className={th}>사업장</th><th className={th}>사이트 (사업부)</th><th className={th}>설명</th>
                <th className={th}>PJT 코드 수</th><th className={th}>확인할 점</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {shownOffices.slice(0, limit).map(o => (
                <tr key={o.id} className={o.is_active ? 'hover:bg-slate-50' : 'bg-slate-50 text-slate-400'}>
                  <td className={td}>{o.name}</td>
                  <td className={mono}>{o.site}</td>
                  <td className={td}>{o.description}</td>
                  <td className={td}>{o.pjt_count || ''}</td>
                  <td className={`${td} text-amber-700`}>{o.issues.join(', ')}</td>
                </tr>
              ))}
              {!shownOffices.length && (
                <tr><td colSpan={5} className="px-3 py-8 text-center text-sm text-slate-400">
                  {offices.length ? '조건에 맞는 사업장이 없습니다.' : "사업장이 없습니다. 관리자가 '엑셀로 넣기'로 monday 사업장 보드를 올려 주세요."}
                </td></tr>
              )}
            </tbody>
          </table>
        ) : (
          <table className="min-w-full">
            <thead className="bg-slate-50 border-b border-slate-200">
              <tr>
                <th className={th}>고객사+라인</th><th className={th}>고객사</th><th className={th}>사이트</th><th className={th}>라인</th>
                <th className={th}>고객사 그룹</th><th className={th}>PJT 코드 수</th><th className={th}>설명</th><th className={th}>확인할 점</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {shownCust.slice(0, limit).map(c => (
                <tr key={c.id} className={c.is_active ? 'hover:bg-slate-50' : 'bg-slate-50 text-slate-400'}>
                  <td className={mono}>{c.code}</td>
                  <td className={mono}>{c.customer}</td>
                  <td className={mono}>{c.site}</td>
                  <td className={mono}>{c.line}</td>
                  <td className={mono}>{c.customer_group}</td>
                  <td className={td}>{c.pjt_count || ''}</td>
                  <td className={`${td} max-w-xs truncate`} title={c.description}>{c.description}</td>
                  <td className={`${td} text-amber-700`}>{c.issues.join(', ')}</td>
                </tr>
              ))}
              {!shownCust.length && (
                <tr><td colSpan={8} className="px-3 py-8 text-center text-sm text-slate-400">
                  {customers.length ? '조건에 맞는 코드가 없습니다.' : '코드가 없습니다. 관리자가 monday에서 가져오기를 눌러 주세요.'}
                </td></tr>
              )}
            </tbody>
          </table>
        )}
        <ShowMore total={shownCount} limit={limit} onMore={() => setLimit(l => l + PAGE)} />
      </div>
      {importing && <PjtImport showToast={showToast} onClose={() => setImporting(false)} onApplied={() => load()} />}
    </div>
  );
}
