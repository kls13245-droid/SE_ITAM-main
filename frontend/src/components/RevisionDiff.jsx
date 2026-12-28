import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, CheckCircle2, ChevronDown, GitCompare, HelpCircle, Loader2, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';

/*
 * 수정본 비교 (2026-12-11, reviews/revision.py · 2026-12-28 장비별 화면으로 바꿈)
 *  수정본을 올리는 것은 '이제부터 이 버전이 기준'이라는 뜻이므로, 바뀐 값은 기본으로 모두 ITAM에 적용한다.
 *   - 확인할 것: 사람이 정해야 하는 칸만 위에 모음 (ITAM에서도 바뀜 · 값/줄이 지워짐 · PPT와 엑셀이 다름).
 *     고르지 않으면 지금 ITAM 값을 유지한다
 *   - 적용할 변경: 장비마다 한 묶음, '전 → 후'로 보여 줌. 빼고 싶은 것만 체크를 푼다
 *   - 바뀌지 않은 장비는 개수만 표시
 *   - 올리기 전 확인 (2026-12-15, check): 적용을 눌러야 기준 파일이 바뀐다. 닫으면 아무것도 바뀌지 않음
 */
const NONE = '(없음)';
const picks = (r) => new Set((r?.changes || []).filter(c => c.pick).map(c => c.key));

function Change({ c }) {
  if (c.type === 'add') return <span className="text-emerald-700 font-medium break-words">{c.after}</span>;
  if (c.type === 'remove') return <span className="text-red-600 font-medium">이 줄을 삭제</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-0.5 min-w-0">
      <span className={`break-all ${c.current === NONE ? 'text-slate-400' : 'text-slate-500 line-through decoration-slate-300'}`}>{c.current === NONE ? '비어 있음' : c.current}</span>
      <ArrowRight size={14} className="text-slate-400 shrink-0" aria-label="바뀜" />
      <span className={`font-semibold break-all ${c.after === NONE ? 'text-red-600' : 'text-violet-700'}`}>{c.after === NONE ? '값 지움' : c.after}</span>
    </span>
  );
}

const whyOf = (list) => {
  const c = list[0];
  if (list.length > 1) return 'PPT와 엑셀에 서로 다른 값이 적혀 있습니다.';
  if (c.status === 'conflict') return '수정본을 고치는 동안 ITAM에서도 이 칸을 바꿨습니다.';
  if (c.type === 'remove') return `수정본에 이 장비가 없습니다. ${c.caution || ''}`;
  if (c.erase) return '수정본에서 값을 찾지 못했습니다. 일부러 지운 것이 맞는지 확인해 주세요.';
  return c.caution;
};

export default function RevisionDiff({ caseId, output = {}, initialReport = null, onClose, onApplied, showToast, beforeApply, check = null }) {
  const [report, setReport] = useState(initialReport);
  const [picked, setPicked] = useState(() => picks(initialReport));
  const [busy, setBusy] = useState(false);
  const [base, setBase] = useState(null);   // null = 처음 받은 결과, 'prev' = 앞 버전 수정본(있으면), 'orig' = ITAM이 만든 원본
  const [ver, setVer] = useState('');       // 원본 버전 고르기 (예전 파일·파일 이름을 바꿔 원본을 못 찾았을 때)
  const load = (r) => { setReport(r); setPicked(picks(r)); };

  useEffect(() => {
    if (initialReport && base === null) return;
    (check ? check.reload(base === 'orig' ? 'orig' : '') : apiJson(`/api/reviews/${caseId}/revision/${output.id}/${base === 'orig' ? '?base=orig' : ''}`))
      .then(r => { setReport(r); setPicked(picks(r)); })
      .catch(err => { showToast(err.message, 'error'); onClose(); });
  }, [caseId, output.id, initialReport, showToast, onClose, base, check]);

  // 확인할 것(같은 칸은 한 묶음)과 장비별 변경
  const { asks, devices } = useMemo(() => {
    const a = {}, d = {};
    (report?.changes || []).forEach(c => {
      if (c.ask) (a[c.base_key] = a[c.base_key] || []).push(c);
      else (d[c.item_id ? `i${c.item_id}` : c.key] = d[c.item_id ? `i${c.item_id}` : c.key] || []).push(c);
    });
    return { asks: Object.values(a), devices: Object.values(d) };
  }, [report]);

  const toggle = (k) => setPicked(s => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const choose = (list, key) => setPicked(s => { const n = new Set(s); list.forEach(c => n.delete(c.key)); if (key) n.add(key); return n; });

  const commit = async (withKeys) => {
    const n = (report?.changes || []).filter(c => c.can_apply).length;
    if (!withKeys && n && !window.confirm(
      `바뀐 값 ${n}건을 ITAM에 적용하지 않고 파일만 올립니다.\n다음 'PPT·엑셀 만들기'에서는 이 값들이 지금 ITAM 값으로 다시 덮입니다.\n\n그래도 파일만 올릴까요?`)) return;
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
      showToast(`${d.applied}건을 ITAM에 적용했습니다.`);
      load(d.report);
      onApplied(d.case);
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  const chooseVersion = async () => {
    if (!ver) return;
    setBusy(true);
    try {
      const d = await apiJson(`/api/reviews/${caseId}/revision/${output.id}/version/`, jsonBody('POST', { version: ver }));
      load(d.report);
      onApplied(d.case);
      showToast(`v${ver} 원본과 비교했습니다.`);
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };

  const plan = check?.plan;
  const kindLabel = (report?.kinds || []).map(k => (k === 'xlsx' ? '배포용 엑셀' : 'PPT')).join(' + ') || 'PPT';
  const v = report?.file_version || output.file_version || report?.version || output.version;
  const name = v ? `v${v} 수정본` : '이 수정본';
  const baseLabel = report?.base === 'edit' ? report.base_label : (report?.version ? `v${report.version}` : '원본');
  const kept = asks.filter(l => !l.some(c => picked.has(c.key))).length;
  const touched = new Set((report?.changes || []).filter(c => c.item_id).map(c => c.item_id)).size;
  const same = report?.total != null ? report.total - touched : null;
  const added = (report?.changes || []).filter(c => c.type === 'add').length;
  const changed = devices.filter(l => l[0].type !== 'add').length;
  const box = 'text-sm bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-slate-600';

  return (
    <div className="fixed inset-0 z-[90] bg-slate-900/40 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={check ? '수정본 올리기 전 확인' : '수정본 바뀐 값'}>
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="px-6 py-4 border-b border-slate-100 flex items-start gap-3">
          <GitCompare size={20} className="text-violet-600 mt-1 shrink-0" />
          <div className="flex-1 min-w-0">
            <div className="text-lg font-bold text-slate-800">{check ? `${name}을 새 기준으로 적용합니다` : `${name}에서 바뀐 값`}</div>
            <p className="text-sm text-slate-500 mt-0.5">
              {check ? `${baseLabel}에서 바뀐 내용을 ITAM에 넣고, 다음 만들기${plan?.next_version ? `(v${plan.next_version})` : ''}부터 이 ${kindLabel}을 바탕으로 씁니다. 아직 올리지 않았습니다.`
                : `${baseLabel}과 비교해 아직 ITAM과 다른 값입니다.`}
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-5">
          {!report ? <div className="py-10 text-center text-slate-400"><Loader2 className="inline animate-spin" /> 비교하는 중…</div> : (
            <>
              {plan?.low && <div className="text-sm bg-red-50 border border-red-200 text-red-700 rounded-lg px-3 py-2">이미 있는 v{plan.low}보다 낮은 번호입니다. 파일 이름의 버전을 확인해 주세요.</div>}
              {report.need_version && !check && (
                <div className="flex flex-wrap items-center gap-2 text-sm bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  <span className="text-amber-800 font-medium">어느 버전을 고친 파일인가요?</span>
                  <select value={ver} onChange={(e) => setVer(e.target.value)} aria-label="원본 버전" className="border border-amber-300 rounded-md px-2 py-1 bg-white text-sm">
                    <option value="">원본 버전 고르기</option>
                    {(report.versions || []).map(x => <option key={x} value={x}>v{x} 만든 자료</option>)}
                  </select>
                  <button onClick={chooseVersion} disabled={!ver || busy} className="px-3 py-1 rounded-md bg-amber-600 text-white text-sm font-medium disabled:opacity-50">이 버전과 비교</button>
                </div>
              )}
              {report.need_version && report.notes.map((n, i) => <div key={i} className={box}>{n}</div>)}

              <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-600">
                <span>바뀐 장비·SW <b className="text-violet-700 text-base">{changed}</b></span>
                <span>추가 <b className="text-emerald-700 text-base">{added}</b></span>
                <span>확인할 것 <b className={`text-base ${asks.length ? 'text-amber-700' : 'text-slate-700'}`}>{asks.length}</b></span>
                {same !== null && <span>그대로 <b className="text-slate-700 text-base">{same}</b></span>}
              </div>

              {asks.length > 0 && (
                <section>
                  <h3 className="text-sm font-bold text-amber-800 mb-2 flex items-center gap-1.5"><HelpCircle size={16} />확인할 것 {asks.length}건</h3>
                  <div className="space-y-2">
                    {asks.map(list => {
                      const c = list[0];
                      const on = list.find(x => picked.has(x.key));
                      const btn = (active) => `px-3 py-1.5 rounded-lg border text-sm text-left break-all ${active ? 'border-violet-600 bg-violet-50 text-violet-800 font-semibold' : 'border-slate-300 bg-white text-slate-600'}`;
                      return (
                        <div key={c.base_key} className="border border-amber-200 bg-amber-50/50 rounded-xl px-4 py-3">
                          <div className="text-sm"><b className="text-slate-800">{c.target}</b> <span className="text-slate-500">{c.type === 'remove' ? '삭제' : c.label}</span></div>
                          <p className="text-sm text-slate-600 mt-0.5">{whyOf(list)}</p>
                          <div className="flex flex-wrap gap-2 mt-2" role="group" aria-label={`${c.target} ${c.label} 선택`}>
                            <button aria-pressed={!on} onClick={() => choose(list, null)} className={btn(!on)}>
                              {c.type === 'remove' ? '지금처럼 두기' : c.type === 'add' ? '추가하지 않음' : `지금 ITAM: ${c.current}`}</button>
                            {list.map(x => (
                              <button key={x.key} aria-pressed={on === x} disabled={!x.can_apply} onClick={() => choose(list, x.key)} className={btn(on === x)}>
                                {x.type === 'remove' ? '수정본대로 삭제' : `${list.length > 1 ? x.src : '수정본'}: ${x.after === NONE ? '값 지움' : x.after}`}</button>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              {devices.length > 0 && (
                <section>
                  <h3 className="text-sm font-bold text-slate-700 mb-2">적용할 변경 <span className="font-normal text-slate-500">(지금 ITAM → 수정본)</span></h3>
                  <div className="border border-slate-200 rounded-xl divide-y divide-slate-100">
                    {devices.map(list => (
                      <div key={list[0].key} className="px-4 py-3 sm:grid sm:grid-cols-[14rem_minmax(0,1fr)] gap-4">
                        <div className="text-sm font-semibold text-slate-800 break-words">{list[0].target}
                          {list[0].type === 'add' && <span className="ml-2 text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 rounded px-1.5 py-0.5">추가</span>}
                        </div>
                        <div className="space-y-1.5 mt-1 sm:mt-0">
                          {list.map(c => (
                            <label key={c.key} className={`flex items-start gap-2 text-sm cursor-pointer ${picked.has(c.key) ? '' : 'opacity-50'}`} title={`${c.src}에서 바뀜`}>
                              <input type="checkbox" className="w-4 h-4 mt-0.5 accent-violet-600 shrink-0" disabled={!c.can_apply}
                                checked={picked.has(c.key)} onChange={() => toggle(c.key)} aria-label={`${c.target} ${c.label} 적용`} />
                              <span className="min-w-0">
                                {c.type !== 'add' && <span className="inline-block w-24 text-slate-500 align-top">{c.label}</span>}
                                <Change c={c} />
                                {c.caution && <span className="block text-xs text-slate-500 mt-0.5">{c.caution}</span>}
                              </span>
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {(report.standard || []).length > 0 && (
                <section>
                  <h3 className="text-sm font-bold text-slate-700">표준 표기로 나오는 장비 {report.standard.length}대</h3>
                  <p className="text-sm text-slate-500 mt-0.5 mb-2">같은 모델인데 PPT에 다르게 적혀 있습니다. 문서 표기는 쓰지 않고, 다음 PPT·엑셀에는 아래 초록색 값으로 나옵니다.</p>
                  <div className="border border-slate-200 rounded-xl divide-y divide-slate-100">
                    {report.standard.map(s => (
                      <div key={s.target} className="px-4 py-3 sm:grid sm:grid-cols-[14rem_minmax(0,1fr)] gap-4 text-sm">
                        <div className="font-semibold text-slate-800">{s.target}
                          <span className="ml-2 text-xs font-medium bg-teal-50 text-teal-700 border border-teal-200 rounded px-1.5 py-0.5 whitespace-nowrap">{s.standard ? '기준정보 표준' : 'ITAM 값'}</span></div>
                        <div className="space-y-1.5 mt-1 sm:mt-0">
                          {s.items.map(i => (
                            <div key={i.label} className="flex gap-2">
                              <span className="w-12 shrink-0 text-slate-500">{i.label}</span>
                              <span className="min-w-0"><span className="block text-slate-400 line-through break-words">{i.doc}</span>
                                <span className="block font-semibold text-teal-700 break-words">{i.value}</span></span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {!report.changes.length && !report.need_version && (
                <div className="py-6 text-center text-sm text-slate-500"><CheckCircle2 className="inline mr-1 text-emerald-500" size={16} />ITAM 값과 다른 내용이 없습니다.</div>
              )}

              <details className="group text-sm text-slate-600">
                <summary className="cursor-pointer list-none inline-flex items-center gap-1 text-slate-500"><ChevronDown size={14} className="-rotate-90 group-open:rotate-0" />비교 정보{(report.gone || []).length > 0 ? ` · ITAM에 없는 장비의 값 ${report.gone.length}건` : ''}</summary>
                <div className="mt-2 space-y-2">
                  {plan && <div className={box}>올릴 파일: {plan.files.map(f => `${f.name} (${f.label})`).join(', ')}{plan.paired ? ` · 먼저 올린 ${plan.paired_with} 수정본과 한 세트로 묶습니다.` : ''}</div>}
                  {report.basis && <div className={box}>비교 기준: {report.basis}</div>}
                  {!report.need_version && report.notes.map((n, i) => <div key={i} className={box}>{n}</div>)}
                  {report.prior_label && (
                    <div className={`${box} flex flex-wrap items-center gap-2`}>무엇과 비교할까요?
                      {[['prev', `앞 버전 (${report.prior_label})`, 'edit'], ['orig', `ITAM 원본 (v${report.version})`, 'orig']].map(([k, l, b]) => (
                        <button key={k} onClick={() => setBase(k)} disabled={busy} className={`px-2.5 py-1 rounded-md border ${report.base === b ? 'bg-violet-600 border-violet-600 text-white' : 'border-slate-300 bg-white'}`}>{l}</button>
                      ))}
                    </div>
                  )}
                  {(report.gone || []).length > 0 && (
                    <div className={box}>지금 ITAM에서 같은 이름의 장비를 찾지 못해 적용하지 않는 값입니다.
                      <ul className="mt-1 space-y-0.5">{report.gone.map((g, i) => <li key={i}><b>{g.target}</b> · {g.label}: {g.before} → {g.after}</li>)}</ul>
                    </div>
                  )}
                </div>
              </details>
            </>
          )}
        </div>

        <div className="px-6 py-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-slate-500">{kept > 0 ? `확인할 것 ${kept}건은 지금 ITAM 값을 유지합니다.` : '랙 실장도·리소스 산정 편집값은 그대로 유지됩니다.'}</p>
          <div className="flex flex-wrap gap-2 shrink-0">
            {check && report?.changes.length > 0 && <button onClick={() => commit(false)} disabled={busy} className="px-3 py-2 text-slate-500 text-sm underline underline-offset-2 disabled:opacity-50">파일만 올리기</button>}
            <button onClick={onClose} disabled={busy} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">{check ? '취소' : '닫기'}</button>
            <button onClick={check ? () => commit(true) : apply} disabled={busy || !report || (!check && !picked.size)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">
              {busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
              {check ? `${v ? `v${v}` : '수정본'} 기준으로 적용${picked.size ? ` (${picked.size}건)` : ''}` : `${picked.size}건 ITAM에 적용`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
