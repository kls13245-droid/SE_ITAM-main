import { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2, ChevronDown, ChevronRight, CheckCircle2, Unlock, Lock, Check, Trash2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input, RESULTS, RESULT_ORDER, BLOCK_LABEL, SAME_CONFIRMED, fmtDate } from './receivingUi';

/*
 * ③ 비교표: 제품 줄(장비명·모델·대수) 아래 항목 줄(CPU·메모리…). 다른 줄만 색.
 * 일치가 아니면 사유가 있어야 확정할 수 있다. '확인 필요'는 보고 같으면 「같음 확인」.
 */

function Badge({ result }) {
  const r = RESULTS[result] || { label: result, cls: 'bg-slate-50 text-slate-600 border-slate-200' };
  return <span className={`inline-block text-xs font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${r.cls}`}>{r.label}</span>;
}

// 자주 쓰는 사유 (직접 적어도 됨). '상위 대체' = 재고 때문에 SSD 대신 NVMe처럼 상위 규격이 온 것 (2026-12-22)
const UPGRADE = '상위 대체 (재고)';
const REASONS = [UPGRADE, '대체 모델', '단종', '고객 요청'];

function ReasonCell({ line, locked, onSaved, showToast }) {
  const [val, setVal] = useState(line.reason || '');
  const [saving, setSaving] = useState(false);
  if (line.result === 'same') return null;
  if (line.result === 'added') return <span className="text-xs text-slate-400">심의에 없는 품목 — 참고만, 사유 없이 확정</span>;
  const save = (v) => {
    if ((v || '') === (line.reason || '')) return;
    setSaving(true);
    apiJson(`/api/receiving/lines/${line.id}/`, jsonBody('PUT', { reason: v }))
      .then(onSaved)
      .catch((e) => { showToast(e.message, 'error'); setVal(line.reason || ''); })
      .finally(() => setSaving(false));
  };
  if (locked) return <span className="text-sm text-slate-700">{line.reason || <span className="text-slate-400">—</span>}</span>;
  return (
    <div>
    <div className="flex items-center gap-1.5">
      <input list="receiving-reasons" className={`${input} w-full min-w-[180px] ${line.needs_reason ? 'border-amber-400 bg-amber-50/40' : ''}`} value={val}
        placeholder={line.result === 'unsure' ? '보고 판단한 내용' : '사유 (대체 모델, 단종, 고객 요청 …)'}
        onChange={(e) => setVal(e.target.value)} onBlur={() => save(val)}
        onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
      {line.result === 'unsure' && !line.reason && (
        <button className="text-xs whitespace-nowrap text-emerald-700 border border-emerald-300 rounded px-1.5 py-0.5 hover:bg-emerald-50"
          onClick={() => { setVal(SAME_CONFIRMED); save(SAME_CONFIRMED); }} title="보고 같다고 판단">
          <Check size={12} className="inline" /> 같음 확인
        </button>
      )}
      {line.upgrade && !line.reason && (
        <button className="text-xs whitespace-nowrap text-orange-800 border border-orange-300 rounded px-1.5 py-0.5 hover:bg-orange-50"
          onClick={() => { setVal(UPGRADE); save(UPGRADE); }} title="재고 때문에 심의보다 상위 규격이 납품됨">상위 대체</button>
      )}
      {saving && <Loader2 size={13} className="animate-spin text-slate-400" />}
    </div>
    {line.upgrade && <div className="text-xs text-amber-700 mt-1">디스크 종류가 바뀌었습니다. CIS 코드도 확인해 주세요.</div>}
    </div>
  );
}

export default function ReceivingCompare({ roundId, po, onChanged, showToast, onDelete }) {
  const [round, setRound] = useState(null);
  const [onlyDiff, setOnlyDiff] = useState(false);
  const [filter, setFilter] = useState(null);
  const [closed, setClosed] = useState({});
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);   // 확정 직후 안내 {units}

  const load = useCallback(() => apiJson(`/api/receiving/rounds/${roundId}/`).then(setRound)
    .catch((e) => showToast(e.message, 'error')), [roundId, showToast]);
  useEffect(() => { load(); }, [load]);

  const groups = useMemo(() => {
    if (!round) return [];
    const kids = {};
    round.lines.filter((l) => l.level === 'ITEM').forEach((l) => { (kids[l.parent_id] ||= []).push(l); });
    return round.lines.filter((l) => l.level === 'PRODUCT').map((p) => ({ p, items: kids[p.id] || [] }));
  }, [round]);

  const counts = useMemo(() => {
    const c = {};
    (round?.lines || []).forEach((l) => { c[l.result] = (c[l.result] || 0) + 1; });
    return c;
  }, [round]);

  if (!round) return <section className="bg-white border border-slate-200 rounded-xl p-6 text-center"><Loader2 className="animate-spin inline text-slate-400" /></section>;

  const locked = round.status === 'CONFIRMED';
  const show = (l) => (!onlyDiff || l.result !== 'same') && (!filter || l.result === filter);
  const visible = groups
    .map(({ p, items }) => ({ p, items: items.filter(show), any: show(p) || items.some(show) }))
    .filter((g) => g.any);
  const replaceLine = (ln) => {
    setRound((r) => {
      const lines = r.lines.map((x) => (x.id === ln.id ? { ...x, ...ln } : x));
      return { ...r, lines, missing_reasons: lines.filter((x) => x.needs_reason).length };
    });
  };
  const confirm = () => {
    setBusy(true);
    apiJson(`/api/receiving/rounds/${round.id}/confirm/`, jsonBody('POST', {}))
      .then((r) => { setDone({ units: r.units_created }); load(); onChanged(); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setBusy(false));
  };
  const reopen = () => {
    setBusy(true);
    apiJson(`/api/receiving/rounds/${round.id}/reopen/`, jsonBody('POST', {}))
      .then(() => { setDone(null); load(); onChanged(); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setBusy(false));
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl">
      <datalist id="receiving-reasons">{REASONS.map(r => <option key={r} value={r} />)}</datalist>
      <div className="p-4 border-b border-slate-200">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-xs font-semibold text-slate-500">③ 비교 · 사유 · 확정</div>
            <h3 className="font-bold text-slate-800">심의 자료 ↔ 납품확인서 {locked && <span className="ml-1 text-sm text-emerald-700 font-semibold"><Lock size={13} className="inline" /> 확정됨</span>}</h3>
            {po && round.base_doc_id !== po.id && <p className="text-xs text-amber-700 mt-0.5">이 비교는 이전 심의 자료 기준입니다. 납품확인서 줄의 「최신 심의 자료와 다시 비교」를 누르세요.</p>}
          </div>
          <div className="flex items-center gap-3">
            <label className="text-sm text-slate-600 flex items-center gap-1.5">
              <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} /> 다른 줄만 보기
            </label>
            <button className="text-xs text-slate-400 hover:text-red-600 inline-flex items-center gap-1" onClick={() => onDelete('round', round.id, '비교표')} title="이 비교표 삭제">
              <Trash2 size={13} /> 비교표 삭제
            </button>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5">
          <button onClick={() => setFilter(null)} className={`text-xs px-2.5 py-1 rounded-full border ${!filter ? 'bg-slate-800 text-white border-slate-800' : 'bg-white text-slate-600 border-slate-300'}`}>전체 {round.lines.length}</button>
          {RESULT_ORDER.filter((k) => counts[k]).map((k) => (
            <button key={k} onClick={() => setFilter(filter === k ? null : k)}
              className={`text-xs px-2.5 py-1 rounded-full border ${filter === k ? 'ring-2 ring-slate-400' : ''} ${RESULTS[k].cls}`}>
              {RESULTS[k].label} {counts[k]}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-600 text-left">
            <tr><th className="px-3 py-2 w-56">제품 · 항목</th><th className="px-3 py-2">심의 자료</th><th className="px-3 py-2">납품확인서</th><th className="px-3 py-2">결과</th><th className="px-3 py-2 w-80">사유</th></tr>
          </thead>
          <tbody>
            {visible.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">조건에 맞는 줄이 없습니다.</td></tr>}
            {visible.map(({ p, items }) => {
              const isClosed = closed[p.id] ?? false;
              return [
                <tr key={p.id} className={`border-t-2 border-slate-200 ${p.result === 'same' ? 'bg-slate-50/60' : 'bg-red-50/30'}`}>
                  <td className="px-3 py-2">
                    <button className="flex items-start gap-1 text-left" onClick={() => setClosed((c) => ({ ...c, [p.id]: !isClosed }))} disabled={!items.length}>
                      {items.length ? (isClosed ? <ChevronRight size={15} className="mt-0.5" /> : <ChevronDown size={15} className="mt-0.5" />) : <span className="w-[15px]" />}
                      <span><span className="font-semibold text-slate-800">{p.name || BLOCK_LABEL[p.block] || '제품'}</span>
                        <span className="block text-xs text-slate-500">{BLOCK_LABEL[p.block] || p.block}</span></span>
                    </button>
                  </td>
                  <td className="px-3 py-2 min-w-[150px]">{p.base_value || <span className="text-slate-400">(심의 자료에 없음)</span>}</td>
                  <td className="px-3 py-2 min-w-[200px]">{p.target_value || <span className="text-slate-400">(납품 안 됨)</span>}</td>
                  <td className="px-3 py-2"><Badge result={p.result} /></td>
                  <td className="px-3 py-2"><ReasonCell key={`${p.id}:${p.reason}`} line={p} locked={locked} onSaved={replaceLine} showToast={showToast} /></td>
                </tr>,
                ...(isClosed ? [] : items.map((l) => (
                  <tr key={l.id} className="border-t border-slate-100">
                    <td className="px-3 py-1.5 pl-9 text-slate-600">{l.field}</td>
                    <td className="px-3 py-1.5 min-w-[150px]">{l.base_value || <span className="text-slate-400">—</span>}</td>
                    <td className="px-3 py-1.5 min-w-[200px]">{l.target_value || <span className={l.result === 'unsure' ? 'text-amber-700' : 'text-slate-400'}>{l.result === 'unsure' ? '납품확인서에서 못 찾음' : '—'}</span>}</td>
                    <td className="px-3 py-1.5"><Badge result={l.upgrade ? 'upgrade' : l.result} /></td>
                    <td className="px-3 py-1.5"><ReasonCell key={`${l.id}:${l.reason}`} line={l} locked={locked} onSaved={replaceLine} showToast={showToast} /></td>
                  </tr>
                ))),
              ];
            })}
          </tbody>
        </table>
      </div>

      <div className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-t rounded-b-xl ${locked ? 'bg-emerald-50' : 'bg-slate-50'}`}>
        {locked ? (
          <>
            <div className="text-sm text-emerald-800">
              <CheckCircle2 size={16} className="inline mr-1" /> 납품 확인 완료 · {round.confirmed_by} · {fmtDate(round.confirmed_at)}
              {done && <span className="block text-xs mt-0.5">입고 장비 {done.units}대가 만들어져 사내 셋업 대기로 넘어갔습니다. S/N·호스트명·IP는 2단계에서 채웁니다.</span>}
            </div>
            <button className={btnGhost} onClick={reopen} disabled={busy}><Unlock size={14} /> 확정 풀기</button>
          </>
        ) : (
          <>
            <div className="text-sm text-slate-600">
              {round.missing_reasons > 0 ? <>사유가 필요한 줄 <b className="text-amber-700">{round.missing_reasons}개</b> 남음</> : '모든 차이에 사유가 있습니다.'}
            </div>
            <button className={btnPrimary} onClick={confirm} disabled={busy || round.missing_reasons > 0}>
              {busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />} 납품 확인 확정
            </button>
          </>
        )}
      </div>
    </section>
  );
}
