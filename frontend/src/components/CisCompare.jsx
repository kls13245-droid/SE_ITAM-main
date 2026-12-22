import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, ExternalLink, FileUp, Loader2, RefreshCw, X } from 'lucide-react';
import { apiFetch, apiJson, jsonBody } from '../api/client';
import { CATEGORIES, btnGhost, btnPrimary, input } from './masterUi';

/*
 * CIS 코드 갱신: 바깥 자료와 ITAMS 품목 CIS 코드를 비교하고, 고른 줄만 반영한다.
 *  - mode 'monday': monday 'SE파트 - CIS코드 관리' 보드 (엑셀로 내보낸 파일, 또는 서버에 토큰이 있으면 바로 읽기)
 *  - mode 'ppt'   : 심의 PPT 비용 표의 CIS CODE (심의건에 올린 원본 PPT 또는 새로 고른 PPT)
 *  - mode 'all'   : 원본 PPT가 있는 모든 심의건을 한 번에 비교 (채울 수 있는 줄만, 채울 수 없는 품목은 이유)
 * 반영한 품목에는 출처·기준일이 남고, 바뀐 내용은 변경 이력에 남는다.
 */
const CAT_LABEL = Object.fromEntries(CATEGORIES);
const ACTION = {
  same: ['같음', 'bg-slate-100 text-slate-500'],
  fill: ['비어 있음 → 채움', 'bg-emerald-100 text-emerald-700'],
  update: ['코드 다름', 'bg-amber-100 text-amber-700'],
  add: ['ITAMS에 없음 → 추가', 'bg-blue-100 text-blue-700'],
  conflict: ['같은 품목 여러 줄', 'bg-rose-100 text-rose-700'],
  nocode: ['코드 없음', 'bg-slate-100 text-slate-400'],
  badcode: ['CIS 형식 아님 · 제외', 'bg-slate-100 text-slate-400'],
};

async function postFile(url, fields) {
  const fd = new FormData();
  Object.entries(fields).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') fd.append(k, v); });
  const res = await apiFetch(url, { method: 'POST', body: fd });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error || `서버 오류 (${res.status})`);
  return data;
}

export default function CisCompare({ mode, initialCase = '', showToast, onClose, onApplied }) {
  const [info, setInfo] = useState(null);       // monday: { api, board_url }
  const [cases, setCases] = useState([]);       // ppt: 원본 PPT가 있는 심의건
  const [caseId, setCaseId] = useState(initialCase ? String(initialCase) : '');
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [rows, setRows] = useState([]);         // 비교표 (checked, category 고칠 수 있음)
  const [busy, setBusy] = useState(mode === 'all' || (mode === 'ppt' && !!initialCase));
  const [showSame, setShowSame] = useState(false);

  useEffect(() => {
    if (mode === 'all') {
      apiJson('/api/reviews/master/codes/fillable/').then(d => { setResult(d); setRows(d.rows.map(r => ({ ...r }))); })
        .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
      return;
    }
    if (mode === 'monday') apiJson('/api/reviews/master/codes/monday/?info=1').then(setInfo).catch(() => setInfo({ api: false }));
    else apiJson('/api/reviews/').then(d => setCases(d.items.filter(c => c.source_ppt_name))).catch(() => {});
    // '품목 없음' 줄에서 열면 그 심의건 PPT로 바로 비교
    if (mode === 'ppt' && initialCase) {
      postFile('/api/reviews/master/codes/ppt/', { case: initialCase })
        .then(d => { setResult(d); setRows(d.rows.map(r => ({ ...r }))); })
        .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
    }
  }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const take = (d) => { setResult(d); setRows(d.rows.map(r => ({ ...r }))); };
  const run = (how) => {
    setBusy(true);
    let req;
    if (mode === 'monday') setLastHow(how);
    if (mode === 'monday') req = how === 'api' ? apiJson('/api/reviews/master/codes/monday/') : postFile('/api/reviews/master/codes/monday/', { file });
    else req = postFile('/api/reviews/master/codes/ppt/', { case: caseId, file });
    req.then(take).catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  // monday 비교 결과를 엑셀로 (올린 파일 또는 바로 읽기를 다시 보내 서버가 엑셀로 만듦)
  const [lastHow, setLastHow] = useState('file');
  const downloadExcel = async () => {
    setBusy(true);
    try {
      let res;
      if (lastHow === 'api') res = await apiFetch('/api/reviews/master/codes/monday/?format=xlsx');
      else {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('format', 'xlsx');
        res = await apiFetch('/api/reviews/master/codes/monday/', { method: 'POST', body: fd });
      }
      if (!res.ok) throw new Error((await res.json().catch(() => null))?.error || `서버 오류 (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = `CIS_monday비교_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };

  const set = (i, patch) => setRows(rs => rs.map(r => (r.row === i ? { ...r, ...patch } : r)));
  // 반영하면 같은 품목 줄이 되는지: 있는 품목 id, 없으면 열쇠+벤더
  const target = (r) => (r.match ? r.match.id : r.key ? `${r.key.toUpperCase()}|${r.target_vendor || ''}` : null);
  const toggle = (r) => {
    const on = !r.checked;
    // 같은 ITAMS 품목은 한 줄만 고를 수 있게
    setRows(rs => rs.map(x => {
      if (x.row === r.row) return { ...x, checked: on };
      if (on && target(r) !== null && target(x) === target(r)) return { ...x, checked: false };
      return x;
    }));
  };
  const shown = useMemo(() => rows.filter(r => showSame || !(r.action === 'same' && !r.meta && !r.checked) && r.action !== 'nocode'), [rows, showSame]);
  const picked = rows.filter(r => r.checked);

  const apply = () => {
    setBusy(true);
    const payload = {
      source: mode === 'monday' ? 'monday' : 'ppt',
      source_note: mode === 'ppt' ? result.file_name : '',
      rows: picked.map(r => ({ match_id: r.match ? r.match.id : null, name: r.name, key: r.key || '', cis: r.cis, vendor: r.target_vendor || '',
        category: r.category, date: r.date || '', status: r.status || '', item_id: r.item_id || '', board_name: r.board_name || '', file_name: r.file_name || '' })),
    };
    apiJson('/api/reviews/master/codes/apply/', jsonBody('POST', payload)).then(d => {
      showToast(`반영했습니다. 추가 ${d.added} · 코드 변경 ${d.updated} · 분류·상태만 ${d.meta}`);
      onApplied(d.codes);
    }).catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  const title = mode === 'monday' ? 'monday 보드와 CIS 비교' : mode === 'all' ? '심의 PPT에서 한 번에 채우기' : '심의 PPT의 CIS 가져오기';
  // 화면 본문 안에서 열면 왼쪽 메뉴 밑에 깔리므로 body에 바로 띄운다
  return createPortal(
    <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-[70] p-4" onMouseDown={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col" onMouseDown={e => e.stopPropagation()}>
        <div className="p-5 border-b border-slate-100 flex justify-between items-start gap-4">
          <div>
            <h3 className="text-lg font-bold text-slate-800 flex items-center gap-2"><RefreshCw size={18} className="text-violet-500" /> {title}</h3>
            <p className="text-sm text-slate-500 mt-1">
              {mode === 'monday'
                ? <>회사 monday 보드의 CIS 코드와 ITAMS 품목을 이름으로 맞춰 봅니다. 고른 줄만 반영하고, 반영한 품목에는 <b>출처 monday·업데이트 날짜</b>가 남습니다.</>
                : <>심의 PPT 비용 표의 CIS CODE로 심의건의 <b>'CIS 확인'(품목 없음)</b>·빈 코드를 채웁니다. 반영한 품목에는 <b>출처 심의 PPT·파일 이름</b>이 남습니다.</>}
            </p>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 hover:bg-slate-100 p-2 rounded-full"><X size={20} /></button>
        </div>

        {mode !== 'all' && <div className="p-5 border-b border-slate-100 flex flex-wrap items-center gap-3 text-sm">
          {mode === 'monday' ? (<>
            {info?.api && <button onClick={() => run('api')} disabled={busy} className={btnPrimary}><RefreshCw size={14} /> monday에서 바로 읽기</button>}
            <span className="text-slate-500">보드에서 <b>⋯ → 내보내기 → 엑셀로 내보내기</b> 한 파일:</span>
            <input type="file" accept=".xlsx,.xls,.xlsm" onChange={e => setFile(e.target.files[0] || null)} className="text-sm" />
            <button onClick={() => run('file')} disabled={busy || !file} className={info?.api ? btnGhost : btnPrimary}><FileUp size={14} /> 올려서 비교</button>
            {info?.board_url && <a href={info.board_url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline inline-flex items-center gap-1 ml-auto">monday 보드 열기 <ExternalLink size={12} /></a>}
          </>) : (<>
            <select value={caseId} onChange={e => setCaseId(e.target.value)} className={`${input} py-1.5 w-auto min-w-[260px]`}>
              <option value="">심의건 고르기 (원본 PPT가 있는 것)</option>
              {cases.map(c => <option key={c.id} value={c.id}>{c.title} · {c.source_ppt_name}</option>)}
            </select>
            <span className="text-slate-400">또는 PPT 파일</span>
            <input type="file" accept=".pptx" onChange={e => setFile(e.target.files[0] || null)} className="text-sm" />
            <button onClick={() => run()} disabled={busy || (!caseId && !file)} className={btnPrimary}><RefreshCw size={14} /> 비교</button>
          </>)}
          {busy && <Loader2 size={16} className="animate-spin text-slate-400" />}
        </div>}

        <div className="overflow-y-auto flex-1">
          {!result ? (
            <div className="p-10 text-center text-sm text-slate-400">
              {mode === 'all' ? (busy ? '심의 PPT를 비교하는 중입니다…' : '비교하지 못했습니다. 다시 열어 주세요.') : mode === 'monday' ? 'monday 보드 파일을 올리면 비교표가 나옵니다.' : '심의건이나 PPT 파일을 고르고 비교를 눌러 주세요.'}
            </div>
          ) : (<>
            <div className="px-5 py-3 flex flex-wrap items-center gap-2 text-xs">
              {Object.entries(result.summary).map(([k, n]) => <span key={k} className={`px-2 py-0.5 rounded-full ${ACTION[k][1]}`}>{ACTION[k][0]} {n}</span>)}
              {mode === 'monday' && <button onClick={downloadExcel} disabled={busy} className="ml-2 text-blue-600 hover:underline inline-flex items-center gap-1"><Download size={12} /> 비교 결과 엑셀</button>}
              <label className="ml-auto text-slate-500 flex items-center gap-1"><input type="checkbox" checked={showSame} onChange={e => setShowSame(e.target.checked)} /> 같음·코드 없음도 보기</label>
            </div>
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-500 text-xs sticky top-0">
                <tr><th className="w-8" /><th className="text-left px-2 py-2">{mode === 'monday' ? 'monday 품목' : '품목 (심의건)'}</th>
                  <th className="text-left px-2 py-2">ITAMS 지금</th><th className="text-left px-2 py-2">{mode === 'monday' ? 'monday CIS' : 'PPT CIS'}</th>
                  <th className="text-left px-2 py-2 w-28">분류</th><th className="text-left px-2 py-2">{mode === 'monday' ? '상태·업데이트' : 'PPT 줄'}</th><th className="text-left px-2 py-2">비교</th></tr>
              </thead>
              <tbody>
                {shown.length === 0 && <tr><td colSpan={7} className="p-6 text-center text-slate-400">바꿀 줄이 없습니다. 모두 같습니다.</td></tr>}
                {shown.map(r => (
                  <tr key={r.row} className={`border-t border-slate-50 ${r.checked ? 'bg-blue-50/40' : ''}`}>
                    <td className="px-2 py-1.5 text-center"><input type="checkbox" checked={!!r.checked} disabled={r.action === 'nocode' || r.action === 'badcode'} onChange={() => toggle(r)} /></td>
                    <td className="px-2 py-1.5 font-medium text-slate-800">{r.unit_name || r.name}{r.vendor && <span className="text-xs text-slate-400 ml-1">{r.vendor}</span>}
                      {r.board_name && <div className="text-[11px] text-slate-400 font-normal">monday: {r.board_name}</div>}
                      {r.missing && <span className="ml-1 text-[10px] px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 font-normal" title={(r.cases || []).join(', ')}>심의건 CIS 확인</span>}
                      {r.loose && <span className="ml-1 text-[10px] px-1.5 py-0.5 rounded-full bg-rose-50 text-rose-600 font-normal" title={r.vendor_check ? '이 심의건은 여러 벤더가 같은 품목을 씁니다. PPT 줄이 이 벤더의 코드인지 보고 골라 주세요.' : '이름이 똑같지 않고 낱말만 겹칩니다. 맞는지 보고 골라 주세요.'}>{r.vendor_check ? '벤더 확인' : '이름 비슷 · 확인'}</span>}</td>
                    <td className="px-2 py-1.5 font-mono text-xs">{r.match ? <>{r.match.cis_code || <span className="text-amber-600">비어 있음</span>}<div className="text-[11px] text-slate-400 font-sans">{r.match.name}{r.match.vendor && ` · ${r.match.vendor}`}</div></>
                      : r.base ? <span className="font-sans text-[11px] text-slate-500">{r.target_vendor} 줄 없음<div className="text-slate-400">공통 {r.base.cis_code || '비어 있음'}</div></span>
                        : <span className="text-slate-400 font-sans">품목 없음</span>}</td>
                    <td className={`px-2 py-1.5 font-mono text-xs ${r.match && r.match.cis_code && r.cis !== r.match.cis_code ? 'text-amber-700 font-bold' : ''}`}>{r.cis || '-'}</td>
                    <td className="px-2 py-1.5">
                      <select value={r.category || ''} onChange={e => set(r.row, { category: e.target.value })} className="border border-slate-200 rounded px-1 py-0.5 text-xs w-full">
                        <option value="">-</option>{CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                      </select>
                      {r.match && r.match.category && r.match.category !== r.category && <div className="text-[11px] text-slate-400">지금 {CAT_LABEL[r.match.category]}</div>}
                    </td>
                    <td className="px-2 py-1.5 text-xs text-slate-500">{mode === 'monday' ? <>{r.status}{r.date && ` · ${r.date}`}{r.note && <div className="text-slate-400">{r.note}</div>}</> : <>{r.ppt_text}{r.case_title && <div className="text-slate-400">{r.case_title}</div>}</>}</td>
                    <td className="px-2 py-1.5"><span className={`text-[11px] px-1.5 py-0.5 rounded-full whitespace-nowrap ${ACTION[r.action][1]}`}>{r.vendor_add && r.action === 'add' ? `${r.target_vendor} 벤더 줄 추가` : ACTION[r.action][0]}{r.action === 'same' && r.meta ? ' (분류·상태만)' : ''}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {mode === 'monday' && result.only_itam?.length > 0 && (
              <details className="px-5 py-3 text-xs text-slate-500 border-t border-slate-100">
                <summary className="cursor-pointer">monday 보드에 없는 ITAMS 품목 {result.only_itam.length}개 (이름이 달라 못 맞춘 것일 수 있습니다)</summary>
                <div className="mt-2 flex flex-wrap gap-1">{result.only_itam.map(p => <span key={p.id} className="px-2 py-0.5 bg-slate-100 rounded">{p.name} {p.cis_code}</span>)}</div>
              </details>
            )}
            {mode === 'all' && result.unresolved?.length > 0 && (
              <details className="px-5 py-3 text-xs text-slate-500 border-t border-slate-100">
                <summary className="cursor-pointer">PPT로 채울 수 없는 품목 {result.unresolved.length}개 (고객사 코드 입력 또는 monday 비교 필요)</summary>
                <ul className="mt-2 space-y-1">{result.unresolved.map(u => <li key={`${u.key}|${u.vendor}`}><b className="text-slate-700">{u.name}{u.vendor && ` · ${u.vendor}`}</b> — {u.reason} ({u.cases.join(', ')})</li>)}</ul>
              </details>
            )}
            {mode === 'ppt' && result.ppt_only?.length > 0 && (
              <details className="px-5 py-3 text-xs text-slate-500 border-t border-slate-100">
                <summary className="cursor-pointer">PPT에만 있는 CIS 줄 {result.ppt_only.length}개 (심의건 품목과 이름이 맞지 않음)</summary>
                <div className="mt-2 flex flex-wrap gap-1">{result.ppt_only.map((p, i) => <span key={i} className="px-2 py-0.5 bg-slate-100 rounded">{p.text} {p.cis}</span>)}</div>
              </details>
            )}
          </>)}
        </div>

        <div className="p-4 border-t border-slate-100 flex items-center gap-3">
          <span className="text-xs text-slate-500 flex-1">{mode === 'monday' ? "'코드 다름'·'ITAMS에 없음'은" : "'벤더 확인'·'이름 비슷'·코드가 다른 줄은"} 기본으로 고르지 않았습니다. 확인한 뒤 골라 주세요. 같은 품목은 한 줄만 고를 수 있습니다.</span>
          <button onClick={onClose} className={btnGhost}>닫기</button>
          <button onClick={apply} disabled={busy || picked.length === 0} className={btnPrimary}>고른 {picked.length}줄 반영</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
