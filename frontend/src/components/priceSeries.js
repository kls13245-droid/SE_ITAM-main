// 파츠 단가 차트의 계산 (화면 없음)

// 공급사 색: 순서 고정 (파츠를 바꾸거나 검색해도 같은 공급사는 같은 색). 9번째부터는 회색
const COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];
export const vendorColor = (order, vendor) => COLORS[order.indexOf(vendor)] || '#64748b';

export const addVendors = (order, items) => {
  const more = [...new Set(items.flatMap(p => p.history.map(h => h.vendor)))].filter(v => !order.includes(v)).sort((a, b) => a.localeCompare(b, 'ko'));
  return more.length ? [...order, ...more] : order;
};

export const dayNo = (date) => Date.parse(date) / 86400000;

// 공급사별 선. 같은 날 단가가 여럿이면 낮은 값을 잇고(목록의 '최신' 규칙과 같음) 나머지는 점(extra)으로만 보임
export function priceSeries(history, order = []) {
  const by = new Map();
  for (const h of history) {
    if (!h.date) continue;
    if (!by.has(h.vendor)) by.set(h.vendor, new Map());
    const days = by.get(h.vendor);
    days.set(h.date, [...(days.get(h.date) || []), h]);
  }
  return [...by].map(([vendor, days]) => {
    const line = [], extra = [];
    for (const date of [...days.keys()].sort()) {
      const [low, ...rest] = days.get(date).sort((a, b) => a.price - b.price);
      line.push(low); extra.push(...rest);
    }
    return { vendor, line, extra };
  }).sort((a, b) => order.indexOf(a.vendor) - order.indexOf(b.vendor));
}

// 보기 좋은 눈금 (1·2·5 × 10ⁿ). 단가는 0부터 그리면 변동이 안 보여 값 범위에 맞춘다
export function niceTicks(min, max, count = 4) {
  const span = (max - min) || Math.max(Math.abs(max) * 0.2, 1);
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(m => m * mag).find(s => s >= raw);
  const mid = max === min ? step : 0;   // 값이 하나면 위아래로 한 칸씩
  const lo = Math.max(0, Math.floor((min - mid) / step) * step);
  const n = Math.ceil((max + mid - lo) / step - 1e-9);
  return Array.from({ length: n + 1 }, (_, i) => lo + i * step);
}

// 날짜 글자가 겹치지 않게 고름. 마지막(최신) 날짜는 항상 보임
export function pickLabels(points, gap) {
  const out = [];
  for (let i = points.length - 1; i >= 0; i--) if (!out.length || out[0].x - points[i].x >= gap) out.unshift(points[i]);
  return out;
}
