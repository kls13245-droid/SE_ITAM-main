import { useEffect, useRef, useState } from 'react';
import { dayNo, niceTicks, pickLabels, priceSeries, vendorColor } from './priceSeries';

/*
 * 파츠 단가 › 파츠를 누르면 나오는 단가 추이 차트 (2026-12-22)
 *  - 견적서에서 쌓인 단가를 단가 기준일 순서로, 공급사마다 선 하나. 아래 이력 표와 같은 값
 *  - 표가 창보다 넓어 가로로 밀려도 차트는 보이는 너비에 맞춘다 (PartPrices 표 상자가 containerType)
 */
const won = (v) => Math.round(v).toLocaleString('ko-KR');
const H = 240, TOP = 14, BOTTOM = 28, LEFT = 92, RIGHT = 44;
const name = (v) => v || '공급사 없음';

export default function PriceChart({ history, vendorOrder }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [at, setAt] = useState(null);   // 가리킨 날짜
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);

  const series = priceSeries(history, vendorOrder);
  const dated = history.filter(h => h.date);
  const undated = history.length - dated.length;
  const dates = [...new Set(dated.map(h => h.date))].sort();
  const prices = dated.map(h => h.price);
  const ticks = dated.length ? niceTicks(Math.min(...prices), Math.max(...prices)) : [0, 1];
  const d0 = dayNo(dates[0]), d1 = dayNo(dates.at(-1));
  const x = (date) => (d1 === d0 ? (LEFT + width - RIGHT) / 2 : LEFT + (dayNo(date) - d0) / (d1 - d0) * (width - LEFT - RIGHT));
  const y = (v) => H - BOTTOM - (v - ticks[0]) / (ticks.at(-1) - ticks[0]) * (H - TOP - BOTTOM);

  const point = (e) => {
    const px = e.clientX - box.current.getBoundingClientRect().left;
    setAt(dates.reduce((a, b) => (Math.abs(x(b) - px) < Math.abs(x(a) - px) ? b : a)));
  };
  const key = (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    setAt(dates[Math.min(dates.length - 1, Math.max(0, dates.indexOf(at) + step))]);
  };
  const on = dates.includes(at) ? at : null;   // 기준일을 고쳐 없어진 날짜면 무시
  const tip = on && series.flatMap(s => [...s.line, ...s.extra].filter(h => h.date === on));

  return (
    <div className="sticky left-3 bg-white border border-slate-200 rounded-lg p-3 mb-3" style={{ maxWidth: 'calc(100cqw - 56px)' }}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600 mb-1">
        <b className="text-sm text-slate-800">단가 추이</b><span>원, VAT 별도</span>
        <span className="flex flex-wrap gap-x-4 gap-y-1 ml-auto">
          {series.map(s => <span key={s.vendor} className="inline-flex items-center gap-1.5"><i className="w-3 h-0.5 rounded" style={{ background: vendorColor(vendorOrder, s.vendor) }} />{name(s.vendor)}</span>)}
        </span>
      </div>
      <div ref={box} className="relative w-full" style={{ height: H }}>
        {!dated.length && <p className="absolute inset-0 grid place-items-center text-sm text-slate-500">단가 기준일이 있는 견적이 없어 차트를 그릴 수 없습니다.</p>}
        {width > 0 && dated.length > 0 && (
          <svg width={width} height={H} className="absolute inset-0 rounded outline-none focus-visible:ring-2 focus-visible:ring-blue-500" style={{ touchAction: 'pan-y' }} tabIndex={0} role="img"
            aria-label={`단가 추이 차트. ${dates[0]}부터 ${dates.at(-1)}까지 ${dated.length}건, 최저 ${won(Math.min(...prices))}원, 최고 ${won(Math.max(...prices))}원. 자세한 값은 아래 표`}
            onPointerMove={point} onPointerDown={point} onPointerLeave={() => setAt(null)} onKeyDown={key} onBlur={() => setAt(null)}>
            {ticks.map(t => <g key={t}><line x1={LEFT} x2={width - RIGHT} y1={y(t)} y2={y(t)} stroke="#e2e8f0" />
              <text x={LEFT - 10} y={y(t) + 4} textAnchor="end" fontSize="12" fill="#64748b" className="tabular-nums">{won(t)}</text></g>)}
            {pickLabels(dates.map(d => ({ d, x: x(d) })), 84).map(p => <text key={p.d} x={p.x} y={H - 8} textAnchor="middle" fontSize="12" fill="#64748b" className="tabular-nums">{p.d}</text>)}
            {on && <line x1={x(on)} x2={x(on)} y1={TOP} y2={H - BOTTOM} stroke="#94a3b8" />}
            {series.map(s => {
              const c = vendorColor(vendorOrder, s.vendor);
              return (
                <g key={s.vendor}>
                  <polyline points={s.line.map(h => `${x(h.date)},${y(h.price)}`).join(' ')} fill="none" stroke={c} strokeWidth="2" strokeLinejoin="round" />
                  {s.extra.map((h, i) => <circle key={i} cx={x(h.date)} cy={y(h.price)} r="4" fill="#fff" stroke={c} strokeWidth="2" />)}
                  {s.line.map(h => <circle key={h.date} cx={x(h.date)} cy={y(h.price)} r={h.date === on ? 6 : 4.5} fill={c} stroke="#fff" strokeWidth="2" />)}
                </g>
              );
            })}
          </svg>
        )}
        {tip && (
          <div className="absolute top-2 z-10 pointer-events-none bg-white border border-slate-200 rounded-lg shadow-lg px-3 py-2 text-xs whitespace-nowrap"
            style={x(on) > width / 2 ? { right: width - x(on) + 12 } : { left: x(on) + 12 }}>
            <div className="text-slate-500 mb-1">{on}</div>
            {tip.map((h, i) => (
              <div key={i} className="flex items-center gap-1.5 leading-5"><i className="w-3 h-0.5 rounded" style={{ background: vendorColor(vendorOrder, h.vendor) }} />
                <b className="tabular-nums text-slate-800">{won(h.price)}원</b><span className="text-slate-600">{name(h.vendor)}</span>
                {h.adopted && <span className="text-emerald-700 font-bold">채택</span>}</div>
            ))}
          </div>
        )}
      </div>
      {(dates.length === 1 || undated > 0 || series.some(s => s.extra.length > 0)) && (
        <p className="text-xs text-slate-500 mt-1">
          {dates.length === 1 && '단가 기준일이 하나뿐이라 점으로만 보입니다. 견적서가 더 쌓이면 선으로 이어집니다. '}
          {series.some(s => s.extra.length > 0) && '같은 날 단가가 여럿이면 낮은 값을 선으로 잇고 나머지는 빈 점으로 보입니다. '}
          {undated > 0 && `기준일이 없는 ${undated}건은 차트에서 뺐습니다.`}
        </p>
      )}
    </div>
  );
}
