/*
 * 사이트·건물 기준표 (2026-12-16, 강민수 — 사이트 현황 하위 메뉴 리뉴얼 표)
 *  사이트: 이름·한 글자 코드·지역(국내/미국/중국), 건물: 표 순서 그대로
 *  건물 표기: D/C 는 건물까지(예: 16, P2, 또는 P1D), 라인이면 L 을 붙임(예: 16L, P2L)
 *  서버 쪽 assets/site_standard.py 와 같은 표 — 바꿀 때 두 곳을 같이 (assets 테스트가 확인)
 * 사이트 현황 화면은 캠퍼스 이름을 이 표의 사이트(이름 또는 코드)와, 건물 이름을 건물 코드와 맞춰 묶는다.
 * 맞지 않는 캠퍼스·건물은 '미분류'·'기타'로 따로 보여 준다 (데이터는 바꾸지 않음).
 */
export const SITE_STANDARD = [
  { code: 'H', name: '화성', region: '국내', buildings: ['15', '16', '17', 'V1', 'SRD'] },
  { code: 'P', name: '평택', region: '국내', buildings: ['P1', 'P2', 'P3', 'P4', 'P5'] },
  { code: 'K', name: '기흥', region: '국내', buildings: ['5', '6', 'S1'] },
  { code: 'C', name: '천안', region: '국내', buildings: ['C1', 'C3'] },
  { code: 'O', name: '온양', region: '국내', buildings: ['OY'] },
  { code: 'T', name: '테일러', region: '미국', buildings: ['T1', 'T2'] },
  { code: 'S', name: '오스틴', region: '미국', buildings: ['S2'] },
  { code: 'X', name: '중국', region: '중국', buildings: ['X1', 'X2', 'XM'] },
];
export const REGIONS = ['국내', '미국', '중국'];
export const REGION_COLOR = { 국내: '#2563EB', 미국: '#4F46E5', 중국: '#DC2626' };

const norm = (s) => String(s || '').replace(/\s+/g, '').toUpperCase();

// 캠퍼스 이름 → 기준표 사이트 (이름 '화성' 또는 코드 'H'). 없으면 null
export function matchSite(campusName) {
  const n = norm(campusName);
  return SITE_STANDARD.find(s => n === norm(s.name) || n === s.code) || null;
}

// 건물 이름 끝에 붙는 구분 (긴 것부터): 'P1 D/C'·'P1DC'·'P1D' → D/C, 'P1 라인'·'P1L' → 라인
const SUFFIXES = [['LINE', 'line'], ['라인', 'line'], ['DC', 'dc'], ['L', 'line'], ['D', 'dc']];
// 건물 이름 맞추기용: 띄어쓰기·/·-·_·. 를 빼고 대문자 ('P1 D/C' → 'P1DC')
const bnorm = (s) => String(s || '').replace(/[\s/\-_.]+/g, '').toUpperCase();

// 건물 이름 → { code: 기준표 건물, kind: 'line' | 'dc' | 'wing' }. 없으면 null (assets/site_standard.py 의 match_building 과 같은 규칙)
//  '16L'·'16 라인' → 16 라인, '16'·'P1D'·'P1 D/C' → D/C, 'P2F' → P2 의 다른 동(wing), 'H16L' → 사이트 코드를 떼고 다시 봄
export function matchBuilding(site, buildingName) {
  const codes = site.buildings.map(bnorm);
  const tryName = (x) => {
    if (codes.includes(x)) return { code: site.buildings[codes.indexOf(x)], kind: 'dc' };
    for (const [suf, kind] of SUFFIXES) {
      const head = x.slice(0, -suf.length);
      if (x.endsWith(suf) && codes.includes(head)) return { code: site.buildings[codes.indexOf(head)], kind };
    }
    const head = x.slice(0, -1);
    if (x.length > 1 && codes.includes(head) && /[A-Z]/.test(x.slice(-1))) return { code: site.buildings[codes.indexOf(head)], kind: 'wing' };
    return null;
  };
  const n = bnorm(buildingName);
  return tryName(n) || (n.startsWith(site.code) && n.length > site.code.length ? tryName(n.slice(site.code.length)) : null);
}

export const KIND_LABEL = { line: '라인', dc: 'D/C', wing: '' };
export const KIND_ORDER = { line: 0, dc: 1, wing: 2 };
// 건물 추가 때 고른 구분으로 이름 만들기 (표: 라인이면 L, D/C 는 건물까지): ('P1','line') → 'P1L', ('P1','dc') → 'P1 D/C'
//  이미 끝에 L·라인 / D/C·DC 가 붙어 있으면 그대로
export function buildingName(base, kind) {
  const b = String(base || '').trim();
  if (!b) return '';
  if (kind === 'line') return /(L|라인)$/i.test(b) ? b : `${b}L`;
  if (kind === 'dc') return /(D\s*\/?\s*C)$/i.test(b) ? b : `${b} D/C`;
  return b;
}
// 이름 옆에 붙일 구분 글자 ('P1 D/C'·'P3 라인'처럼 이름에 이미 있으면 빈 글자)
export const kindTag = (name, kind) => (KIND_LABEL[kind] && !/D\s*\/?\s*C$|라인$/i.test(String(name).trim()) ? KIND_LABEL[kind] : '');

// 캠퍼스·건물을 기준표에 맞춰 묶는다 (사이트 현황 사이드바·옮기기 창 공통)
//  sites: 기준표 순서 [{ std, campuses, slots: {기준 건물 코드: [{ b, c, kind }]}, others: [{ b, c }] }]
//  custom: 기준표에 없지만 지역(국내·미국·중국)을 고른 캠퍼스 → 그 지역 아래 사이트로 (2026-12-17) [{ campus, region }]
//  unsorted: 기준표 사이트와 이름이 맞지 않고 지역도 없는 캠퍼스
export function classify(siteData) {
  const sites = SITE_STANDARD.map(std => ({ std, campuses: [], slots: Object.fromEntries(std.buildings.map(b => [b, []])), others: [] }));
  const unsorted = [], custom = [];
  for (const c of siteData) {
    const std = matchSite(c.name);
    if (!std && REGIONS.includes(c.region)) { custom.push({ campus: c, region: c.region }); continue; }
    if (!std) { unsorted.push(c); continue; }
    const site = sites.find(x => x.std.code === std.code);
    site.campuses.push(c);
    for (const b of c.buildings || []) {
      const hit = matchBuilding(std, b.name);
      if (hit) site.slots[hit.code].push({ b, c, kind: hit.kind });
      else site.others.push({ b, c });
    }
  }
  for (const site of sites) {
    for (const k of Object.keys(site.slots)) site.slots[k].sort((x, y) => KIND_ORDER[x.kind] - KIND_ORDER[y.kind] || x.b.name.localeCompare(y.b.name));
  }
  custom.sort((x, y) => x.campus.name.localeCompare(y.campus.name, 'ko', { numeric: true }));
  return { sites, custom, unsorted };
}

// 건물 고르기 목록 (옮기기 창): [{ key, label, items: [{ b, c, label }] }] — 사이트 기준표 순서, 그다음 미분류 캠퍼스
export function buildingGroups(siteData) {
  const { sites, custom, unsorted } = classify(siteData);
  const byName = (x, y) => x.b.name.localeCompare(y.b.name, 'ko', { numeric: true });
  const customGroup = ({ campus: c, region }) => ({ key: `c${c.id}`, label: `${region} · ${c.name}`,
    items: (c.buildings || []).map(b => ({ b, c, label: b.name })).sort(byName) });
  const groups = sites.filter(s => s.campuses.length).map(s => ({
    key: s.std.code, label: `${s.std.code} ${s.std.name}`,
    items: [...s.std.buildings.flatMap(code => s.slots[code]), ...[...s.others].sort((x, y) => x.b.name.localeCompare(y.b.name, 'ko', { numeric: true }))].map(({ b, c, kind }) => ({ b, c, label: kindTag(b.name, kind) ? `${b.name} · ${kindTag(b.name, kind)}` : b.name })),
  }));
  // 지역 순서대로: 기준표 사이트 다음에 그 지역의 추가 캠퍼스
  const ordered = [];
  for (const region of REGIONS) {
    ordered.push(...groups.filter(g => SITE_STANDARD.find(x => x.code === g.key)?.region === region));
    ordered.push(...custom.filter(x => x.region === region).map(customGroup));
  }
  for (const c of unsorted) ordered.push({ key: `c${c.id}`, label: `미분류 · ${c.name}`, items: (c.buildings || []).map(b => ({ b, c, label: b.name })) });
  return ordered.filter(g => g.items.length);
}
