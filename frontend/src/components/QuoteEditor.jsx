import { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, Loader2, Plus, Upload, Download, Trash2, CheckCircle2, Circle, ListTree, Wallet, AlertTriangle, FileSpreadsheet, Combine, Split, ChevronRight } from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn } from './diagramUi';
import FileButton from './FileButton';
import DeleteConfirmModal from './DeleteConfirmModal';
import { upload } from './reviewUi';
import MemoryFields from './MemoryFields';
import { memLabel } from './memSpec';

/**
 * 견적 비교 (전체 화면 창, 2026-12-11)
 *  - H/W SPEC 산정 → 견적요청 → 조정 → … → 확정 → 심의. 견적요청 한 번 = 회차. 회차를 만들 때 구매 사양 사본을 남긴다
 *  - 회차마다 공급사 견적서(투비던 HPE·티앤아이 Dell 엑셀)를 올리면 심의 구조로 나눠(CIS 부품은 따로, 나머지는 Mainboard 합산)
 *    요청 장비 × 항목 표로 비교한다. 하나를 채택하면 'PPT·엑셀 만들기' 비용 표 단가·금액에 들어간다
 *  - OS·Oracle은 견적에 OEM 줄이 없으면 '직접 구매 단가'로 넣는다
 *  - 견적 합치기 (2026-12-22 강재규): 같은 업체 견적이 시트·파일 여러 개로 쪼개져 오면 한 건으로 합쳐 채택·비교한다.
 *    원본 파일은 그대로 두고, '풀기'로 되돌린다
 *  - 유지보수 파츠 건 (2026-12-22): 구매 사양과 짝짓지 않고 견적 줄을 그대로 비교한다
 *  - 심의가 끝난 건 (2026-12-22 강재규): 경고를 띄우고, 견적을 바꾸면 관리자 확인 창 → 확인하면 이 건만 10분 동안 바꿀 수 있음 (서버가 막음)
 */
const CAT_LABEL = {
  mainboard: 'Mainboard', cpu: 'CPU', memory: 'Memory', disk: 'Disk', gpu: 'GPU', service: 'Service',
  controller: 'Controller', item: '품목', os: 'OS', oracle: 'Oracle', note: '설명', unmapped: '-',
};
const COND = [['납기', '납기'], ['결제', '결제 조건'], ['유효기간', '유효기간'], ['보증', '무상보증']];
const VAT_LABEL = { incl: 'VAT 포함', excl: 'VAT 별도', mixed: '시트마다 VAT 다름', '': 'VAT 확인 필요' };
const won = (v) => (v === null || v === undefined ? '' : Math.round(v).toLocaleString('ko-KR'));

export default function QuoteEditor({ c, beforeLoad, onClose, showToast, embedded = false, onAnyChange }) {
  const isParts = c.kind === 'PARTS';   // 유지보수 파츠 건: 심의·구매 사양 없이 견적만 비교·채택 (2026-12-22)
  const canStart = isParts || !!c.item_count;
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [rounds, setRounds] = useState([]);
  const [rid, setRid] = useState(null);
  const [sum, setSum] = useState(null);
  const [busy, setBusy] = useState('');
  const [linesOf, setLinesOf] = useState(null);   // 줄 보기 중인 견적서 id
  const [pairOnly, setPairOnly] = useState(false); // 줄 보기에서 짝 없는 줄만
  const [prices, setPrices] = useState(false);
  const [addSpec, setAddSpec] = useState(null);   // 구매 사양에 스토리지 추가: 견적에서 읽은 초안
  const [adminAsk, setAdminAsk] = useState(null); // 심의가 끝난 건: 관리자 확인 뒤 다시 할 일 (retry)
  const [pending, setPending] = useState(null);   // 올리기: {file, sheets, sheet, vendor}

  const loadRounds = useCallback(async (pick) => {
    const d = await apiJson(`/api/reviews/${c.id}/quote-rounds/`);
    setRounds(d.rounds);
    const last = d.rounds[d.rounds.length - 1];
    if (pick !== undefined && isParts) onAnyChange?.();   // 머리글의 상태(견적 받음·채택)를 다시 읽음
    setRid(r => pick ?? (d.rounds.some(x => x.id === r) ? r : last?.id ?? null));
  }, [c.id, isParts, onAnyChange]);
  useEffect(() => {
    (async () => {
      try { if (beforeLoad) await beforeLoad(); await loadRounds(); setReady(true); } catch (err) { setError(err.message); }
    })();
  }, [beforeLoad, loadRounds]);
  const loadSum = useCallback(async () => {
    if (!rid) return;
    try { setSum(await apiJson(`/api/reviews/quote-rounds/${rid}/`)); } catch (err) { showToast(err.message, 'error'); }
  }, [rid, showToast]);
  useEffect(() => {
    if (!rid) return undefined;
    let off = false;
    apiJson(`/api/reviews/quote-rounds/${rid}/`).then(d => { if (!off) setSum(d); }).catch(err => showToast(err.message, 'error'));
    return () => { off = true; };
  }, [rid, showToast]);
  useEffect(() => {
    if (embedded) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [onClose, embedded]);

  const run = async (key, fn, ok) => {
    setBusy(key);
    try { const r = await fn(); if (ok) showToast(ok); return r; } catch (err) { if (err.adminRequired) setAdminAsk({ retry: () => run(key, fn, ok) }); else showToast(err.message, 'error'); return null; } finally { setBusy(''); }
  };
  const newRound = (stage) => run('round', async () => {
    const d = await apiJson(`/api/reviews/${c.id}/quote-rounds/`, jsonBody('POST', { stage }));
    await loadRounds(d.round.id); setSum(d);
  }, isParts ? '새 회차를 만들었습니다.' : '새 회차를 만들었습니다. 지금 구매 사양을 사본으로 남겼습니다.');
  const delRound = () => {
    const r = rounds.find(x => x.id === rid);
    if (!r || !window.confirm(`${r.no}차 회차와 올린 견적서를 모두 지울까요?`)) return;
    run('round', async () => { await apiJson(`/api/reviews/quote-rounds/${rid}/`, { method: 'DELETE' }); setRid(null); setSum(null); await loadRounds(null); }, '회차를 지웠습니다.');
  };
  const pickFile = (file) => run('sheets', async () => {
    const d = await upload('/api/reviews/quote-sheets/', file);
    if (!d.sheets.length) throw new Error('견적서로 읽을 수 있는 시트가 없습니다. 투비던아이티·티앤아이 견적서 엑셀인지 확인해 주세요.');
    setPending({ file, sheets: d.sheets, sheet: d.sheets[0], vendor: '' });
  });
  const sendFile = () => run('upload', async () => {
    const d = await upload(`/api/reviews/${c.id}/quotes/import/`, pending.file, { sheet: pending.sheet, vendor: pending.vendor, round: rid || '' });
    setPending(null); setSum(d); await loadRounds(d.round.id);
  }, isParts ? '견적서를 IMPORT했습니다.' : '견적서를 IMPORT해 심의 구조로 나눴습니다.');
  const adopt = (q) => run(`adopt${q.id}`, async () => {
    setSum(await apiJson(`/api/reviews/quotes/${q.id}/adopt/`, jsonBody('POST', { adopted: !q.adopted })));
    await loadRounds(rid);
  }, q.adopted ? '채택을 해제했습니다.' : `${q.vendor} 견적을 채택했습니다.${isParts ? '' : ' PPT 비용 표 단가·금액에 들어갑니다.'}`);
  const merge = (q, ids) => run(`merge${q.id}`, async () => {
    setSum(await apiJson(`/api/reviews/quotes/${q.id}/merge/`, jsonBody('POST', { quotes: ids }))); setLinesOf(null); await loadRounds(rid);
  }, `견적 ${ids.length + 1}건을 한 건으로 합쳤습니다.${isParts ? '' : ' 채택하면 합친 금액이 모두 PPT 비용 표에 들어갑니다.'}`);
  const unmerge = (p) => {
    if (!window.confirm(`${p.vendor} · ${p.sheet} 견적을 합치기에서 풀까요? 줄·묶음을 원래 견적으로 되돌립니다.`)) return;
    run(`unmerge${p.id}`, async () => {
      setSum(await apiJson(`/api/reviews/quotes/${p.id}/unmerge/`, jsonBody('POST', {}))); setLinesOf(null); await loadRounds(rid);
    }, '합치기를 풀었습니다.');
  };
  const refill = (q) => run(`refill${q.id}`, async () => {
    const d = await apiJson(`/api/reviews/quotes/${q.id}/refill/`, jsonBody('POST', {}));
    setSum(d.summary); setLinesOf(null);
    showToast(d.filled ? `빈 짝 ${d.filled}개를 찾아 넣었습니다.` : '새로 찾은 짝이 없습니다. 줄 보기에서 직접 골라 주세요.');
  });
  const setMaker = (line, status, note) => run(`maker${line}`, async () => {
    setSum(await apiJson(`/api/reviews/quote-lines/${line}/maker/`, jsonBody('PUT', { status, note }))); return true;
  }, status ? '확인 결과를 저장했습니다.' : '확인 결과를 지웠습니다.');
  const openAdd = (line) => run(`add${line}`, async () => setAddSpec(await apiJson(`/api/reviews/quote-lines/${line}/add-spec/`)));
  const saveAdd = (line, values) => run(`add${line}`, async () => {
    setSum(await apiJson(`/api/reviews/quote-lines/${line}/add-spec/`, jsonBody('POST', values)));
    setAddSpec(null); setLinesOf(null); await loadRounds(rid);
  }, '구매 사양에 스토리지를 추가하고 이 회차에서 짝지었습니다.');
  const delQuote = (q) => {
    const more = q.parts?.length > 1 ? ` 합친 견적 ${q.parts.length}건과 원본 파일이 모두 지워집니다.` : ' 서버에 저장한 원본 파일도 지웁니다.';
    if (!window.confirm(`${q.vendor} 견적서(${q.file_name})를 지울까요?${more}`)) return;
    run(`del${q.id}`, async () => { setSum(await apiJson(`/api/reviews/quotes/${q.id}/`, { method: 'DELETE' })); setLinesOf(null); await loadRounds(rid); }, '견적서를 지웠습니다.');
  };

  const adminBox = adminAsk && (
    <DeleteConfirmModal onClose={() => setAdminAsk(null)} request={{
      tone: 'blue', title: '심의가 끝난 건의 견적 변경', target: c.title, confirmLabel: '확인하고 변경',
      warnings: [`이 건은 심의가 '${c.status_label}' 상태이고, 채택한 견적은 발주로 이어집니다.`,
        '견적을 바꾸면 심의 자료의 단가·금액과 달라질 수 있습니다. 바꾼 뒤 PPT를 다시 만들어 주세요.',
        '확인하면 이 건의 견적을 10분 동안 바꿀 수 있고, 확인한 관리자가 기록에 남습니다.'],
      onConfirm: async (creds) => {
        await apiJson(`/api/reviews/${c.id}/quote-unlock/`, jsonBody('POST', creds));
        adminAsk.retry();
      },
    }} />
  );
  const round = rounds.find(r => r.id === rid);
  const uploadCard = (
                  <div className="min-w-[260px] bg-white rounded-xl border border-dashed border-slate-300 p-4 flex flex-col gap-2 justify-center">
      {!pending ? (
        <FileButton accept=".xlsx,.xlsm" onPick={pickFile} disabled={!!busy}
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-violet-600 text-white font-bold text-sm disabled:opacity-50">
          {busy === 'sheets' ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />} IMPORT (견적서 올리기)
        </FileButton>
      ) : (
        <>
          <div className="text-sm font-bold text-slate-700 truncate" title={pending.file.name}>{pending.file.name}</div>
          {pending.sheets.length > 1 && (
            <label className="text-xs text-slate-500">시트 (안)
              <select value={pending.sheet} onChange={e => setPending(p => ({ ...p, sheet: e.target.value }))}
                className="mt-1 w-full border border-slate-200 rounded-lg px-2 py-1.5 text-sm">
                {/* value 필수: 없으면 브라우저가 시트 이름 끝 공백을 잘라 보내 시트를 못 찾는다 */}
                {pending.sheets.map(s => <option key={s} value={s}>{s.trim()}</option>)}
              </select>
            </label>
          )}
          <label className="text-xs text-slate-500">공급사 (비우면 견적서에서 읽음)
            <input value={pending.vendor} onChange={e => setPending(p => ({ ...p, vendor: e.target.value }))}
              className="mt-1 w-full border border-slate-200 rounded-lg px-2 py-1.5 text-sm" placeholder="예: 투비던아이티" />
          </label>
          <div className="flex gap-2">
            <button onClick={sendFile} disabled={!!busy} className="flex-1 px-3 py-1.5 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">
              {busy === 'upload' ? <Loader2 size={14} className="animate-spin inline" /> : 'IMPORT'}
            </button>
            <Btn onClick={() => setPending(null)}>취소</Btn>
          </div>
        </>
      )}
      <p className="text-xs text-slate-400">투비던아이티(HPE)·티앤아이(Dell) 견적서 엑셀. 원본은 서버에 연도별로 보관합니다.</p>
    </div>
  );
  const body = (
      <div className={embedded ? 'flex-1 bg-white rounded-2xl border border-slate-200 flex flex-col min-w-0 overflow-hidden' : 'm-3 flex-1 bg-white rounded-2xl shadow-2xl flex flex-col min-w-0 overflow-hidden'}>
        <div className="flex flex-wrap items-center gap-2 px-5 pt-3 border-b border-slate-200">
          {!embedded && <div className="text-base font-bold text-slate-800 truncate mr-4 pb-2">견적 비교 · {c.title}</div>}
          <div className="flex gap-1 mr-auto flex-wrap" role="tablist">
            {rounds.map(r => (
              <button key={r.id} role="tab" aria-selected={rid === r.id} onClick={() => { setRid(r.id); setLinesOf(null); }}
                className={`inline-flex items-center gap-1.5 px-4 py-2 text-sm font-bold rounded-t-lg border-b-2 ${rid === r.id ? 'border-violet-600 text-violet-700 bg-violet-50' : 'border-transparent text-slate-500 hover:bg-slate-50'}`}>
                {r.no}차 · {r.stage_label} · {r.requested_on.slice(5)}
                {r.adopted && <CheckCircle2 size={14} className="text-emerald-600" aria-label="채택 있음" />}
              </button>
            ))}
            <button onClick={() => newRound(round?.stage === 'REVIEW' ? 'REVIEW' : 'SPEC')} disabled={!!busy || !ready || !canStart}
              className="inline-flex items-center gap-1 px-3 py-2 text-sm text-slate-500 hover:text-violet-700 disabled:opacity-40" title={canStart ? '새 견적요청 회차를 만듭니다' : '요청 사양을 먼저 입력해 주세요'}>
              <Plus size={14} /> 새 회차
            </button>
          </div>
          {rid && <a className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-bold border border-violet-300 text-violet-700 hover:bg-violet-50"
            href={`${API_BASE_URL}/api/reviews/quote-rounds/${rid}/export/`} download title="이 회차 견적을 우리 기준(CIS 부품 + Mainboard)으로 정리한 엑셀">
            <FileSpreadsheet size={14} /> EXPORT
          </a>}
          {!isParts && <Btn onClick={() => setPrices(true)}><Wallet size={14} /> 직접 구매 단가</Btn>}
          <a className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50"
            href={`${API_BASE_URL}/api/reviews/quote-prices/excel/`} download title="올린 모든 견적서의 부품별 단가 (가격 추이용)">
            <FileSpreadsheet size={14} /> 부품 단가 엑셀
          </a>
          {!embedded && <button onClick={onClose} title="닫기 (Esc)" className="p-2 mb-1 rounded-lg text-slate-500 hover:bg-slate-100"><X size={18} /></button>}
        </div>
        {c.passed && (
          <div className="flex items-center gap-2 bg-amber-50 border-b border-amber-200 px-5 py-2.5 text-sm text-amber-900" role="status">
            <AlertTriangle size={16} className="shrink-0 text-amber-600" /> <span>심의가 끝난 건입니다 (<b>{c.status_label}</b>). 견적을 바꾸려면 관리자 확인이 필요합니다.</span>
          </div>
        )}
        {error ? <Center><Warn>{error}</Warn></Center>
          : !ready ? <Center><Loader2 className="animate-spin text-violet-500" /> 불러오는 중입니다…</Center>
            : !rounds.length && pending ? (
              <Center><div className="w-[340px] text-left">{uploadCard}</div></Center>
            ) : !rounds.length ? (
              <Center>
                <div className="space-y-3">
                  <div>{isParts ? '아직 견적이 없습니다. 받은 견적서를 바로 IMPORT해 주세요.' : '아직 견적이 없습니다. 견적서를 IMPORT하면 지금 요청 사양으로 1차 회차가 만들어집니다.'}</div>
                  {!canStart && <div className="text-amber-700">요청 사양(구매 사양)을 먼저 입력해 주세요.</div>}
                  <div className="flex gap-2 justify-center">
                    <FileButton accept=".xlsx,.xlsm" onPick={pickFile} disabled={!!busy || !canStart}
                      className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-violet-600 text-white font-bold text-sm disabled:opacity-50">
                      {busy === 'sheets' ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} IMPORT (견적서 올리기)
                    </FileButton>
                    {!isParts && <button onClick={() => newRound('SPEC')} disabled={!canStart} className="px-4 py-2 rounded-lg border border-violet-300 text-violet-700 text-sm disabled:opacity-50">빈 1차 회차만 만들기</button>}
                    {!isParts && <button onClick={() => newRound('REVIEW')} disabled={!canStart} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm disabled:opacity-50">심의 중 견적 변경</button>}
                  </div>
                </div>
              </Center>
            ) : (
              <div className="flex-1 overflow-auto p-5 space-y-4 bg-slate-50">
                {sum?.spec_changed && (
                  <div className="flex items-center gap-3 bg-amber-50 border border-amber-200 rounded-xl px-4 py-2.5 text-sm text-amber-800">
                    <AlertTriangle size={16} /> 이 회차를 만든 뒤 구매 사양이 바뀌었습니다. 표는 회차를 만들 때의 사양 기준입니다.
                    <button onClick={() => newRound(round?.stage || 'SPEC')} className="ml-auto px-3 py-1 rounded-lg bg-white border border-amber-300 font-bold">새 회차 만들기</button>
                  </div>
                )}
                {sum?.round.added?.length > 0 && <div className="text-xs text-slate-600">
                  {sum.round.added.map((a, i) => <div key={i}>회차를 만든 뒤 견적서 {a.row}행에서 추가한 구매 사양: <b>{a.name}{a.name !== a.model && ` (${a.model})`}</b> · {a.by} {a.on}</div>)}</div>}
                <div className="flex flex-wrap gap-3 items-stretch">
                  {sum?.quotes.map(q => (
                    <QuoteCard key={q.id} q={q} pre={c.prespec} rows={sum.rows} busy={busy} onAdopt={() => adopt(q)} onDelete={() => delQuote(q)}
                      others={sum.quotes.filter(x => x.id !== q.id)} onMerge={(ids) => merge(q, ids)} onUnmerge={unmerge}
                      unmapped={sum.unmapped_lines?.[q.id] || []} onRefill={() => refill(q)} onAddSpec={openAdd} onPair={() => { setPairOnly(true); setLinesOf(q.id); }}
                      onLines={() => { setPairOnly(false); setLinesOf(linesOf === q.id ? null : q.id); }} open={linesOf === q.id} />
                  ))}
                  {uploadCard}
                </div>
                {linesOf && <LinesPane key={linesOf} noPair={isParts} qid={linesOf} only={pairOnly ? sum?.unmapped?.[linesOf] || [] : null} onAll={() => setPairOnly(false)} parts={sum?.quotes.find(q => q.id === linesOf)?.parts || []} showToast={showToast} onChanged={loadSum} onAdmin={(retry) => setAdminAsk({ retry })} />}
                {sum && sum.quotes.length > 0 && <PartsCheck quotes={sum.quotes} onSave={setMaker} busy={busy} />}
                {sum && sum.quotes.length > 0 && <CompareTable sum={sum} isParts={isParts} />}
                {round && !round.adopted && round.quote_count === 0 && (
                  <div className="text-right"><button onClick={delRound} className="text-xs text-slate-400 hover:text-red-600 inline-flex items-center gap-1"><Trash2 size={12} /> 이 회차 지우기</button></div>
                )}
              </div>
            )}
      </div>
  );
  const pricesBox = prices && <DirectPrices onClose={() => { setPrices(false); loadSum(); }} showToast={showToast} />;
  const addBox = addSpec && <AddStorage d={addSpec} busy={busy} onSave={saveAdd} onClose={() => setAddSpec(null)} />;
  if (embedded) return <div className="flex-1 flex flex-col min-h-[600px]">{body}{pricesBox}{addBox}{adminBox}</div>;
  return createPortal(
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex" role="dialog" aria-modal="true" aria-label="견적 비교">
      {body}{pricesBox}{addBox}{adminBox}
    </div>,
    document.body,
  );
}

function QuoteCard({ q, pre, rows, unmapped, onPair, onRefill, onAddSpec, busy, onAdopt, onDelete, onLines, open, others, onMerge, onUnmerge }) {
  const [showUn, setShowUn] = useState(true);   // 짝 없는 줄 목록
  const [picking, setPicking] = useState(null);   // 합칠 견적 고르기: Set(id) | null
  const merged = q.parts?.length > 1;
  // 같은 공급사를 먼저
  const cands = [...others].sort((a, b) => (b.vendor === q.vendor) - (a.vendor === q.vendor) || a.id - b.id);
  const toggle = (id) => setPicking(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className={`min-w-[300px] max-w-[420px] flex-1 bg-white rounded-xl border p-4 ${q.adopted ? 'border-emerald-400 ring-2 ring-emerald-100' : 'border-slate-200'}`}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="font-bold text-slate-800">{q.vendor || '공급사 모름'} <span className="text-xs font-normal text-slate-500">{q.maker}</span></div>
          <div className="text-xs text-slate-500 truncate" title={q.file_name}>
            {merged ? <span className="inline-flex items-center gap-0.5 text-violet-700 font-medium mr-1"><Combine size={11} /> {q.parts.length}건 합침 ·</span> : null}
            {q.sheet} · {q.quote_date || '날짜 없음'}{q.quote_no && ` · ${q.quote_no}`}</div>
          {q.price_date && <div className="text-xs text-slate-500" title="파츠별 최신 단가에 쓰는 날짜 (설계 › H/W Spec 산정 › 파츠 단가에서 고칠 수 있음)">단가 기준일 <b className="text-slate-700">{q.price_date}</b> ({q.price_date_src})</div>}
        </div>
        <button onClick={onAdopt} disabled={!!busy}
          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold border ${q.adopted ? 'bg-emerald-600 border-emerald-600 text-white' : 'border-slate-300 text-slate-600 hover:bg-slate-50'}`}>
          {q.adopted ? <CheckCircle2 size={13} /> : <Circle size={13} />} {q.adopted ? '채택' : '채택하기'}
        </button>
      </div>
      <div className="mt-2 text-sm"><span className="text-slate-500">비교 합계</span> <b className="text-slate-800">{won(q.total)}</b> <span className="text-xs text-slate-600">VAT 별도</span>
        <span className="text-xs text-slate-500"> · VAT 포함 {won(q.total_vat)}</span></div>
      {pre?.supply > 0 && q.total > 0 && (() => {
        // 가SPEC에서 넘긴 건 (2026-12-29): 가견적 공급가(예비비 전) 대비, 예비비 포함 가견적 안인지
        const pct = ((q.total - pre.supply) / pre.supply) * 100;
        const within = pre.total && q.total <= pre.total;
        return (
          <div className={`mt-1 text-xs rounded px-2 py-1 inline-flex flex-wrap items-center gap-1 ${within ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-800'}`}
            title={`가SPEC ${pre.no} 가견적 공급가 ${won(pre.supply)} · 예비비 ${pre.contingency}% 포함 ${won(pre.total)} (${pre.basis}, ${pre.made_at})`}>
            가견적 대비 <b>{pct >= 0 ? '+' : ''}{pct.toFixed(1)}%</b> ({pct >= 0 ? '+' : ''}{won(q.total - pre.supply)}) · {within ? '예비비 안' : '예비비 넘음'}
          </div>);
      })()}
      {pre?.subtotals && q.total > 0 && (() => {
        // 구역별 차이 (2026-12-29): 이 견적의 구역 금액 ↔ 가견적 구역 소계
        const by = {};
        (rows || []).forEach((r) => { const a = r.amounts?.[q.id]; if (a && r.block) by[r.block] = (by[r.block] || 0) + a; });
        const names = { server: '서버', storage: '스토리지', etc: 'ETC', nw: 'NW', license: 'License' };
        const chips = Object.entries(names).filter(([b]) => pre.subtotals[b] > 0 && by[b] > 0)
          .map(([b, label]) => [label, ((by[b] - pre.subtotals[b]) / pre.subtotals[b]) * 100]);
        if (!chips.length) return null;
        return (
          <div className="mt-1 flex flex-wrap gap-1">{chips.map(([label, v]) => (
            <span key={label} title="이 견적 구역 금액 ↔ 가견적 구역 소계"
              className={`text-[11px] rounded px-1.5 py-0.5 ${Math.abs(v) >= 20 ? 'bg-rose-50 text-rose-700' : Math.abs(v) >= 10 ? 'bg-amber-50 text-amber-700' : 'bg-slate-100 text-slate-600'}`}>
              {label} {v >= 0 ? '+' : ''}{v.toFixed(0)}%</span>))}</div>);
      })()}
      <div className="text-xs text-slate-500">
        견적서에 적힌 합계 {q.stated_total == null ? '없음' : <>{won(q.stated_total)} <b className={q.stated_vat === '' ? 'text-red-600' : 'text-slate-600'}>{VAT_LABEL[q.stated_vat] ?? ''}</b>
          {['incl', 'mixed'].includes(q.stated_vat) && ` (VAT 별도 ${won(q.stated_supply)})`}</>}</div>
      {q.warnings.length > 0 && (
        <ul className="mt-2 space-y-0.5">{q.warnings.map(w => <li key={w} className="text-xs text-amber-700 flex gap-1"><AlertTriangle size={12} className="shrink-0 mt-0.5" />{w}</li>)}</ul>
      )}
      {unmapped.length > 0 && (
        <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-xs">
          <div className="flex items-center gap-2">
            <button onClick={() => setShowUn(v => !v)} aria-expanded={showUn} className="font-bold text-amber-900">짝 없는 줄 {unmapped.length}개 {showUn ? '접기' : '보기'}</button>
            <button onClick={onRefill} disabled={!!busy} title="직접 고른 짝은 그대로 두고, 비어 있는 짝만 지금 구매 사양에서 다시 찾습니다" className="ml-auto px-2 py-0.5 rounded border border-amber-400 bg-white text-amber-900 font-bold disabled:opacity-40">빈 짝 다시 찾기</button>
            <button onClick={onPair} className="px-2 py-0.5 rounded border border-amber-400 bg-white text-amber-900 font-bold">짝 지정하기</button>
          </div>
          {showUn && <ul className="mt-1 divide-y divide-amber-200/70 max-h-60 overflow-y-auto">{unmapped.map(u => (
            <li key={u.id} className="py-1.5">
              <div className="flex gap-2"><span className="flex-1 min-w-0 font-medium text-slate-800">{u.desc || u.part_no}{u.qty != null && ` × ${u.qty}`}</span>
                <b className="tabular-nums whitespace-nowrap">{won(u.amount)}</b></div>
              <div className="flex items-center gap-2 text-amber-900"><span className="flex-1">{u.reason}</span>
                {u.can_add && <button onClick={() => onAddSpec(u.id)} disabled={!!busy} title="견적서에서 읽은 값을 확인한 뒤 심의 구매 사양에 넣고, 이 회차에서 바로 짝짓습니다"
                  className="px-2 py-0.5 rounded bg-violet-600 text-white font-bold whitespace-nowrap disabled:opacity-40">구매 사양에 추가</button>}</div>
              <div className="text-slate-500">{[merged && u.sheet, `${u.row}행`, u.category, u.group && `묶음 ${u.group}`].filter(Boolean).join(' · ')}</div>
            </li>))}</ul>}
        </div>
      )}
      {merged && (
        <ul className="mt-2 rounded-lg bg-violet-50/60 border border-violet-100 divide-y divide-violet-100">
          {q.parts.map((p, i) => (
            <li key={p.id} className="flex items-center gap-2 px-2.5 py-1.5 text-xs">
              <span className="min-w-0 flex-1 truncate" title={p.file_name}><b className="text-slate-700">{p.sheet || p.file_name}</b>
                <span className="text-slate-500"> · 견적서 {won(p.stated_total)}{p.stated_vat != null && ` ${VAT_LABEL[p.stated_vat]}`}{i === 0 && ' · 대표'}</span></span>
              <a href={`${API_BASE_URL}/api/reviews/quotes/${p.id}/file/`} download title="이 견적서 원본" className="p-1 text-slate-500 hover:text-violet-700"><Download size={13} /></a>
              {i > 0 && <button onClick={() => onUnmerge(p)} disabled={!!busy} title="이 견적을 합치기에서 풀기"
                className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded border border-slate-200 bg-white text-slate-500 hover:text-red-600"><Split size={11} /> 풀기</button>}
            </li>
          ))}
        </ul>
      )}
      {picking && (
        <div className="mt-2 rounded-lg border border-violet-300 bg-violet-50 p-2.5 text-xs space-y-1.5">
          <div className="font-bold text-violet-800">이 견적에 합칠 견적을 고르세요</div>
          {cands.length === 0 ? <div className="text-slate-500">이 회차에 합칠 다른 견적이 없습니다. 쪼개진 견적서를 먼저 IMPORT해 주세요.</div>
            : cands.map(o => (
              <label key={o.id} className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={picking.has(o.id)} onChange={() => toggle(o.id)} />
                <span className="truncate"><b>{o.vendor}</b> · {o.sheet} · {won(o.stated_total)}
                  {o.vendor !== q.vendor && <span className="text-amber-700"> (다른 공급사)</span>}{o.adopted && <span className="text-emerald-700"> (채택)</span>}</span>
              </label>
            ))}
          <p className="text-slate-500">줄·묶음을 이 견적으로 옮겨 한 건처럼 비교·채택합니다. 원본 파일은 그대로 두고, 언제든 '풀기'로 되돌릴 수 있습니다.</p>
          <div className="flex gap-2 justify-end">
            <button onClick={() => setPicking(null)} className="px-2.5 py-1 rounded border border-slate-200 bg-white">취소</button>
            <button onClick={() => { onMerge([...picking]); setPicking(null); }} disabled={!picking.size || !!busy}
              className="px-2.5 py-1 rounded bg-violet-600 text-white font-bold disabled:opacity-40">{picking.size ? `${picking.size + 1}건 합치기` : '합치기'}</button>
          </div>
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Btn onClick={onLines}><ListTree size={13} /> {open ? '줄 닫기' : '줄 보기·고치기'}</Btn>
        {!merged && <a className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50"
          href={`${API_BASE_URL}/api/reviews/quotes/${q.id}/file/`} download title="업체가 보낸 견적서 원본 그대로"><Download size={13} /> DOWNLOAD</a>}
        <Btn onClick={() => setPicking(picking ? null : new Set())} disabled={!!busy} title="쪼개진 견적(같은 업체 시트·파일 여러 개)을 이 견적으로 합칩니다">
          <Combine size={13} /> 합치기</Btn>
        <button onClick={onDelete} disabled={!!busy} title="견적서 지우기" className="ml-auto p-1.5 text-slate-400 hover:text-red-600"><Trash2 size={14} /></button>
      </div>
    </div>
  );
}

// 견적서 디스크·메모리 확인 (2026-12-22): 요약줄과 상세 품목줄의 디스크 종류가 다른 것, 서버 SSD·RAM의 삼성 제조 근거
// 확인 결과 (2026-12-29): 삼성 제조 확인·예외 인정(근거 필수)이면 끝, 교체 요청은 삼성 제품 견적을 다시 받을 때까지 '확인 필요'에 남음
const MAKER = { samsung: '삼성 제조 확인', exempt: '예외 인정', replace: '교체 요청' };
const MAKER_NOTE = { samsung: '업체 회신: 삼성 제조 제품으로 납품', exempt: 'UDIMM 전용 서버, HPE 품목에 삼성 표기 제품 없음', replace: '' };

function MakerCell({ r, onSave, busy }) {
  const [v, setV] = useState(null);   // 고치는 중: {status, note}
  const mc = r.maker_check || {};
  if (!r.need_maker) return <span className="text-emerald-700">{r.samsung || '제한 없음'}</span>;
  if (!v) return (
    <div>
      <div className="flex items-center gap-2">
        <span className={`font-semibold ${r.open ? 'text-amber-700' : 'text-emerald-700'}`}>{MAKER[mc.status] || '확인 필요'}</span>
        <button onClick={() => setV({ status: mc.status || (r.udimm ? 'exempt' : 'samsung'), note: mc.status ? mc.note : MAKER_NOTE[r.udimm ? 'exempt' : 'samsung'] })}
          className="px-2 py-0.5 rounded border border-slate-300 text-xs text-slate-700 hover:bg-slate-50">{mc.status ? '고치기' : '처리하기'}</button>
      </div>
      {mc.status && <div className="text-xs text-slate-500">{mc.note}{mc.note && ' · '}{mc.by} {mc.on}</div>}
      {!mc.status && r.udimm && <div className="text-xs text-slate-500">UDIMM(소형 서버용)이라 예외 후보입니다.</div>}
    </div>
  );
  const pick = (s) => setV(x => ({ status: s, note: !x.note || Object.values(MAKER_NOTE).includes(x.note) ? MAKER_NOTE[s] : x.note }));
  return (
    <div className="space-y-1.5">
      <select aria-label="처리 결과" value={v.status} onChange={e => pick(e.target.value)} className="w-full border border-slate-300 rounded px-1.5 py-1 text-xs">
        {Object.entries(MAKER).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      <textarea aria-label="근거" value={v.note} maxLength={300} rows={2} onChange={e => setV(x => ({ ...x, note: e.target.value }))}
        placeholder={v.status === 'replace' ? '요청 내용 (선택)' : '근거 (필수): 업체 회신, 예외 사유'} className="w-full border border-slate-300 rounded px-1.5 py-1 text-xs" />
      <div className="flex gap-1.5 text-xs">
        <button disabled={!!busy || (v.status !== 'replace' && !v.note.trim())} onClick={async () => { if (await onSave(r.line, v.status, v.note)) setV(null); }}
          className="px-2 py-1 rounded bg-violet-600 text-white font-bold disabled:opacity-40">저장</button>
        <button onClick={() => setV(null)} className="px-2 py-1 rounded border border-slate-200">취소</button>
        {mc.status && <button onClick={async () => { if (await onSave(r.line, '', '')) setV(null); }} className="px-2 py-1 text-slate-500 underline">결과 지우기</button>}
      </div>
    </div>
  );
}

function PartsCheck({ quotes, onSave, busy }) {
  const [all, setAll] = useState(false);
  const rows = quotes.flatMap(q => (q.disk_check || []).map(r => ({ ...r, quote: `${q.vendor} · ${q.sheet}` })));
  if (!rows.length) return null;
  const bad = rows.filter(r => r.differs || r.need_maker);   // 처리한 줄도 결과가 보이게 남김
  const shown = [...(all ? rows : bad)].sort((x, y) => y.differs - x.differs);   // 종류 다름을 위로
  return (
    <section className="bg-white rounded-xl border border-slate-200">
      <div className="px-4 py-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <h3 className="font-bold text-slate-800">디스크·메모리 확인</h3>
        <span className="text-slate-600">요약줄과 종류 다름 <b className="text-red-700">{rows.filter(r => r.differs).length}</b></span>
        <span className="text-slate-600">삼성 제조 확인 필요 <b className="text-amber-700">{rows.filter(r => r.open).length}</b></span>
        {rows.some(r => r.need_maker && !r.open) && <span className="text-slate-600">처리함 <b className="text-emerald-700">{rows.filter(r => r.need_maker && !r.open).length}</b></span>}
        <label className="ml-auto text-xs text-slate-600 flex items-center gap-1.5"><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /> 문제 없는 줄도 보기</label>
      </div>
      {shown.length > 0 && (
        <div className="overflow-auto max-h-80 border-t border-slate-100">
          <table className="w-full text-sm min-w-[860px]">
            <thead className="bg-slate-50 text-slate-600 text-xs sticky top-0"><tr>
              <th className="text-left px-3 py-2 w-48">서버</th><th className="text-left px-3 py-2 w-36">요약줄</th><th className="text-left px-3 py-2">상세 품목줄</th>
              <th className="text-left px-3 py-2 w-20">분류</th><th className="text-left px-3 py-2 w-28">요약줄 비교</th><th className="text-left px-3 py-2 w-72">삼성 제조</th></tr></thead>
            <tbody>{shown.map(r => (
              <tr key={r.line} className="border-t border-slate-100">
                <td className="px-3 py-1.5"><div className="font-medium text-slate-800">{r.server}</div><div className="text-xs text-slate-500">{r.quote}</div></td>
                <td className="px-3 py-1.5 text-slate-600">{r.head || '-'}</td>
                <td className="px-3 py-1.5 text-slate-700">{r.desc}</td>
                <td className="px-3 py-1.5 font-bold text-slate-800">{r.type || '확인'}</td>
                <td className="px-3 py-1.5">{r.differs ? <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-red-50 text-red-700 whitespace-nowrap">종류 다름</span> : <span className="text-slate-500">{r.head ? '일치' : '-'}</span>}</td>
                <td className="px-3 py-1.5"><MakerCell r={r} onSave={onSave} busy={busy} /></td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      <p className="px-4 py-2 text-xs text-slate-500 border-t border-slate-100">분류는 상세 품목줄을 따릅니다. 서버의 SSD(M.2·NVMe 포함)와 RAM은 삼성 제조만 납품합니다. 스토리지와 HDD는 확인하지 않습니다. 처리 결과는 이 회차의 같은 부품에 함께 적용됩니다.</p>
    </section>
  );
}

function CompareTable({ sum, isParts }) {
  const qs = sum.quotes;
  const two = qs.length >= 2;
  const rowKey = (r) => `${r.spec_item}-${r.name}`;
  // 같은 공급사 견적이 둘 이상이면 시트(안) 이름을 붙여 구분
  const name = (q) => (qs.filter(x => x.vendor === q.vendor).length > 1 ? `${q.vendor} · ${q.sheet}` : q.vendor);
  return (
    <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
      <table className="w-full text-sm table-fixed">
        <colgroup><col className={isParts ? '' : 'w-56'} /><col className={isParts ? 'w-32' : ''} />{qs.map(q => <col key={q.id} className="w-44" />)}{two && <col className="w-48" />}</colgroup>
        <thead className="bg-slate-100 text-slate-600 text-xs">
          <tr>
            <th className="text-left px-3 py-2">{isParts ? '견적 품목' : '요청 장비 (회차 사양)'}</th><th className="text-left px-3 py-2">{isParts ? '분류' : '항목 · 요청과 다른 점'}</th>
            {qs.map(q => <th key={q.id} className={`text-right px-3 py-2 truncate ${q.adopted ? 'text-emerald-700' : ''}`} title={name(q)}>{name(q)}{q.adopted && ' ✓'}<div className="font-normal text-slate-500">원, VAT 별도</div></th>)}
            {two && <th className="text-right px-3 py-2 truncate" title={`${name(qs[1])} − ${name(qs[0])}`}>차액 (오른쪽 − 왼쪽)</th>}
          </tr>
        </thead>
        <tbody>
          {sum.rows.map((r, i) => {
            const first = i === 0 || rowKey(sum.rows[i - 1]) !== rowKey(r);
            const a = r.amounts[qs[0].id], b = two ? r.amounts[qs[1].id] : null;
            return (
              <tr key={i} className={`${first ? 'border-t border-slate-200' : ''} ${r.category === 'unmapped' ? 'bg-amber-50' : ''}`}>
                <td className="px-3 py-1.5 align-top truncate">{first && <><div className="font-medium text-slate-800 truncate" title={r.name}>{r.name}</div>
                  <div className="text-xs text-slate-400">{r.model}{r.qty != null && ` × ${r.qty}`}{r.spec_item === null && r.category !== 'unmapped' && !isParts && ' (지워짐)'}</div></>}</td>
                <td className="px-3 py-1.5 text-slate-600 align-top">{CAT_LABEL[r.category] || r.category}
                  {qs.filter(q => r.diffs?.[q.id]).map(q => <SpecDiff key={q.id} d={r.diffs[q.id]} vendor={two ? name(q) : ''} />)}
                  {qs.filter(q => r.includes?.[q.id]).map(q => (
                    <div key={`in${q.id}`} className="mt-1 text-xs text-slate-500">{two && <div>{name(q)}</div>}
                      {r.includes[q.id].map(x => <div key={x.row} className="pl-2">{x.row}행 · {x.name} × {x.qty} · {won(x.amount)}원</div>)}
                      {(r.check[q.id] || []).map(t => <div key={t} className="pl-2 font-semibold text-amber-700">{t}</div>)}
                    </div>))}</td>
                {qs.map(q => {
                  const checks = r.check[q.id] || [];
                  return (
                    <td key={q.id} className="px-3 py-1.5 text-right tabular-nums whitespace-nowrap">
                      {checks.length > 0 && <span title={checks.join('\n')} className="text-amber-600 mr-1 cursor-help">⚠</span>}
                      {r.amounts[q.id] == null ? <span className="text-slate-300">—</span> : won(r.amounts[q.id])}
                      {r.source[q.id] === 'direct' && <span className="ml-1 text-[10px] text-slate-400 border border-slate-200 rounded px-1" title="견적에 없어 직접 구매 단가로 넣음">직접</span>}
                    </td>
                  );
                })}
                {two && <td className={`px-3 py-1.5 text-right tabular-nums ${b - a > 0 ? 'text-red-600' : b - a < 0 ? 'text-blue-600' : 'text-slate-400'}`}>
                  {a != null && b != null ? `${b - a > 0 ? '+' : ''}${won(b - a)}` : ''}</td>}
              </tr>
            );
          })}
        </tbody>
        <tfoot className="border-t-2 border-slate-300">
          <tr className="font-bold"><td className="px-3 py-2" colSpan={2}>합계 (공급가, VAT 별도)</td>
            {qs.map(q => <td key={q.id} className="px-3 py-2 text-right tabular-nums">{won(q.total)}</td>)}
            {two && <td className="px-3 py-2 text-right tabular-nums">{`${qs[1].total - qs[0].total > 0 ? '+' : ''}${won(qs[1].total - qs[0].total)}`}</td>}
          </tr>
          <tr className="text-slate-600"><td className="px-3 py-1" colSpan={2}>합계 (VAT 포함)</td>
            {qs.map(q => <td key={q.id} className="px-3 py-1 text-right tabular-nums">{won(q.total_vat)}</td>)}{two && <td />}</tr>
          {COND.map(([k, label]) => (
            <tr key={k} className="text-xs text-slate-600"><td className="px-3 py-1" colSpan={2}>{label}</td>
              {qs.map(q => <td key={q.id} className="px-3 py-1 text-right">{q.conditions?.[k] || '-'}</td>)}{two && <td />}</tr>
          ))}
        </tfoot>
      </table>
    </div>
  );
}

// 요청 사양과 견적의 다른 점: 무엇이 다른지 + 견적서 원문 줄 (2026-12-22, 마우스를 올려야 보이던 것)
function SpecDiff({ d, vendor }) {
  return (
    <div className="mt-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-slate-700">
      {vendor && <div className="text-slate-500">{vendor}</div>}
      {d.items.map(t => <div key={t} className="font-bold text-amber-900">{t}</div>)}
      <div className="mt-1">요청 사양: {d.want || '없음'}</div>
      <div>견적서 원문:{!d.lines.length && ' 없음'}</div>
      {d.lines.map((x, i) => <div key={i} className="pl-2">{x.row}행 · {x.name} × {x.qty}{x.part_no && ` · ${x.part_no}`} · {won(x.amount)}원 (대당)</div>)}
    </div>
  );
}

// 메모리 줄 규격 (2026-12-22): 내역에서 자동으로 읽고, 못 읽은 칸·틀린 칸만 고친다
function MemCell({ ln, onSave }) {
  const [v, setV] = useState(null);
  const lack = !ln.mem.mts || !ln.mem.rank;
  if (!v) return (
    <button onClick={() => setV({ ...ln.mem })} title={ln.mem_edited ? '직접 고친 값 (눌러서 고치기)' : '내역에서 읽은 값 (눌러서 고치기)'}
      className={`text-left whitespace-nowrap rounded border px-1.5 py-0.5 ${lack ? 'border-amber-400 bg-amber-50 text-amber-800' : ln.mem_edited ? 'border-amber-300 bg-yellow-50' : 'border-slate-200 hover:bg-slate-50'}`}>
      {memLabel(ln.mem) || '규격 넣기'}{lack && memLabel(ln.mem) && ` · ${[!ln.mem.mts && '속도', !ln.mem.rank && '랭크'].filter(Boolean).join('·')} 없음`}
    </button>
  );
  return (
    <div className="flex flex-wrap items-center gap-1 min-w-[330px]">
      <MemoryFields value={v} onChange={setV} />
      <button className="px-2 py-1 rounded bg-violet-600 text-white" onClick={() => { onSave(v); setV(null); }}>저장</button>
      {ln.mem_edited && <button className="px-2 py-1 rounded border border-slate-200" onClick={() => { onSave({}); setV(null); }}>자동값으로</button>}
      <button className="px-2 py-1 text-slate-500" onClick={() => setV(null)}>취소</button>
    </div>
  );
}

// 분류 고르기 목록을 쓰임별로 묶음 (2026-12-29 강재규)
const CAT_GROUPS = [['서버 부품', ['mainboard', 'cpu', 'memory', 'disk', 'gpu', 'service']], ['스토리지', ['controller']],
  ['랙·네트워크·S/W', ['item', 'os', 'oracle']], ['금액에 넣지 않음', ['note']]];

// 견적서 소제목('** RACK', '** KVM스위치')으로 줄을 묶음: 줄마다 {head: 묶음 머리 id, sub: 소제목 줄 id}. 소제목이 없는 줄은 sub 없음
const isSub = (ln) => !ln.head && ln.category === 'note' && /^\s*\*\*/.test(ln.desc || '');
function lineTree(lines) {
  const at = {}, subs = {}, heads = {};
  let head = null, sub = null;
  lines.forEach(ln => {
    if (ln.head) { head = ln; sub = null; heads[ln.id] = []; }
    else if (head && ln.group !== head.group) { head = null; sub = null; }
    if (isSub(ln)) { sub = ln; subs[ln.id] = []; }
    at[ln.id] = { head: ln.head ? null : head?.id, sub: isSub(ln) ? null : sub?.id };
    if (!ln.head && head) heads[head.id].push(ln);
    if (!isSub(ln) && !ln.head && sub) subs[sub.id].push(ln);
  });
  return { at, subs, heads };
}

function LinesPane({ qid, noPair = false, only = null, onAll, parts: srcParts = [], showToast, onChanged, onAdmin }) {
  const merged = srcParts.length > 1;   // 합친 견적이면 줄마다 원래 견적서(시트) 표시
  const srcName = Object.fromEntries(srcParts.map(p => [p.id, p.sheet || p.file_name]));
  const src = (x) => (merged ? srcName[x.src_quote ?? qid] || '' : '');
  const [d, setD] = useState(null);
  const [shut, setShut] = useState(() => new Set());   // 접은 묶음 머리·소제목 줄 id
  const load = useCallback(() => apiJson(`/api/reviews/quotes/${qid}/lines/`).then(setD).catch(err => showToast(err.message, 'error')), [qid, showToast]);
  useEffect(() => { load(); }, [load]);
  const groups = useMemo(() => Object.fromEntries((d?.groups || []).map(g => [g.id, g])), [d]);
  const servers = (d?.spec_items || []).filter(s => s.block === 'server');
  const others = (d?.spec_items || []).filter(s => s.block !== 'server');
  const serverGroups = (d?.groups || []).filter(g => g.kind === 'server');
  const save = async (url, payload) => {
    try { await apiJson(url, jsonBody('PUT', payload)); await load(); onChanged(); }
    catch (err) { if (err.adminRequired) onAdmin(() => save(url, payload)); else showToast(err.message, 'error'); }
  };
  const tree = useMemo(() => lineTree(d?.lines || []), [d]);
  if (!d) return <div className="bg-white rounded-xl border border-slate-200 p-6 text-center"><Loader2 className="animate-spin inline text-violet-500" /></div>;
  const flip = (id) => setShut(s => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const heads = Object.keys(tree.heads).map(Number);
  const shown = only ? d.lines.filter(ln => only.includes(ln.id))
    : d.lines.filter(ln => !shut.has(tree.at[ln.id].head) && !shut.has(tree.at[ln.id].sub));
  // 묶음 안에서 짝이 필요한데 없는 줄 수 (접어도 보이게)
  const noMate = (list) => (noPair ? 0 : list.filter(ln => ln.category !== 'note' && ln.amount_supply && !ln.spec_item && !ln.target_group
    && !(groups[ln.group]?.kind === 'server' && !['os', 'oracle'].includes(ln.category))).length);
  const toggle = (id, label) => (only ? label : (
    <button onClick={() => flip(id)} aria-expanded={!shut.has(id)} className="inline-flex items-center gap-1 text-left hover:text-violet-700">
      <ChevronRight size={14} className={`shrink-0 transition-transform ${shut.has(id) ? '' : 'rotate-90'}`} />{label}</button>));
  const lack = (list) => noMate(list) > 0 && <span className="ml-2 text-xs font-semibold text-amber-700">짝 없음 {noMate(list)}</span>;
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-4">
      {only && <div className="flex flex-wrap items-center gap-2 text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
        <AlertTriangle size={14} className="text-amber-600" /> {only.length ? `짝 없는 줄 ${only.length}개만 보는 중입니다. 오른쪽 '짝' 칸에서 구매 사양 줄을 골라 주세요. 맞는 줄이 없으면 요청 사양에 먼저 추가하고 새 회차를 만들어 주세요.` : '모든 줄에 짝이 생겼습니다.'}
        <button onClick={onAll} className="ml-auto underline underline-offset-2">전체 줄 보기</button></div>}
      {!noPair && <div>
        <div className="text-sm font-bold text-slate-700 mb-1">서버 묶음 ↔ 구매 사양 서버 줄</div>
        <p className="text-xs text-slate-500 mb-2">같은 사양 서버가 여러 줄이면 묶음 수량만큼 고릅니다. 고른 줄마다 대당 금액이 들어갑니다.</p>
        {serverGroups.map(g => (
          <div key={g.id} className="flex flex-wrap items-center gap-1.5 py-1.5 border-t border-slate-100">
            <span className="font-medium text-sm w-56 truncate" title={g.desc}>{g.label} × {g.qty}
              {src(g) && <span className="ml-1 text-[10px] font-normal text-violet-600" title="원래 견적서">[{src(g)}]</span>}</span>
            {servers.map(s => {
              const on = g.spec_items.includes(s.id);
              return (
                <button key={s.id} onClick={() => save(`/api/reviews/quote-groups/${g.id}/`, { spec_items: on ? g.spec_items.filter(x => x !== s.id) : [...g.spec_items, s.id] })}
                  className={`px-2 py-0.5 rounded-full text-xs border ${on ? 'bg-violet-600 border-violet-600 text-white' : 'border-slate-200 text-slate-500 hover:bg-slate-50'}`}>{s.name || s.model}</button>
              );
            })}
            {g.spec_items.length !== g.qty && <span className="text-xs text-amber-700">⚠ {g.spec_items.length}/{g.qty}</span>}
          </div>
        ))}
      </div>}
      {!only && heads.length > 0 && <div className="flex justify-end gap-2 text-xs">
        <button onClick={() => setShut(new Set(heads))} className="px-2 py-1 rounded border border-slate-200 text-slate-600 hover:bg-slate-50">모두 접기</button>
        <button onClick={() => setShut(new Set())} className="px-2 py-1 rounded border border-slate-200 text-slate-600 hover:bg-slate-50">모두 펼치기</button></div>}
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="bg-slate-100 text-slate-600"><tr>
            {merged && <th className="px-2 py-1.5 text-left">원본</th>}<th className="px-2 py-1.5 text-left">행</th><th className="px-2 py-1.5 text-left">묶음</th><th className="px-2 py-1.5 text-left">A열·P/N</th>
            <th className="px-2 py-1.5 text-left">내역</th><th className="px-2 py-1.5 text-left">메모리 규격</th><th className="px-2 py-1.5 text-right">수량</th><th className="px-2 py-1.5 text-right">공급 금액 (VAT 별도)</th>
            <th className="px-2 py-1.5 text-left">분류</th>{!noPair && <th className="px-2 py-1.5 text-left">짝 (구매 사양 / 교체 대상)</th>}
          </tr></thead>
          <tbody>
            {shown.map(ln => {
              if (isSub(ln)) {   // 견적서 소제목: 품목이 아니므로 분류·짝 칸 없이 소계만
                const kids = tree.subs[ln.id] || [];
                return (
                  <tr key={ln.id} className="border-t border-slate-200 bg-violet-50/60 text-slate-700">
                    {merged && <td className="px-2 py-1.5 text-violet-600">{src(ln)}</td>}
                    <td className="px-2 py-1.5 text-slate-400">{ln.row}</td><td /><td />
                    <td className="px-2 py-1.5 font-bold" colSpan={2}>{toggle(ln.id, ln.desc.replace(/^[\s*]+/, '').trim())}
                      <span className="ml-2 font-normal text-slate-500">{kids.filter(k => k.category !== 'note').length}개 품목</span>{lack(kids)}</td>
                    <td /><td className="px-2 py-1.5 text-right tabular-nums font-bold whitespace-nowrap">{won(kids.reduce((a, k) => a + (k.category === 'note' ? 0 : k.amount_supply || 0), 0))}</td>
                    <td className="px-2 py-1.5 text-slate-500">소계</td>{!noPair && <td />}
                  </tr>
                );
              }
              const g = groups[ln.group];
              const inServer = g?.kind === 'server' && !['os', 'oracle'].includes(ln.category);
              const parts = !inServer && ['memory', 'disk'].includes(ln.category);
              return (
                <tr key={ln.id} className={`border-t border-slate-100 ${ln.head ? 'bg-slate-50 font-bold' : ''} ${ln.category === 'note' ? 'text-slate-400' : ''}`}>
                  {merged && <td className="px-2 py-1 max-w-[120px] truncate text-violet-600" title={src(ln)}>{src(ln)}</td>}
                  <td className="px-2 py-1">{ln.row}</td>
                  <td className="px-2 py-1 max-w-[140px] truncate" title={g?.label || g?.desc}>{ln.head ? '' : (g?.label || g?.desc || '')}</td>
                  <td className="px-2 py-1 whitespace-nowrap">{ln.label}</td>
                  <td className={`px-2 py-1 max-w-[380px] truncate ${!only && tree.at[ln.id].sub ? 'pl-7' : ''}`} title={ln.desc}>{ln.head ? <>{toggle(ln.id, ln.desc)}{lack(tree.heads[ln.id] || [])}</> : ln.desc}</td>
                  <td className="px-2 py-1">{ln.mem && <MemCell ln={ln} onSave={(mem) => save(`/api/reviews/quote-lines/${ln.id}/`, { mem })} />}</td>
                  <td className="px-2 py-1 text-right">{ln.qty ?? ''}</td>
                  <td className="px-2 py-1 text-right tabular-nums whitespace-nowrap">{won(ln.amount_supply)}{ln.per_unit && <span className="text-slate-400" title="대당 금액"> /대</span>}</td>
                  <td className="px-2 py-1">{ln.head ? <span className="text-slate-400">묶음 머리</span> : (
                    <select value={ln.category} onChange={e => save(`/api/reviews/quote-lines/${ln.id}/`, { category: e.target.value })}
                      className={`border rounded px-1 py-0.5 ${ln.category !== ln.auto_category ? 'border-amber-400 bg-amber-50' : 'border-slate-200'}`}>
                      {CAT_GROUPS.map(([gl, ks]) => <optgroup key={gl} label={gl}>{d.categories.filter(([k]) => ks.includes(k)).map(([k, label]) => <option key={k} value={k}>{label}</option>)}</optgroup>)}
                    </select>)}</td>
                  {!noPair && <td className="px-2 py-1">
                    {ln.head || ln.category === 'note' ? null : inServer ? <span className="text-slate-400">서버 묶음</span> : parts ? (
                      <select value={ln.target_group || ''} onChange={e => save(`/api/reviews/quote-lines/${ln.id}/`, { target_group: e.target.value || null })}
                        className={`border rounded px-1 py-0.5 ${ln.warn ? 'border-amber-400 bg-amber-50' : 'border-slate-200'}`}>
                        <option value="">교체 대상 서버 묶음…</option>
                        {serverGroups.map(sg => <option key={sg.id} value={sg.id}>{sg.label} × {sg.qty}{src(sg) && ` [${src(sg)}]`}</option>)}
                      </select>
                    ) : (
                      <select value={ln.spec_item || ''} onChange={e => save(`/api/reviews/quote-lines/${ln.id}/`, { spec_item: e.target.value || null })}
                        className={`border rounded px-1 py-0.5 max-w-[220px] ${!ln.spec_item ? 'border-amber-400 bg-amber-50' : 'border-slate-200'}`}>
                        <option value="">(짝 없음)</option>
                        {others.map(s => <option key={s.id} value={s.id}>{s.name || s.model} · {s.model}</option>)}
                      </select>
                    )}
                    {ln.warn && <span className="ml-1 text-amber-700">{ln.warn}</span>}
                  </td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// 견적서 스토리지 줄 → 구매 사양에 추가 (2026-12-29 강재규): 견적에서 읽은 값을 사람이 확인·수정한 뒤 넣음
const DISK_TYPES = ['M.2', 'NVMe', 'SSD', 'HDD'];
function AddStorage({ d, onSave, onClose, busy }) {
  const [v, setV] = useState({ name: '', usage: '', maker: d.maker, model: d.model, qty: d.qty, project: d.projects[0]?.id ?? null,
    disks: d.disks.length ? d.disks : [{ type: '', size: '', unit: 'TB', count: '' }] });
  const set = (k, x) => setV(s => ({ ...s, [k]: x }));
  const setDisk = (i, k, x) => setV(s => ({ ...s, disks: s.disks.map((dk, j) => (j === i ? { ...dk, [k]: x } : dk)) }));
  const box = 'mt-1 w-full border border-slate-300 rounded px-2 py-1.5 text-sm text-slate-800';
  const small = 'w-full border border-slate-300 rounded px-1.5 py-1 text-sm';
  const field = (k, label, more = {}) => <label className="text-xs text-slate-600">{label}<input value={v[k] ?? ''} onChange={e => set(k, e.target.value)} className={box} {...more} /></label>;
  const models = d.makers[v.maker] || [];
  return (
    <div className="fixed inset-0 z-[110] bg-slate-900/30 flex items-center justify-center" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="구매 사양에 스토리지 추가" className="bg-white rounded-2xl shadow-2xl p-5 w-[760px] max-w-[95vw] max-h-[92vh] overflow-auto" onClick={e => e.stopPropagation()}>
        <div className="text-base font-bold text-slate-800">구매 사양에 스토리지 추가</div>
        <p className="text-sm text-slate-600 mt-1">심의 구매 사양이 바뀝니다. 견적서에서 읽은 값이니 확인하고 고쳐 주세요. 추가한 사람과 날짜가 남습니다.</p>
        {d.has_storage.length > 0 && <p className="mt-2 text-sm text-amber-800 flex gap-1"><AlertTriangle size={15} className="mt-0.5 shrink-0" />이미 구매 사양에 스토리지가 있습니다: {d.has_storage.join(', ')}. 같은 장비면 추가하지 말고 줄 보기에서 짝을 골라 주세요.</p>}
        {d.checks.map(t => <p key={t} className="mt-2 text-sm text-amber-800 flex gap-1"><AlertTriangle size={15} className="mt-0.5 shrink-0" />{t}. 업체에 확인해 주세요.</p>)}
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mt-3">
          {field('maker', '제조사', { list: 'add-sto-maker' })}{field('model', '모델 (필수)', { list: 'add-sto-model' })}{field('qty', '수량', { type: 'number', min: 1 })}
          {field('name', '장비명', { placeholder: '예: ADMS-STG' })}{field('usage', '용도')}
          {d.projects.length > 0 && <label className="text-xs text-slate-600">과제<select value={v.project ?? ''} onChange={e => set('project', Number(e.target.value))} className={box}>
            {d.projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}
          <datalist id="add-sto-maker">{Object.keys(d.makers).map(m => <option key={m} value={m} />)}</datalist>
          <datalist id="add-sto-model">{models.map(m => <option key={m} value={m} />)}</datalist>
        </div>
        {models.length > 0 && v.model && !models.includes(v.model) && <p className="mt-1 text-xs text-amber-700">기준정보 모델 목록에 없는 이름입니다. 목록에 같은 모델이 있으면 골라 주세요.</p>}
        <table className="w-full mt-4 text-sm"><thead className="text-xs text-slate-600 text-left"><tr>{['디스크 종류', '크기', '단위', '개수', 'Usable', '단위', ''].map((h, i) => <th key={i} className={`font-normal pr-2 pb-1 whitespace-nowrap ${[0, 2, 5].includes(i) ? 'min-w-[88px]' : ''}`}>{h}</th>)}</tr></thead>
          <tbody>{v.disks.map((dk, i) => (
            <tr key={i}>
              <td className="pr-2 pb-1"><select aria-label="디스크 종류" value={dk.type || ''} onChange={e => setDisk(i, 'type', e.target.value)} className={small}><option value="">선택</option>{DISK_TYPES.map(t => <option key={t}>{t}</option>)}</select></td>
              <td className="pr-2 pb-1"><input aria-label="크기" value={dk.size ?? ''} onChange={e => setDisk(i, 'size', e.target.value)} className={small} /></td>
              <td className="pr-2 pb-1"><select aria-label="크기 단위" value={dk.unit || 'TB'} onChange={e => setDisk(i, 'unit', e.target.value)} className={small}><option>TB</option><option>GB</option></select></td>
              <td className="pr-2 pb-1"><input aria-label="개수" value={dk.count ?? ''} onChange={e => setDisk(i, 'count', e.target.value)} className={small} /></td>
              <td className="pr-2 pb-1"><input aria-label="Usable" value={dk.usable_in ?? ''} onChange={e => setDisk(i, 'usable_in', e.target.value)} className={small} /></td>
              <td className="pr-2 pb-1"><select aria-label="Usable 단위" value={dk.usable_unit || 'TB'} onChange={e => setDisk(i, 'usable_unit', e.target.value)} className={small}><option>TB</option><option>GB</option></select></td>
              <td className="pb-1">{v.disks.length > 1 && <button title="디스크 줄 삭제" onClick={() => set('disks', v.disks.filter((_, j) => j !== i))} className="p-1 text-slate-500 hover:text-red-600"><Trash2 size={14} /></button>}</td>
            </tr>))}</tbody></table>
        <button onClick={() => set('disks', [...v.disks, { type: '', size: '', unit: 'TB', count: '' }])} className="text-xs text-violet-700 font-bold">+ 디스크 줄</button>
        <div className="mt-3 rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-xs text-slate-700">
          <div className="font-bold">견적서 내용</div>
          <div>{d.desc} · {won(d.amount)}원 (VAT 별도)</div>
          {d.notes.map(n => <div key={n.row}>{n.row}행 · {n.text}{n.qty != null && ` × ${n.qty}`}</div>)}
        </div>
        <div className="flex justify-end gap-2 mt-4">
          <Btn onClick={onClose}>취소</Btn>
          <button onClick={() => onSave(d.line, v)} disabled={!!busy || !String(v.model).trim() || !(Number(v.qty) > 0)} className="px-4 py-1.5 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">{busy ? '추가 중…' : '구매 사양에 추가'}</button>
        </div>
      </div>
    </div>
  );
}

function DirectPrices({ onClose, showToast }) {
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { apiJson('/api/catalog/direct-prices/').then(d => setRows(d.prices)).catch(err => showToast(err.message, 'error')); }, [showToast]);
  const set = (k, f, v) => setRows(rs => rs.map(r => (r.key === k ? { ...r, [f]: v } : r)));
  const save = async () => {
    setBusy(true);
    try { const d = await apiJson('/api/catalog/direct-prices/', jsonBody('PUT', { prices: rows })); setRows(d.prices); showToast('직접 구매 단가를 저장했습니다.'); onClose(); }
    catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[110] bg-slate-900/30 flex items-center justify-center" onClick={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl p-5 w-[760px] max-w-[95vw]" onClick={e => e.stopPropagation()}>
        <div className="text-base font-bold text-slate-800">직접 구매 단가</div>
        <p className="text-xs text-slate-500 mt-1 mb-3">우리가 직접 사는 OS·Oracle 라이선스 단가(공급가, VAT 별도)입니다. 업체 견적에 OEM 줄이 없으면 이 단가 × 사양 수량을 비용 표에 넣습니다.</p>
        {!rows ? <Loader2 className="animate-spin text-violet-500" /> : (
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500"><tr><th className="text-left py-1">제품</th><th className="text-left">수량 기준</th><th className="text-right">단가 (원, VAT 별도)</th><th className="text-left pl-3">기준일</th></tr></thead>
            <tbody>{rows.map(r => (
              <tr key={r.key} className="border-t border-slate-100">
                <td className="py-1.5">{r.name}</td><td className="text-xs text-slate-500">{r.unit}</td>
                <td className="text-right"><input type="number" min="0" value={r.unit_price ?? ''} onChange={e => set(r.key, 'unit_price', e.target.value === '' ? null : Number(e.target.value))}
                  className="w-36 border border-slate-200 rounded px-2 py-1 text-right" /></td>
                <td className="pl-3"><input type="date" value={r.base_date || ''} onChange={e => set(r.key, 'base_date', e.target.value)} className="border border-slate-200 rounded px-2 py-1" /></td>
              </tr>
            ))}</tbody>
          </table>
        )}
        <div className="flex justify-end gap-2 mt-4">
          <Btn onClick={onClose}>닫기</Btn>
          <button onClick={save} disabled={busy || !rows} className="px-4 py-1.5 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">{busy ? '저장 중…' : '저장'}</button>
        </div>
      </div>
    </div>
  );
}

