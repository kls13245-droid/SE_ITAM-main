import {
  ServerCog, Gavel, FileCheck2, ShoppingCart, PackagePlus, Warehouse, Truck, Wrench, Tags, Hourglass, KeyRound,
  Receipt, CircleDollarSign, GitCompareArrows, Server, HardDrive, Building2, TriangleAlert,
  House, SquareKanban, PencilRuler, HardHat, Database, Building, ArrowLeftRight, Laptop, CalendarCheck, LayoutDashboard,
  Calculator, ClipboardCheck, ClipboardList, LayoutTemplate, Gauge, Factory,
} from 'lucide-react';

/*
 * 상단 메뉴 구조 (2026-12-11, MiSM 메뉴 개편 · 박정식)
 *  1단: 홈 · 작업 보드 · 설계 · 유지보수 · 사내 전산 · 기준정보
 *  2단(하위 메뉴): H/W 사이클 순서대로 둔다 — 설계(Spec 산정·심의·셋업 문서·발주), 유지보수(사내 입고·사내 재고·납품·유지보수)
 *    (2026-12-21 박정식) 메뉴 번호 표기를 없앰. 화면에는 메뉴별 아이콘(icon·색 tone)만 보인다
 *    (2026-12-21 박정식) 상단 메뉴 '사내 전산' 추가: 입출고·재고 · 사내 운영 · 랙 레이아웃 · PM (corpit 앱)
 *      유지보수 › 사내 재고(stock)는 남겨 두고 사내 전산 › 입출고·재고와 같은 화면을 보인다
 *    1단 메뉴와 3단 탭도 icon 을 가진다 (탭 색은 속한 하위 메뉴의 tone)
 *    하위 메뉴는 상단 메뉴에 마우스를 올리면 펼쳐지는 패널로 보인다 (desc = 패널의 한 줄 설명)
 *  3단(탭): 하위 메뉴 안의 업무 영역. label 이 있는 탭만 탭 줄로 보인다.
 * 각 탭의 view 는 App 의 화면 키(view)와 같다. ready=false 인 화면은 '준비 중'.
 * 메뉴 편집(계정별 배치 저장)은 나중에 다시 구현할 예정.
 */
// H/W 현황 메뉴 모양 (2026-12-16 강민수, 시안 두 가지 중 고름)
//  'switch': 탭 'H/W 현황' 하나 + 화면 위 [서버 H/W | 스토리지 H/W] 전환
//  'tabs'  : 탭 줄에 '서버 H/W' · '스토리지 H/W' 두 탭
// 화면 키: 서버 H/W = 'field', 스토리지 H/W = 'storage' (두 모양 모두 같음)
export const HW_NAV = 'switch';
const HW_TABS = HW_NAV === 'tabs'
  ? [{ view: 'field', label: '서버 H/W', icon: Server }, { view: 'storage', label: '스토리지 H/W', icon: HardDrive }]
  : [{ view: 'field', label: 'H/W 현황', icon: Server, also: ['storage'] }, { view: 'storage' }];

export const NAV = [
  { key: 'home', icon: House, label: '홈', subs: [{ key: 'home', tabs: [{ view: 'dashboard' }] }] },
  { key: 'workboard', icon: SquareKanban, label: '작업 보드', subs: [{ key: 'workboard', tabs: [{ view: 'workboard' }] }] },
  {
    key: 'design', icon: PencilRuler, label: '설계', subs: [
      // (2026-12-28 박동인) 가SPEC: 설비 capa(설비별 대수·필요 용량 → 서버 대수·디스크) + 표준사양서 + 기존 견적 단가 → 가견적 산출서 → H/W Spec 산정으로 넘김
      { key: 'prespec', icon: Calculator, tone: 'indigo', label: '가SPEC', desc: '설비 capa·표준사양서로 가견적 산출', tabs: [{ view: 'prespec', label: '가SPEC · 가견적', icon: ClipboardList }, { view: 'stdspec', label: '표준사양서', icon: LayoutTemplate }, { view: 'equipcapa', label: '설비 capa', icon: Factory }, { view: 'sitecapa', label: '랙·전력 확인', icon: Gauge }] },
      { key: 'spec', icon: ServerCog, tone: 'blue', label: 'H/W Spec 산정', desc: '견적서 올리기·공급사 비교·파츠 단가', tabs: [{ view: 'quotes', label: '견적서', icon: Receipt }, { view: 'partprices', label: '파츠 단가', icon: CircleDollarSign }] },
      { key: 'review', icon: Gavel, tone: 'green', label: '심의', desc: 'ADB 심의건·구매 사양·PPT', tabs: [{ view: 'reviews' }] },
      { key: 'setup', icon: FileCheck2, tone: 'cyan', label: '셋업 문서', desc: 'hostname·IP·VM·스토리지 계획', tabs: [{ view: 'setupdocs' }] },
      { key: 'po', icon: ShoppingCart, tone: 'violet', label: '발주', desc: '준비 중', tabs: [{ view: 'po' }] },
    ],
  },
  {
    // (2026-12-31 박정식) 상단·하위 '유지보수'를 누르면 장애·유지보수가 먼저 열린다
    key: 'ops', icon: HardHat, label: '유지보수', home: 'incidents', subs: [
      { key: 'intake', icon: PackagePlus, tone: 'teal', label: '사내 입고', desc: '셋업 랙에 올려 셋업·MAC 기록', tabs: [{ view: 'intake' }] },
      { key: 'stock', icon: Warehouse, tone: 'orange', label: '사내 재고', desc: '사내 전산 › 입출고·재고와 같은 화면', tabs: [{ view: 'stock' }] },
      { key: 'deliv', icon: Truck, tone: 'sky', label: '납품', desc: '발주·납품 비교', tabs: [{ view: 'receiving', label: '발주·납품 비교', icon: GitCompareArrows }] },
      {
        key: 'maint', icon: Wrench, tone: 'amber', label: '유지보수', desc: '장애·유지보수, H/W·PM·사이트 현황', tabs: [
          { view: 'incidents', label: '장애·유지보수', icon: TriangleAlert },   // 맨 앞 탭 = 하위 메뉴를 눌렀을 때 여는 화면
          ...HW_TABS, { view: 'pmstatus', label: 'PM 현황', icon: ClipboardCheck }, { view: 'topology', label: '사이트 현황', icon: Building2 },
        ],
      },
    ],
  },
  {
    // home: 상단 '사내 전산'을 바로 누르면 여는 화면 (2026-12-29 박정식) — home 이 없는 상단 메뉴는 펼침 메뉴만 연다
    key: 'corpit', icon: Building, label: '사내 전산', home: 'corphome', subs: [
      { key: 'corphome', icon: LayoutDashboard, tone: 'teal', label: '현황', desc: '운영 현황·H/W 경고·외주 업체 연락처', tabs: [{ view: 'corphome' }] },
      { key: 'corpstock', icon: ArrowLeftRight, tone: 'orange', label: '입출고·재고', desc: '창고 재고·입고·출고(지급·투입·공급·폐기)', tabs: [{ view: 'corpstock' }] },
      { key: 'corpops', icon: Laptop, tone: 'blue', label: '사내 운영', desc: '개인 지급 PC·사내 서버', tabs: [{ view: 'corpops' }] },
      { key: 'corprack', icon: Server, tone: 'violet', label: '랙 레이아웃', desc: '사내 전산실·외부 IDC 랙', tabs: [{ view: 'corprack' }] },
      { key: 'corppm', icon: CalendarCheck, tone: 'green', label: 'PM', desc: '정기 점검 예정·기록', tabs: [{ view: 'corppm' }] },
    ],
  },
  {
    key: 'master', icon: Database, label: '기준정보', subs: [
      { key: 'codes', icon: Tags, tone: 'pink', label: '코드·품목', desc: 'PJT·CIS 코드·미래로 제품·Part·슬롯·모델 Spec', tabs: [{ view: 'master' }] },
      { key: 'life', icon: Hourglass, tone: 'emerald', label: '수명관리', desc: '만료·워런티·EOL·EOSL', tabs: [{ view: 'lifecycle' }] },
      { key: 'sw', icon: KeyRound, tone: 'indigo', label: 'S/W 라이선스', desc: '영구·구독 라이선스 관리대장', tabs: [{ view: 'swlicense' }] },
    ],
  },
];

// 하위 메뉴 아이콘 색 (시안 그림의 색: 바탕은 옅게, 그림은 진하게 / 고른 메뉴는 진한 바탕 + 흰 그림)
export const TONES = {
  blue: ['#EAF1FF', '#2563EB'], green: ['#E8F7EE', '#16A34A'], violet: ['#F1EBFF', '#7C3AED'],
  teal: ['#E3F6F3', '#0D9488'], orange: ['#FFF0E4', '#EA580C'], sky: ['#E6F3FC', '#0284C7'],
  amber: ['#FFF4DD', '#D97706'], cyan: ['#E5F7FA', '#0891B2'], pink: ['#FDECF3', '#DB2777'], emerald: ['#E6F6EE', '#059669'], indigo: ['#ECEEFE', '#4F46E5'],
};

// 아직 화면이 없는 메뉴 ('준비 중')
export const COMING_SOON = {
  po: { title: '발주', desc: '심의에서 통과된 구매 사양으로 발주를 관리하는 화면입니다.' },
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
