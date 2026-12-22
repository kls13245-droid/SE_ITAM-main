import { AlertTriangle, CheckCircle2, FileText, Receipt, X } from 'lucide-react';

/*
 * 심의 화면의 견적 상태 (2026-12-22 강재규)
 *  - 회차·받은 견적서·채택 업체와 금액을 심의 화면에서도 보여 준다 (전에는 견적 창을 열어야 알 수 있었음)
 *  - 견적을 받은 뒤 심의에서 줄을 더하면 그 줄은 비용 표 단가가 빈다 → 줄 이름과 까닭을 경고
 */
const won = (v) => Math.round(v).toLocaleString('ko-KR');

function MissingRows({ rows, max = 100 }) {
  return (
    <ul className="text-sm divide-y divide-amber-100">
      {rows.slice(0, max).map(m => (
        <li key={m.id} className="py-1 flex flex-wrap gap-x-2">
          <b className="text-slate-800">{m.name || m.model}</b>
          {m.name && m.model && <span className="text-slate-600">{m.model}{m.qty != null && ` × ${m.qty}`}</span>}
          <span className="ml-auto text-amber-800">{m.reason}</span>
        </li>
      ))}
      {rows.length > max && <li className="py-1 text-amber-800">외 {rows.length - max}줄</li>}
    </ul>
  );
}

export default function ReviewQuoteStatus({ q, onOpen }) {
  if (!q?.round) return null;
  const missing = q.missing || [];
  const un = q.unmapped || [];   // 채택 견적에 있지만 구매 사양과 짝이 없어 PPT에 안 들어가는 줄
  const a = q.adopted;
  const later = a && q.round.no > a.round;   // 채택 뒤에 새 회차를 만들었는데 아직 채택 전
  return (
    <div className="mb-4 space-y-2">
      <div className={`flex flex-wrap items-center gap-2 rounded-lg border px-4 py-2.5 text-sm ${a ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-slate-200 bg-slate-50 text-slate-700'}`}>
        {a ? <CheckCircle2 size={16} className="text-emerald-600" /> : <Receipt size={16} className="text-slate-500" />}
        {a ? <span>견적 {a.round}차 · <b>{a.vendor}</b> 채택 · <b className="tabular-nums">{won(a.total)}원</b> VAT 별도 <span className="text-emerald-800">(VAT 포함 {won(a.total * 1.1)}원)</span></span>
          : <span>견적 {q.round.no}차 · {q.quotes.length ? `받은 견적 ${q.quotes.length}건 (${q.quotes.join(', ')}) · 아직 채택하지 않음` : '받은 견적서 없음'}</span>}
        {later && <span className="text-amber-800">{q.round.no}차는 아직 채택 전이라 {a.round}차 금액을 씁니다</span>}
        {onOpen && <button onClick={onOpen} className="ml-auto text-sm font-medium underline underline-offset-2">견적 보기</button>}
      </div>
      {un.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3" role="status">
          <div className="flex items-center gap-2 text-sm font-bold text-amber-900 mb-1">
            <AlertTriangle size={16} className="text-amber-600 shrink-0" /> 채택 견적 중 {un.length}줄({won(un.reduce((n, u) => n + u.amount, 0))}원, VAT 별도)은 구매 사양과 짝이 없어 PPT 비용 표에 들어가지 않습니다.
          </div>
          <ul className="text-sm divide-y divide-amber-100">{un.slice(0, 5).map(u => (
            <li key={u.id} className="py-1 flex flex-wrap gap-x-2"><span className="text-slate-800">{u.desc || u.part_no}</span>
              <b className="tabular-nums">{won(u.amount)}원</b><span className="ml-auto text-amber-800">{u.reason}</span></li>))}
            {un.length > 5 && <li className="py-1 text-amber-800">외 {un.length - 5}줄</li>}</ul>
          <p className="text-xs text-slate-600 mt-1">'견적 보기' › '짝 지정하기'에서 정할 수 있습니다.</p>
        </div>
      )}
      {missing.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3" role="status">
          <div className="flex items-center gap-2 text-sm font-bold text-amber-900 mb-1">
            <AlertTriangle size={16} className="text-amber-600" /> 채택 견적에 단가가 없는 구매 사양이 {missing.length}줄 있습니다. PPT 비용 표에서 이 줄의 단가가 빕니다.
          </div>
          <MissingRows rows={missing} max={5} />
        </div>
      )}
    </div>
  );
}

export function MissingConfirm({ rows, onClose, onProceed, onOpenQuotes }) {
  return (
    <div className="fixed inset-0 z-[90] bg-slate-900/40 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="견적 단가 확인">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-xl max-h-[85vh] flex flex-col">
        <div className="px-6 py-4 border-b border-slate-100 flex items-start gap-3">
          <AlertTriangle size={20} className="text-amber-600 mt-0.5" />
          <div className="flex-1">
            <div className="text-lg font-bold text-slate-800">단가가 없는 구매 사양이 {rows.length}줄 있습니다</div>
            <p className="text-sm text-slate-600 mt-0.5">이대로 만들면 비용 표에서 아래 줄의 단가·금액이 빕니다. 새 회차로 견적을 다시 받거나, 만든 뒤 직접 채워 주세요.</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-3"><MissingRows rows={rows} /></div>
        <div className="px-6 py-4 border-t border-slate-100 flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">취소</button>
          <button onClick={onOpenQuotes} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-violet-300 text-violet-700 text-sm font-bold"><Receipt size={14} /> 견적 보기</button>
          <button onClick={onProceed} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-800 text-white text-sm font-bold"><FileText size={14} /> 그대로 만들기</button>
        </div>
      </div>
    </div>
  );
}
