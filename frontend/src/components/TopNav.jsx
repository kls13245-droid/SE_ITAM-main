import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ChevronDown, LogOut } from 'lucide-react';
import { NAV, TONES, locate } from './navConfig';

// 하위 메뉴 아이콘: 둥근 타일 (안 고름 = 옅은 바탕·색 그림, 고름 = 진한 바탕·흰 그림)
function SubIcon({ sub, on, size = 22 }) {
  const Icon = sub.icon;
  if (!Icon) return null;
  const [tint, color] = TONES[sub.tone] || TONES.blue;
  return (
    <span aria-hidden="true" className="rounded-lg flex items-center justify-center shrink-0 transition-colors"
      style={{ width: size, height: size, background: on ? color : tint, color: on ? '#fff' : color }}>
      <Icon size={Math.round(size * 0.6)} strokeWidth={2.1} />
    </span>
  );
}

/*
 * 상단 바 (2026-12-11 MiSM 메뉴 개편, 메뉴 구조는 navConfig.js)
 *  1줄: 로고(mirero + MiSM) · 설명 · 상단 메뉴(홈·작업 보드·설계·유지보수·기준정보) · 전체 검색(⌘K / Ctrl+K) · 사용자 · 로그아웃
 *  하위 메뉴(2026-12-16): 줄로 늘 보이지 않고, 상단 메뉴에 마우스를 올리면(또는 누르거나 키보드로 가면) 펼쳐지는 패널.
 *    마우스가 벗어나면 잠깐 뒤 닫힘. 터치 화면은 누르면 열리고 바깥을 누르면 닫힘. Esc 로도 닫힘.
 *    지금 보는 하위 메뉴는 상단 메뉴 이름 옆 작은 아이콘으로 표시. 패널은 하위 메뉴를 세로 목록으로 (아이콘 + 이름)
 *  2줄: 하위 메뉴 안의 탭 (이름 있는 탭이 있을 때만)
 *  (2026-12-16) 1줄은 넓은 화면(lg 이상)에서 꺾이지 않게 고정: 폭이 모자라면 부제·장비 수(1600px 미만)·펼침 화살표·지금 아이콘(1360px 미만)을
 *  숨긴다. 메뉴는 줄어들지 않고 검색칸이 먼저 줄어든다(최소 150px) (윈도 글꼴은 미리보기보다 넓어서 기준정보가 다음 줄로 꺾였음)
 * 메뉴를 누르면 onOpen(화면 키). 사이트 현황(topology)은 App이 마지막으로 보던 건물로 연다.
 * 검색 상자와 결과 목록은 App이 만들어 search로 넘긴다 (입력칸 id = globalSearchInput).
 */
const ACCENT = '#1F57D6';

export default function TopNav({ activeView, onOpen, onLogout, search, user, assetCount }) {
  // ⌘K / Ctrl+K → 전체 검색 칸으로
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        const el = document.getElementById('globalSearchInput');
        if (el) { e.preventDefault(); el.focus(); el.select(); }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const initials = (user?.username || 'OP').slice(0, 2).toUpperCase();
  const here = locate(activeView);
  const tabs = here.sub.tabs.filter(t => t.label);

  // 펼친 하위 메뉴 패널 (상단 메뉴 key). 마우스가 메뉴→패널로 옮겨 갈 틈을 두고 닫는다
  const [openKey, setOpenKey] = useState(null);
  const closeTimer = useRef(null);
  const navRef = useRef(null);
  const openNow = (key) => { clearTimeout(closeTimer.current); setOpenKey(key); };
  const closeSoon = () => { clearTimeout(closeTimer.current); closeTimer.current = setTimeout(() => setOpenKey(null), 180); };
  useEffect(() => {
    if (!openKey) return undefined;
    const onDown = (e) => { if (navRef.current && !navRef.current.contains(e.target)) setOpenKey(null); };
    const onEsc = (e) => { if (e.key === 'Escape') setOpenKey(null); };
    document.addEventListener('pointerdown', onDown);
    window.addEventListener('keydown', onEsc);
    return () => { document.removeEventListener('pointerdown', onDown); window.removeEventListener('keydown', onEsc); };
  }, [openKey]);
  useEffect(() => () => clearTimeout(closeTimer.current), []);
  const go = (view) => { setOpenKey(null); onOpen(view); };
  // 패널이 화면 오른쪽 밖으로 나가면 그만큼 왼쪽으로 당긴다 (좁은 화면)
  const panelRef = useRef(null);
  useLayoutEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    el.style.marginLeft = '0px';
    const over = el.getBoundingClientRect().right - (window.innerWidth - 12);
    if (over > 0) el.style.marginLeft = `${-over}px`;
  }, [openKey]);

  return (
    <header className="sticky top-0 z-40 shrink-0 bg-white border-b border-slate-200">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-8 flex flex-wrap lg:flex-nowrap items-center gap-x-3 xl:gap-x-5 gap-y-1">
        <button onClick={() => onOpen('dashboard')} className="flex items-end gap-2.5 py-3 shrink-0" title="홈">
          {/* 로고: logo-mirero.png = 회사 로고(주황) 그대로, logo-mism-dark.png = 그 아래 MiSM(검정). 어두운 바탕용은 logo-mism-light.png */}
          <span className="flex items-end gap-1.5">
            <img src={`${import.meta.env.BASE_URL}logo-mirero.png`} alt="mirero" className="h-[21px] w-auto" />
            <img src={`${import.meta.env.BASE_URL}logo-mism-dark.png`} alt="MiSM" className="h-[10px] w-auto mb-[2px]" />
          </span>
          <span className="hidden min-[1600px]:inline-block mb-[1px] pl-2.5 border-l border-slate-200 text-[11px] leading-[14px] font-medium text-slate-500 whitespace-nowrap">Mirero Service Management</span>
        </button>

        <nav ref={navRef} aria-label="주 메뉴" className="flex flex-wrap lg:flex-nowrap items-center flex-1 min-w-0 lg:flex-none lg:min-w-max">
          {NAV.map(top => {
            const on = top.key === here.top.key;
            const hasSubs = top.subs.length > 1;
            const open = openKey === top.key;
            return (
              <div key={top.key} className="relative"
                onMouseEnter={hasSubs ? () => openNow(top.key) : undefined} onMouseLeave={hasSubs ? closeSoon : undefined}
                onFocus={hasSubs ? () => openNow(top.key) : undefined}
                onBlur={hasSubs ? (e) => { if (!e.currentTarget.contains(e.relatedTarget)) closeSoon(); } : undefined}>
                <button onClick={() => (top.home ? go(top.home) : hasSubs ? openNow(top.key) : go(top.subs[0].tabs[0].view))}
                  aria-current={on ? 'page' : undefined} aria-haspopup={hasSubs ? 'menu' : undefined} aria-expanded={hasSubs ? open : undefined}
                  className={`h-14 px-2.5 xl:px-3 text-[15px] whitespace-nowrap border-b-2 -mb-px transition-colors flex items-center gap-1.5 ${on ? 'font-semibold' : 'border-transparent text-slate-700 hover:text-slate-900'}`}
                  style={on ? { color: ACCENT, borderColor: ACCENT } : (open ? { borderColor: '#CBD5E1' } : undefined)}>
                  {top.icon && <top.icon size={17} strokeWidth={2} aria-hidden="true" className={on ? '' : 'text-slate-400'} />}
                  {top.label}
                  {on && hasSubs && <span className="ml-0.5 hidden min-[1360px]:inline" title={`지금: ${here.sub.label}`}><SubIcon sub={here.sub} on size={18} /></span>}
                  {hasSubs && <ChevronDown size={14} aria-hidden="true" className={`hidden min-[1360px]:block text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />}
                </button>
                {hasSubs && open && (
                  <div ref={panelRef} role="menu" aria-label={`${top.label} 하위 메뉴`}
                    className="absolute left-0 top-full z-50 pt-1.5 animate-[menuIn_.14s_ease-out]">
                    {/* 하위 메뉴를 세로로 (2026-12-16 강민수): 아이콘(글자 크기, 16px) 바로 옆에 이름, 설명 없음 */}
                    <div className="bg-white rounded-xl border border-slate-200 shadow-[0_18px_40px_-12px_rgba(15,23,42,0.25)] p-1.5 flex flex-col min-w-[180px]">
                      {top.subs.map(sub => {
                        const cur = sub.key === here.sub.key;
                        return (
                          <button key={sub.key} role="menuitem" onClick={() => go(sub.tabs[0].view)} aria-current={cur ? 'page' : undefined}
                            className={`flex items-center gap-2 px-3 py-2 rounded-lg text-left whitespace-nowrap transition-colors ${cur ? 'bg-slate-100' : 'hover:bg-slate-50'}`}>
                            {sub.icon && <sub.icon size={16} strokeWidth={2.1} aria-hidden="true" className="shrink-0" style={{ color: (TONES[sub.tone] || TONES.blue)[1] }} />}
                            <span className={`flex-1 pr-3 text-sm ${cur ? 'font-semibold' : 'font-medium text-slate-800'}`} style={cur ? { color: ACCENT } : undefined}>{sub.label}</span>
                            {cur && <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: ACCENT }} />}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <div className="relative z-50 w-full order-last lg:order-none lg:w-auto lg:flex-1 lg:min-w-[150px] lg:max-w-[18rem] lg:ml-auto pb-2 lg:pb-0">{search}</div>

        <div className="flex items-center gap-1.5 shrink-0">
          {assetCount != null && <span className="hidden min-[1600px]:inline whitespace-nowrap text-xs text-slate-500 mr-2">랙 실장 장비 {assetCount.toLocaleString()}대</span>}
          <span className="w-8 h-8 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center text-[11px] font-bold text-slate-700"
            title={user?.username ? `${user.username}${user.isAdmin ? ' (관리자)' : ''}` : ''}>{initials}</span>
          <button onClick={onLogout} className="p-2 rounded-lg text-slate-400 hover:text-slate-900 hover:bg-slate-100" title="로그아웃" aria-label="로그아웃">
            <LogOut size={16} />
          </button>
        </div>
      </div>

      {tabs.length > 0 && (
        <div className="border-t border-slate-200">
          <div role="tablist" aria-label={`${here.sub.label} 업무`} className="max-w-[1440px] mx-auto px-4 sm:px-8 flex flex-wrap items-center gap-1">
            {/* 지금 보는 하위 메뉴 (하위 메뉴 줄이 없어져서 여기 표시) */}
            <span className="flex items-center gap-2 pr-3 mr-1 border-r border-slate-200 text-[13px] font-semibold text-slate-700 whitespace-nowrap">
              <SubIcon sub={here.sub} on={false} size={20} />{here.sub.label}
            </span>
            {tabs.map(t => {
              const tabTone = (TONES[here.sub.tone] || TONES.blue)[1]; // 탭 아이콘 색 = 하위 메뉴 색
              const on = t.view === activeView || (t.also || []).includes(activeView); // also: 같은 탭으로 볼 화면 (H/W 현황 › 스토리지 H/W)
              return (
                <button key={t.view} role="tab" aria-selected={on} onClick={() => onOpen(t.view)}
                  className={`px-3.5 py-2.5 -mb-px text-[13px] whitespace-nowrap border-b-2 flex items-center gap-1.5 ${on ? 'font-semibold' : 'border-transparent text-slate-500 hover:text-slate-800'}`}
                  style={on ? { color: ACCENT, borderColor: ACCENT } : undefined}>
                  {t.icon && <t.icon size={15} strokeWidth={2.1} aria-hidden="true" style={{ color: on ? tabTone : '#94a3b8' }} />}
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </header>
  );
}
