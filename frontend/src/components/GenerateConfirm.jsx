import { AlertTriangle, GitCompare, FileText, X } from 'lucide-react';

/*
 * 만들기 전 확인 (2026-12-11): 마지막으로 만든 뒤 올린 수정본에 ITAM 값과 다른 칸이 남아 있으면 보여 준다.
 *  그대로 만들면 ITAMS 표·시트는 ITAM 값으로 다시 만들어져 수동으로 고친 값이 덮인다.
 *  - 바뀐 값 보기: 수정본 비교 창(RevisionDiff)을 열어 골라 반영
 *  - ITAM 값으로 만들기: 그대로 진행 (그 뒤로 이 수정본은 다시 묻지 않음)
 */
export default function GenerateConfirm({ pending, onOpenDiff, onProceed, onClose }) {
  const total = pending.reduce((n, p) => n + p.count, 0);
  const unknown = pending.filter(p => p.need_version).length;
  const fileLabel = (k) => k.split('+').map(x => (x === 'xlsx' ? '배포용 엑셀' : 'PPT')).join(' + ');
  return (
    <div className="fixed inset-0 z-[90] bg-slate-900/40 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="만들기 전 확인">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="px-6 py-4 border-b border-slate-100 flex items-start gap-3">
          <AlertTriangle size={20} className="text-amber-600 mt-0.5" />
          <div className="flex-1 min-w-0">
            <div className="text-lg font-bold text-slate-800">
              {total > 0 ? `수동으로 고친 값과 ITAM 값이 다른 곳이 ${total}건 있습니다` : '아직 비교하지 못한 수정본이 있습니다'}
              {total > 0 && unknown > 0 && ` · 비교 못 한 수정본 ${unknown}개`}
            </div>
            <p className="text-sm text-slate-500 mt-0.5">
              이대로 만들면 ITAMS가 만드는 표·시트는 <b>지금 ITAM 값</b>으로 다시 만들어집니다. 수정본 값을 살리려면 먼저 '바뀐 값 보기'에서 골라 반영해 주세요.
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-5">
          {pending.map(p => (
            <div key={p.output_id}>
              <div className="flex items-center justify-between gap-3 mb-2">
                <div className="text-sm font-bold text-slate-700">
                  {p.version ? `v${p.version} ` : ''}{fileLabel(p.file_kind)} 수정본 · {p.count}건
                  {p.conflicts > 0 && <span className="ml-2 text-xs text-red-600 font-medium">양쪽 변경 {p.conflicts}건</span>}
                </div>
                <button onClick={() => onOpenDiff(p)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-sm font-medium hover:bg-amber-100">
                  <GitCompare size={14} /> 바뀐 값 보기·반영
                </button>
              </div>
              {p.need_version && (
                <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 mb-2">
                  어느 버전을 고친 파일인지 몰라 비교하지 못했습니다. '바뀐 값 보기·반영'에서 원본 버전을 골라 주세요.
                </div>
              )}
              {p.changes.length > 0 && <table className="w-full text-sm border border-slate-200 rounded-lg overflow-hidden">
                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr><th className="px-2 py-2 text-left">대상</th><th className="px-2 py-2 text-left">항목</th>
                    <th className="px-2 py-2 text-left">수정본 (수동)</th><th className="px-2 py-2 text-left">지금 ITAM (만들 값)</th></tr>
                </thead>
                <tbody>
                  {p.changes.map((c, i) => (
                    <tr key={i} className="border-t border-slate-100">
                      <td className="px-2 py-1.5 font-medium text-slate-800">{c.target}</td>
                      <td className="px-2 py-1.5 text-slate-600">{c.group === '리소스 산정' ? `리소스 산정 · ${c.label}` : c.label}
                        {p.file_kind.includes('+') && c.src && <span className="ml-1 text-xs text-slate-400">({c.src})</span>}</td>
                      <td className="px-2 py-1.5 text-violet-700 font-medium break-all">{c.after}</td>
                      <td className={`px-2 py-1.5 break-all ${c.status === 'conflict' ? 'text-red-600' : 'text-slate-600'}`}>{c.current}</td>
                    </tr>
                  ))}
                </tbody>
              </table>}
              {p.count > p.changes.length && <div className="text-xs text-slate-400 mt-1">외 {p.count - p.changes.length}건은 '바뀐 값 보기'에서 확인</div>}
            </div>
          ))}
        </div>
        <div className="px-6 py-4 border-t border-slate-100 flex items-center justify-between gap-3">
          <p className="text-xs text-slate-500">ITAM 값으로 만들면 이 수정본은 다음부터 다시 묻지 않습니다.</p>
          <div className="flex gap-2 shrink-0">
            <button onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">취소</button>
            <button onClick={onProceed} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-800 text-white text-sm font-bold">
              <FileText size={14} /> ITAM 값으로 만들기
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
