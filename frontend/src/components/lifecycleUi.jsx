import { X } from 'lucide-react';

// 수명 주기·S/W 관리대장 화면 공통 부품 (2026-12-09)

export function Badge({ className = '', children }) {
  return <span className={`inline-block px-2 py-0.5 rounded-full border text-xs font-medium whitespace-nowrap ${className}`}>{children}</span>;
}

// 남은 날: D-30 / D+5(지남) / 오늘
// muted: EOL처럼 지나도 급하지 않은 날짜 (지나면 회색 '지남')
export function Dday({ days, muted = false }) {
  if (days == null) return <span className="text-slate-300">-</span>;
  if (muted && days < 0) return <span className="text-xs text-slate-400">지남</span>;
  const cls = days < 0 ? 'text-red-600 font-semibold' : days <= 30 ? 'text-red-500 font-semibold'
    : days <= 60 ? 'text-orange-500 font-semibold' : days <= 90 ? 'text-amber-600' : 'text-slate-400';
  return <span className={`text-xs ${cls}`}>{days === 0 ? '오늘' : days < 0 ? `${-days}일 지남` : `D-${days}`}</span>;
}

export function Modal({ title, icon, onClose, children, footer, wide = false, busy = false }) {
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
      onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className={`bg-white rounded-xl shadow-xl w-full ${wide ? 'max-w-5xl' : 'max-w-2xl'} max-h-[92vh] flex flex-col`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
          <h3 className="font-semibold text-slate-800 flex items-center gap-2">{icon}{title}</h3>
          <button className="text-slate-400 hover:text-slate-600" onClick={onClose} disabled={busy} aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="p-5 overflow-y-auto space-y-4">{children}</div>
        {footer && <div className="px-5 py-3 border-t border-slate-200 flex items-center justify-end gap-2">{footer}</div>}
      </div>
    </div>
  );
}

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={`block ${className}`}>
      <span className="block text-xs font-semibold text-slate-500 mb-1">{label}</span>
      {children}
      {hint && <span className="block text-[11px] text-slate-400 mt-0.5">{hint}</span>}
    </label>
  );
}
