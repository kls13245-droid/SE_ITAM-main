import { useEffect, useMemo, useState } from 'react';
import { GitCompare, Loader2, X, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';

/*
 * 수정본 바뀐 값 (2026-12-11, reviews/revision.py)
 *  사람이 고친 PPT·엑셀(수정본)과 같은 버전 원본을 비교한 결과를 보여 주고, 고른 것만 ITAM에 반영한다.
 *   - 원본: 그 버전을 만들 때 값 / 수정본: 사람이 고친 값 / 지금 ITAM: 지금 DB 값
 *   - 파일 버전 수정본(v0.5, 2026-12-15): 기본은 앞 버전 수정본(v0.4)과 비교, '원본과 비교'로 바꿀 수 있음
 *   - 충돌: 만든 뒤 ITAM에서도 그 칸을 바꿈 → 기본 선택 안 함
 *   - 확인 필요: 반영 전 확인할 것이 있는 항목 (배포용 엑셀 License 합계 수량, 줄 삭제 등) → 기본 선택 안 함
 *   - 올리기 전 확인 (2026-12-15, check): 파일을 고르면 아직 올리지 않은 채로 비교만 보여 주고,
 *     '올리기'를 눌러야 기준 파일이 바뀐다. 닫으면 아무것도 바뀌지 않음
 */
const STATUS = {
  ok: ['반영 가능', 'bg-emerald-50 text-emerald-700 border-emerald-200'],
  conflict: ['양쪽 변경', 'bg-red-50 text-red-600 border-red-200'],
  gone: ['반영 불가', 'bg-slate-100 text-slate-500 border-slate-200'],
};

export default function RevisionDiff({ caseId, output = {}, initialReport = null, onClose, onApplied, showToast, beforeApply, check = null }) {
  const [report, setReport] = useState(initialReport);
  const [picked, setPicked] = useState(() => new Set((initialReport?.changes || []).filter(c => c.pick).map(c => c.key)));
  const [busy, setBusy] = useState(false);
  const [base, setBase] = useState(null);   // null = 처음 받은 결과, 'prev' = 앞 버전 수정본(있으면), 'orig' = ITAM이 만든 원본

  useEffect(() => {
    if (initialReport && base === null) return;
    (check ? check.reload(base === 'orig' ? 'orig' : '') : apiJson(`/api/reviews/${caseId}/revision/${output.id}/${base === 'orig' ? '?base=orig' : ''}`))
      .then(r => { setReport(r); setPicked(new Set(r.changes.filter(c => c.pick).map(c => c.key))); })
      .catch(err => { showToast(err.message, 'error'); onClose(); });
  }, [caseId, output.id, initialReport, showToast, onClose, base, check]);

  const groups = useMemo(() => {
    const g = {};
    (report?.changes || []).forEach(c => { (g[c.group] = g[c.group] || []).push(c); });
    return Object.entries(g);
  }, [report]);

  const toggle = (k) => setPicked(s => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  // 올리기 전 확인: 올리기만 / 올리고 고른 것 반영
  // 2026-12-21: 체크하지 않은 값은 ITAM 화면에 들어가지 않아 다음 만들기 때 ITAM 값으로 덮임 → 올리기 전에 한 번 묻는다
  const commit = async (withKeys) => {
    const left = (report?.changes || []).filter(c => c.can_apply && !(withKeys && picked.has(c.key)));
    if (left.length && !window.confirm(
      `${withKeys ? '체크하지 않은' : '바뀐 값'} ${left.length}건은 ITAM에 반영되지 않습니다.\n`
      + `구매 사양 화면은 그대로이고, 이대로 'PPT·엑셀 만들기'를 누르면 이 값들은 지금 ITAM 값으로 다시 덮입니다.\n`
      + `(${left.slice(0, 5).map(c => `${c.target} ${c.label}`).join(', ')}${left.length > 5 ? ` 외 ${left.length - 5}건` : ''})\n\n그래도 올릴까요?`)) return;
    setBusy(true);
    try {
      if (beforeApply) await beforeApply();
      await check.commit(withKeys ? [...picked] : [], base === 'orig' ? 'orig' : '');
    } catch (err) { showToast(err.message, 'error'); setBusy(false); }
  };
  const apply = async () => {
    setBusy(true);
    try {
      if (beforeApply) await beforeApply();
      const d = await apiJson(`/api/reviews/${caseId}/revision/${output.id}/apply/`, jsonBody('POST', { keys: [...picked], base: base === 'orig' ? 'orig' : undefined }));
      showToast(`${d.applied}건을 ITAM에 반영했습니다.`);
      setReport(d.report);
      setPicked(new Set(d.report.changes.filter(c => c.pick).map(c => c.key)));
      onApplied(d.case);
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };

  const kinds = report?.kinds || [];
  const kindLabel = kinds.map(k => (k === 'xlsx' ? '배포용 엑셀' : 'PPT')).join(' + ') || 'PPT';
  const both = kinds.length > 1;
  const fileVer = report?.file_version || output.file_version;
  const plan = check?.plan;
  const baseLabel = report?.base === 'edit' ? report.base_label : (report?.version ? `v${report.version}` : '');
  // 원본 버전 고르기 (예전 파일·파일 이름을 바꿔 원본을 못 찾았을 때)
  const [ver, setVer] = useState('');
  const chooseVersion = async () => {
    if (!ver) return;
    setBusy(true);
    try {
      const d = await apiJson(`/api/reviews/${caseId}/revision/${output.id}/version/`, jsonBody('POST', { version: ver }));
      setReport(d.report);
      setPicked(new Set(d.report.changes.filter(c => c.pick).map(c => c.key)));
      onApplied(d.case);
      showToast(`v${ver} 원본과 비교했습니다.`);
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[90] bg-slate-900/40 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={check ? '수정본 올리기 전 확인' : '수정본 바뀐 값'}>
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col">
        <div className="px-6 py-4 border-b border-slate-100 flex items-start gap-3">
          <GitCompare size={20} className="text-amber-600 mt-0.5" />
          <div className="flex-1 min-w-0">
            <div className="text-lg font-bold text-slate-800">{check ? '수정본 올리기 전 확인' : '수정본 바뀐 값'}{fileVer ? ` · v${fileVer} 수정본` : (report?.version || output.version) ? ` · v${report?.version || output.version}` : ''} {kindLabel}</div>
            <p className="text-sm text-slate-500 mt-0.5">
              {check
                ? <><b className="text-amber-700">아직 올리지 않았습니다.</b> {baseLabel || '원본'}과 비교한 결과를 확인하고 아래 '올리기'를 눌러야 기준 파일이 바뀝니다. 닫으면 아무것도 바뀌지 않습니다.</>
                : <>{baseLabel || '원본'}과 비교해 사람이 고친 칸입니다. <b className="text-slate-700">체크한 것만 ITAM에 반영</b>하고, 나머지는 수정본 파일에만 남습니다.</>}
              {report?.basis && <span className="block text-xs text-slate-400 mt-0.5">비교 기준: {report.basis}{check ? '' : ' · 수정본은 다음 만들기의 기준 파일이 됩니다.'}</span>}
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
          {!report ? <div className="py-10 text-center text-slate-400"><Loader2 className="inline animate-spin" /> 비교하는 중…</div> : (
            <>
              {plan && (
                <div className="text-sm bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 space-y-0.5">
                  <div><span className="text-amber-800 font-medium">올릴 파일</span> · {plan.files.map(f => `${f.name} (${f.label})`).join(', ')}</div>
                  <div><span className="text-amber-800 font-medium">버전</span> · {plan.file_version ? <>v{plan.file_version} 수정본 (ITAM 원본 v{plan.version || '?'}에서 이어짐)</> : plan.version ? <>v{plan.version} 수정본</> : '알 수 없음 (올린 뒤 원본 버전을 고를 수 있습니다)'}
                    {plan.low && <span className="text-red-600"> · 이미 있는 v{plan.low}보다 낮은 번호입니다. 파일 이름을 확인해 주세요.</span>}</div>
                  <div><span className="text-amber-800 font-medium">올리면</span> · 다음 만들기의 기준 {plan.files.map(f => f.label).join('·')}이 이 파일로 바뀌고, 다음 만들기는 v{plan.next_version}입니다.
                    {plan.paired && <> 먼저 올린 {plan.paired_with} 수정본과 한 세트로 묶습니다.</>}</div>
                </div>
              )}
              {report.need_version && !check && (
                <div className="flex flex-wrap items-center gap-2 text-sm bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  <span className="text-amber-800 font-medium">어느 버전을 고친 파일인가요?</span>
                  <select value={ver} onChange={(e) => setVer(e.target.value)} aria-label="원본 버전"
                    className="border border-amber-300 rounded-md px-2 py-1 bg-white text-sm">
                    <option value="">원본 버전 고르기</option>
                    {(report.versions || []).map(v => <option key={v} value={v}>v{v} 만든 자료</option>)}
                  </select>
                  <button onClick={chooseVersion} disabled={!ver || busy}
                    className="px-3 py-1 rounded-md bg-amber-600 text-white text-sm font-medium disabled:opacity-50">이 버전과 비교</button>
                </div>
              )}
              {report.prior_label && (
                <div className="flex flex-wrap items-center gap-2 text-sm bg-violet-50 border border-violet-200 rounded-lg px-3 py-2">
                  <span className="text-violet-800">비교 기준</span>
                  <div className="inline-flex rounded-md border border-violet-200 bg-white overflow-hidden" role="group" aria-label="비교 기준">
                    <button onClick={() => setBase('prev')} disabled={busy}
                      className={`px-2.5 py-1 text-sm ${report.base === 'edit' ? 'bg-violet-600 text-white font-medium' : 'text-violet-700'}`}>앞 버전 ({report.prior_label})</button>
                    <button onClick={() => setBase('orig')} disabled={busy}
                      className={`px-2.5 py-1 text-sm ${report.base === 'orig' ? 'bg-violet-600 text-white font-medium' : 'text-violet-700'}`}>ITAM 원본 (v{report.version})</button>
                  </div>
                  <span className="text-xs text-violet-700/80">{report.base === 'edit' ? '앞 버전 이후 고친 칸만 봅니다. 앞 버전에서 반영하지 않은 값은 원본과 비교해 보세요.' : 'ITAM이 만든 원본 이후 고친 칸을 모두 봅니다.'}</span>
                </div>
              )}
              {report.notes.map((n, i) => (
                <div key={i} className="text-sm text-slate-600 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2">{n}</div>
              ))}
              {groups.map(([group, rows]) => (
                <div key={group}>
                  <div className="text-sm font-bold text-slate-700 mb-2">{group} ({rows.length})</div>
                  <table className="w-full text-sm border border-slate-200 rounded-lg overflow-hidden">
                    <thead className="bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="w-10 px-2 py-2" />
                        {both && <th className="px-2 py-2 text-left w-24">파일</th>}
                        <th className="px-2 py-2 text-left">대상</th>
                        <th className="px-2 py-2 text-left">항목</th>
                        <th className="px-2 py-2 text-left">{report.base === 'edit' ? <>앞 버전 <span className="font-normal">({report.base_label})</span></> : <>원본 <span className="font-normal">({report.version ? `v${report.version}` : '처음'} 만들 때)</span></>}</th>
                        <th className="px-2 py-2 text-left">수정본 <span className="font-normal">(사람이 고친 값)</span></th>
                        <th className="px-2 py-2 text-left">지금 ITAM</th>
                        <th className="px-2 py-2 text-left w-24">상태</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map(c => {
                        const [label, cls] = c.caution && c.status === 'ok' ? ['확인 필요', 'bg-amber-50 text-amber-700 border-amber-200'] : STATUS[c.status];
                        return (
                          <tr key={c.key} className="border-t border-slate-100 align-top">
                            <td className="px-2 py-2 text-center">
                              <input type="checkbox" className="w-4 h-4 accent-violet-600" disabled={!c.can_apply}
                                checked={picked.has(c.key)} onChange={() => toggle(c.key)} aria-label={`${c.target} ${c.label} 반영`} />
                            </td>
                            {both && <td className="px-2 py-2 text-xs text-slate-500 whitespace-nowrap">{c.src}</td>}
                            <td className="px-2 py-2 font-medium text-slate-800">{c.target}</td>
                            <td className="px-2 py-2 text-slate-600">{c.label}</td>
                            <td className="px-2 py-2 text-slate-500 break-all">{c.before}</td>
                            <td className="px-2 py-2 text-violet-700 font-medium break-all">{c.after}</td>
                            <td className={`px-2 py-2 break-all ${c.status === 'conflict' ? 'text-red-600' : 'text-slate-500'}`}>{c.current}</td>
                            <td className="px-2 py-2">
                              <span className={`text-xs border rounded px-1.5 py-0.5 whitespace-nowrap ${cls}`}>{label}</span>
                              {c.caution && <div className="text-xs text-amber-700 mt-1 flex gap-1"><AlertTriangle size={12} className="shrink-0 mt-0.5" />{c.caution}</div>}
                              {c.status === 'conflict' && <div className="text-xs text-red-600 mt-1">만든 뒤 ITAM에서도 바뀐 칸입니다.</div>}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ))}
              {(report.gone || []).length > 0 && (
                <details className="text-sm border border-slate-200 rounded-lg px-3 py-2 bg-slate-50">
                  <summary className="cursor-pointer text-slate-600">참고: 지금 ITAM에 없는 장비라 반영하지 않는 값 {report.gone.length}건</summary>
                  <p className="text-xs text-slate-500 mt-1">원본을 만든 뒤 ITAM에서 장비명을 바꿨거나 지운 장비입니다. 필요하면 구매 사양 화면에서 지금 장비에 직접 입력해 주세요.</p>
                  <ul className="mt-1 space-y-0.5 text-slate-600">
                    {report.gone.map((g, i) => (
                      <li key={i}>{both && <span className="text-xs text-slate-400 mr-1">[{g.src}]</span>}<b>{g.target}</b> · {g.label}: {g.before} → <span className="text-violet-700">{g.after}</span></li>
                    ))}
                  </ul>
                </details>
              )}
              {report.changes.length === 0 && report.notes.length === 0 && (
                <div className="py-8 text-center text-sm text-slate-400"><CheckCircle2 className="inline mr-1 text-emerald-500" size={16} />반영할 값이 없습니다.</div>
              )}
            </>
          )}
        </div>
        <div className="px-6 py-4 border-t border-slate-100 flex items-center justify-between gap-3">
          <p className="text-xs text-slate-500">반영해도 구매 사양 줄은 그대로 두고 값만 고칩니다 (랙 실장도·리소스 산정 등 구성도 편집값 유지).</p>
          {check ? (
            <div className="flex gap-2 shrink-0">
              <button onClick={onClose} disabled={busy} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">취소 (올리지 않음)</button>
              <button onClick={() => commit(false)} disabled={busy || !report}
                className="px-4 py-2 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-sm font-medium disabled:opacity-50">올리기만 (반영 없이)</button>
              <button onClick={() => commit(true)} disabled={busy || !report || picked.size === 0}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">
                {busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />} 올리고 고른 {picked.size}건 반영
              </button>
            </div>
          ) : (
          <div className="flex gap-2 shrink-0">
            <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">닫기</button>
            <button onClick={apply} disabled={busy || picked.size === 0}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">
              {busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />} 고른 {picked.size}건 ITAM에 반영
            </button>
          </div>
          )}
        </div>
      </div>
    </div>
  );
}
