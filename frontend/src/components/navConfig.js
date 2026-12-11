/*
 * 상단 메뉴 구조 (2026-12-11, MiSM 메뉴 개편 · 박정식)
 *  1단: 홈 · 작업 보드 · 설계 · 유지보수 · 기준정보
 *  2단(하위 메뉴): H/W 사이클 순서 번호(1~7) — 설계 1~3, 유지보수 4~7
 *  3단(탭): 하위 메뉴 안의 업무 영역. label 이 있는 탭만 탭 줄로 보인다.
 * 각 탭의 view 는 App 의 화면 키(view)와 같다. ready=false 인 화면은 '준비 중'.
 * 메뉴 편집(계정별 배치 저장)은 나중에 다시 구현할 예정.
 */
export const NAV = [
  { key: 'home', label: '홈', subs: [{ key: 'home', tabs: [{ view: 'dashboard' }] }] },
  { key: 'workboard', label: '작업 보드', subs: [{ key: 'workboard', tabs: [{ view: 'workboard' }] }] },
  {
    key: 'design', label: '설계', subs: [
      { key: 'spec', no: 1, label: 'H/W Spec 산정', tabs: [{ view: 'quotes', label: '견적서' }] },
      { key: 'review', no: 2, label: '심의', tabs: [{ view: 'reviews' }] },
      { key: 'po', no: 3, label: '발주', tabs: [{ view: 'po' }] },
    ],
  },
  {
    key: 'ops', label: '유지보수', subs: [
      { key: 'intake', no: 4, label: '사내 입고', tabs: [{ view: 'intake' }] },
      { key: 'stock', no: 5, label: '사내 재고', tabs: [{ view: 'stock' }] },
      { key: 'deliv', no: 6, label: '납품', tabs: [{ view: 'receiving', label: '발주·납품 비교' }] },
      {
        key: 'maint', no: 7, label: '유지보수', tabs: [
          { view: 'field', label: '서버 현황' }, { view: 'topology', label: '사이트 현황' }, { view: 'incidents', label: '장애·유지보수 보고' },
        ],
      },
    ],
  },
  {
    key: 'master', label: '기준정보', subs: [
      { key: 'codes', label: '코드·품목', tabs: [{ view: 'master' }] },
      { key: 'life', label: '수명관리', tabs: [{ view: 'lifecycle' }] },
      { key: 'sw', label: 'S/W 라이선스', tabs: [{ view: 'swlicense' }] },
    ],
  },
];

// 아직 화면이 없는 메뉴 ('준비 중')
export const COMING_SOON = {
  po: { title: '발주', desc: '심의에서 통과된 구매 사양으로 발주를 관리하는 화면입니다.' },
  intake: { title: '사내 입고', desc: '발주한 장비를 받아 S/N을 등록하고 셋업하는 화면입니다.' },
  stock: { title: '사내 재고', desc: '입고·셋업이 끝나 회사에 보관 중인 장비를 보고 납품·DEMO·테스트에 배정하는 화면입니다.' },
};

// 화면 키 → { top, sub, tab } (메뉴 위치)
export function locate(view) {
  for (const top of NAV) {
    for (const sub of top.subs) {
      const tab = sub.tabs.find(t => t.view === view);
      if (tab) return { top, sub, tab };
    }
  }
  return { top: NAV[0], sub: NAV[0].subs[0], tab: NAV[0].subs[0].tabs[0] };
}

export const ALL_VIEWS = NAV.flatMap(t => t.subs.flatMap(s => s.tabs.map(x => x.view)));
