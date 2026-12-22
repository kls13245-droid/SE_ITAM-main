import { useRef, useState } from 'react';
import { AlertTriangle, Download, FileSpreadsheet, Loader2, X } from 'lucide-react';
import { API_BASE_URL, apiFetch } from '../api/client';
import { btnGhost, btnPrimary } from './masterUi';
import FileButton from './FileButton';

/*
 * 엑셀로 넣기 (관리자): monday API를 쓸 수 없을 때 PJT 코드·고객사 코드를 파일로 넣는다.
 *  - monday 보드 '엑셀로 내보내기' 파일을 그대로 올리면 된다 (그룹·머리글 반복·하위 아이템 처리). 직접 만든 표는 양식대로.
 *  - 파일을 고르면 먼저 검사 결과만 보여 주고, '반영'을 눌러야 저장한다.
 *  - PJT 코드: 파일에 있는 그룹 중 넣을 그룹을 고른다 (기본: 올해 매출 그룹이 있으면 그것만).
 *  - 파일에 없는 기존 코드는 그대로 둔다. 체크하면 '사라짐'으로 표시한다.
 */
const KIND_LABEL = { pjt: 'PJT 코드', cust: '고객사 코드', site: '사업장', prod: '제품 버전' };
const BOARD = { pjt: "'프로젝트 코드'", cust: "'고객사 코드'", site: "'사업장'", prod: "'제품 버전'" };
const th = 'px-2 py-1.5 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
const td = 'px-2 py-1 text-xs text-slate-700 whitespace-nowrap';

async function postImport(kind, file, { groups, deactivate, apply }) {
  const fd = new FormData();
  fd.append('file', file);
  if (groups) fd.append('groups', JSON.stringify(groups));
  if (deactivate) fd.append('deactivate', '1');
  if (apply) fd.append('apply', '1');
  const res = await apiFetch(`/api/core/import/${kind}/`, { method: 'POST', body: fd });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error || `서버 오류 (${res.status})`);
  return data;
}

export default function PjtImport({ initialKind = 'pjt', onClose, onApplied, showToast }) {
  const [kind, setKind] = useState(initialKind);
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [deactivate, setDeactivate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const seq = useRef(0);   // 마지막 검사 요청 번호: 늦게 온 이전 결과는 버린다

  const check = (f, k, groups) => {
    const n = ++seq.current;
    setBusy(true);
    setErr('');
    postImport(k, f, { groups })
      .then(r => { if (n === seq.current) setResult(r); })
      .catch(e => { if (n === seq.current) { setResult(null); setErr(e.message); } })
      .finally(() => { if (n === seq.current) setBusy(false); });
  };
  const pick = (f) => { setFile(f); setDeactivate(false); check(f, kind); };
  // 대상을 바꾸면 파일도 다시 고른다 (PJT·고객사·사업장 파일은 서로 다름)
  const changeKind = (k) => { seq.current += 1; setKind(k); setFile(null); setResult(null); setErr(''); setDeactivate(false); setBusy(false); };
  const toggleGroup = (name) => {
    const cur = result.selected_groups.length ? result.selected_groups : result.groups.map(g => g.name);
    const next = cur.includes(name) ? cur.filter(g => g !== name) : [...cur, name];
    if (!next.length) return;   // 하나는 남긴다
    check(file, kind, next.length === result.groups.length ? [] : next);
  };
  const apply = () => {
    setBusy(true);
    postImport(kind, file, { groups: result.selected_groups, deactivate, apply: true })
      .then(r => {
        showToast(`${r.label} ${r.importing}건을 넣었습니다. (추가 ${r.created} · 바뀜 ${r.updated}${r.deactivated ? ` · 사라짐 ${r.deactivated}` : ''})`);
        onApplied();
        onClose();
      })
      .catch(e => { setErr(e.message); setBusy(false); });
  };

  const selected = result ? (result.selected_groups.length ? result.selected_groups : result.groups.map(g => g.name)) : [];

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
          <h3 className="font-semibold text-slate-800 flex items-center gap-2"><FileSpreadsheet size={18} className="text-emerald-600" /> 엑셀로 넣기</h3>
          <button className="text-slate-400 hover:text-slate-600" onClick={onClose} disabled={busy}><X size={18} /></button>
        </div>

        <div className="p-5 overflow-y-auto space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex bg-slate-100 rounded-lg p-1">
              {Object.entries(KIND_LABEL).map(([k, label]) => (
                <button key={k} onClick={() => changeKind(k)} disabled={busy}
                  className={`px-3 py-1 rounded-md text-sm ${kind === k ? 'bg-white shadow text-slate-800 font-medium' : 'text-slate-600'}`}>{label}</button>
              ))}
            </div>
            <FileButton accept=".xlsx,.csv" onPick={pick} disabled={busy} className={btnPrimary}>
              {busy ? <Loader2 size={16} className="animate-spin" /> : <FileSpreadsheet size={16} />} 파일 고르기
            </FileButton>
            {file && <span className="text-sm text-slate-600">{file.name}</span>}
            <a className={`${btnGhost} ml-auto`} href={`${API_BASE_URL}/api/core/import/${kind}/template/`}>
              <Download size={14} /> {KIND_LABEL[kind]} 양식
            </a>
          </div>
          <p className="text-xs text-slate-500">
            monday {BOARD[kind]} 보드에서 <b>⋯ → 보드 내보내기 → 엑셀로 내보내기</b> 한 파일을 그대로 올리세요.
            직접 만든 표는 양식처럼 첫 줄에 머리글(Name, …)을 두면 됩니다. 파일을 고르면 먼저 검사 결과만 보여 주고, <b>반영</b>을 눌러야 저장합니다.
          </p>

          {err && <div className="text-sm text-red-600 flex items-start gap-1.5"><AlertTriangle size={16} className="mt-0.5 shrink-0" />{err}</div>}

          {result && (
            <>
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 text-sm text-slate-700 space-y-1">
                <div>파일에서 <b>{result.read.toLocaleString()}</b>줄을 읽었고, <b>{result.importing.toLocaleString()}</b>건을 넣습니다:
                  {' '}추가 <b className="text-emerald-700">{result.created}</b> · 바뀜 <b className="text-blue-700">{result.updated}</b> · 그대로 {result.unchanged}
                  {result.with_issues > 0 && <> · 확인할 점 <b className="text-amber-700">{result.with_issues}</b></>}</div>
                {result.missing_columns.length > 0 && (
                  <div className="text-amber-700 text-xs">파일에 없는 열: {result.missing_columns.join(', ')} (그 값은 비워서 넣습니다)</div>
                )}
                {result.errors.length > 0 && (
                  <div className="text-red-600 text-xs">건너뛴 줄 {result.errors.length}개: {result.errors.slice(0, 5).map(e => `${e.row}행 ${e.name}`).join(', ')}</div>
                )}
              </div>

              {kind === 'pjt' && result.groups.length > 0 && (
                <div>
                  <div className="text-xs font-semibold text-slate-500 mb-1.5">넣을 그룹 (기본: 올해 매출 그룹)</div>
                  <div className="flex flex-wrap gap-2">
                    {result.groups.map(g => (
                      <label key={g.name} className={`flex items-center gap-1.5 text-sm border rounded-lg px-2.5 py-1 ${selected.includes(g.name) ? 'border-blue-300 bg-blue-50' : 'border-slate-200'}`}>
                        <input type="checkbox" checked={selected.includes(g.name)} disabled={busy} onChange={() => toggleGroup(g.name)} />
                        {g.name} <span className="text-slate-400">({g.count})</span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {result.not_in_file > 0 && (
                <label className="flex items-start gap-2 text-sm text-slate-600">
                  <input type="checkbox" className="mt-1" checked={deactivate} onChange={e => setDeactivate(e.target.checked)} />
                  <span>이 파일에 없는 기존 {KIND_LABEL[kind]} <b>{result.not_in_file}</b>건을 'monday에서 사라짐'으로 표시
                    <span className="block text-xs text-slate-400">보드 전체를 내보낸 파일일 때만 체크하세요. 그룹 하나만 내보낸 파일이면 다른 코드까지 사라짐으로 바뀝니다.</span></span>
                </label>
              )}

              <div className="border border-slate-200 rounded-lg overflow-auto">
                <table className="min-w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      {kind === 'prod' ? ['제품+버전', '제품명', '제품군', '상태', 'BASE 버전'].map(t => <th key={t} className={th}>{t}</th>) : kind === 'site' ? <><th className={th}>사업장</th><th className={th}>사이트</th><th className={th}>설명</th></> : <>
                        <th className={th}>코드</th><th className={th}>고객사</th>
                        {kind === 'cust' && <th className={th}>사이트</th>}<th className={th}>라인</th>
                        {kind === 'pjt' && <><th className={th}>그룹</th><th className={th}>코드 구분</th><th className={th}>상태</th></>}
                      </>}
                      <th className={th}>확인할 점</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {result.sample.map((r, i) => (
                      <tr key={i}>
                        {kind === 'prod' ? ['code', 'name', 'family', 'status', 'base_version'].map(k => <td key={k} className={td}>{r[k]}</td>) : kind === 'site' ? <><td className={td}>{r.code}</td><td className={`${td} font-mono`}>{r.site}</td><td className={td}>{r.description}</td></> : <>
                          <td className={`${td} font-mono`}>{r.code}</td><td className={`${td} font-mono`}>{r.customer}</td>
                          {kind === 'cust' && <td className={`${td} font-mono`}>{r.site}</td>}<td className={`${td} font-mono`}>{r.line}</td>
                          {kind === 'pjt' && <><td className={td}>{r.monday_group}</td><td className={td}>{r.code_type}</td><td className={td}>{r.monday_status}</td></>}
                        </>}
                        <td className={`${td} text-amber-700`}>{r.issues.join(', ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {result.importing > result.sample.length && <div className="px-2 py-1.5 text-xs text-slate-400 border-t border-slate-100">앞의 {result.sample.length}건만 보여 줍니다.</div>}
              </div>
            </>
          )}
        </div>

        <div className="flex justify-end gap-2 px-5 py-3 border-t border-slate-200">
          <button className={btnGhost} onClick={onClose} disabled={busy}>취소</button>
          <button className={btnPrimary} onClick={apply} disabled={busy || !result}>
            {busy && <Loader2 size={16} className="animate-spin" />} 반영 ({result ? result.importing.toLocaleString() : 0}건)
          </button>
        </div>
      </div>
    </div>
  );
}
