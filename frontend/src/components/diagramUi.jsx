import { useEffect, useRef, useState } from 'react';
import { RotateCcw, History, AlertTriangle } from 'lucide-react';

// 구성도 편집 탭들이 같이 쓰는 작은 부품 (2026-12-08)
import { fmt } from './diagramUtil';

export function Versions({ versions, cur, onPick, label }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <div className="text-sm font-bold text-slate-700 flex items-center gap-1.5"><History size={14} /> 저장한 버전</div>
      <p className="text-xs text-slate-500 mb-2">'한 단계 되돌리기'는 편집 중 바로 전 동작만 취소합니다. 저장한 시점으로 돌아가려면 고르세요. 되돌린 뒤 '저장'해야 반영됩니다.</p>
      {versions.length === 0 ? <div className="text-xs text-slate-400">아직 저장한 적이 없습니다.</div>
        : versions.map(v => (
          <div key={v.id} className="flex items-center gap-2 py-1.5 border-t border-slate-100 text-sm">
            <div className="flex-1 min-w-0">{fmt(v.at)} · {v.by || '-'}<div className="text-xs text-slate-500">{label || '고친 값'} {v.count}개</div></div>
            {JSON.stringify(v.data) === cur ? <span className="text-xs text-emerald-600 font-bold">지금 화면</span>
              : <Btn onClick={() => onPick(v)}><RotateCcw size={13} /> 이 버전으로</Btn>}
          </div>
        ))}
    </div>
  );
}

export function Btn({ children, ...p }) {
  return <button {...p} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40">{children}</button>;
}
export function Center({ children }) {
  return <div className="flex-1 flex items-center justify-center gap-2 p-10 text-sm text-slate-500 text-center">{children}</div>;
}
export function Warn({ children }) {
  return (
    <div className="inline-flex items-start gap-2 text-left bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3 py-2 text-sm">
      <AlertTriangle size={15} className="shrink-0 mt-0.5" /><span className="whitespace-pre-line">{children}</span>
    </div>
  );
}

// 슬라이드 모양 틀 (편집 탭 공통, 2026-12-16): 남색 제목 띠 + 흰 판. 실제 PPT 모양은 '이 쪽 미리 보기'
export function SlideFrame({ title, sub, children, className = '' }) {
  return (
    <div className={`w-[1100px] bg-white border border-slate-300 shadow-sm flex flex-col ${className}`}>
      <div className="bg-[#1a2b9c] text-white px-5 py-2 text-xl font-bold">{title} {sub && <span className="text-sm">– {sub}</span>}</div>
      <div className="flex-1 p-3 min-h-0 text-[12px]">{children}</div>
    </div>
  );
}

// 오른쪽 속성 칸 (편집 탭 공통 폭)
export function Aside({ children }) {
  return <aside className="w-[360px] shrink-0 border-l border-slate-200 overflow-y-auto p-4 space-y-3 bg-white">{children}</aside>;
}

// 슬라이드를 정해진 폭(width px)으로 그리고, 칸이 좁으면 비율대로 줄여 보여 줌 (오른쪽 '이 쪽 미리 보기'를 열어도 배치가 깨지지 않게)
export function FitWidth({ width = 1100, children }) {
  const ref = useRef(null);
  const [zoom, setZoom] = useState(1);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([e]) => setZoom(Math.min(1, e.contentRect.width / width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [width]);
  return <div ref={ref} className="w-full"><div style={{ width, zoom }}>{children}</div></div>;
}
