import { useEffect } from 'react';
import { LogOut } from 'lucide-react';
import { NAV, TONES, locate } from './navConfig';

// 하위 메뉴 아이콘: 둥근 타일 (안 고름 = 옅은 바탕·색 그림, 고름 = 진한 바탕·흰 그림)
function SubIcon({ sub, on }) {
  const Icon = sub.icon;
  if (!Icon) return null;
  const [tint, color] = TONES[sub.tone] || TONES.blue;
  return (
    <span aria-hidden="true" className="w-[22px] h-[22px] mr-2 rounded-md flex items-center justify-center shrink-0 transition-colors"
      style={{ background: on ? color : tint, color: on ? '#fff' : color }}>
      <Icon size={14} strokeWidth={2.1} />
    </span>
  );
}

/*
 * 상단 바 (2026-12-11 MiSM 메뉴 개편, 메뉴 구조는 navConfig.js)
 *  1줄: 로고(mirero + MiSM) · 설명 · 상단 메뉴(홈·작업 보드·설계·유지보수·기준정보) · 전체 검색(⌘K / Ctrl+K) · 사용자 · 로그아웃
 *  2줄: 고른 상단 메뉴의 하위 메뉴 (H/W 사이클 번호 1~7). 홈·작업 보드는 없음
 *  3줄: 하위 메뉴 안의 탭 (이름 있는 탭이 있을 때만)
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
  const showSubs = here.top.subs.length > 1;
  const tabs = here.sub.tabs.filter(t => t.label);

  return (
    <header className="sticky top-0 z-40 shrink-0 bg-white border-b border-slate-200">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-8 flex flex-wrap items-center gap-x-5 gap-y-1">
        <button onClick={() => onOpen('dashboard')} className="flex items-end gap-2.5 py-3 shrink-0" title="홈">
          {/* 로고: logo-mirero.png = 회사 로고(주황) 그대로, logo-mism-dark.png = 그 아래 MiSM(검정). 어두운 바탕용은 logo-mism-light.png */}
          <span className="flex items-end gap-1.5">
            <img src={`${import.meta.env.BASE_URL}logo-mirero.png`} alt="mirero" className="h-[21px] w-auto" />
            <img src={`${import.meta.env.BASE_URL}logo-mism-dark.png`} alt="MiSM" className="h-[10px] w-auto mb-[2px]" />
          </span>
          <span className="hidden min-[1400px]:inline-block mb-[1px] pl-2.5 border-l border-slate-200 text-[11px] leading-[14px] font-medium text-slate-500 whitespace-nowrap">Mirero Service Management</span>
        </button>

        <nav aria-label="주 메뉴" className="flex flex-wrap items-center flex-1 min-w-0">
          {NAV.map(top => {
            const on = top.key === here.top.key;
            return (
              <button key={top.key} onClick={() => onOpen(top.subs[0].tabs[0].view)} aria-current={on ? 'page' : undefined}
                className={`h-14 px-3 text-[15px] whitespace-nowrap border-b-2 -mb-px transition-colors flex items-center gap-1.5 ${on ? 'font-semibold' : 'border-transparent text-slate-700 hover:text-slate-900'}`}
                style={on ? { color: ACCENT, borderColor: ACCENT } : undefined}>
                {top.icon && <top.icon size={17} strokeWidth={2} aria-hidden="true" className={on ? '' : 'text-slate-400'} />}
                {top.label}
              </button>
            );
          })}
        </nav>

        <div className="relative z-50 w-full order-last lg:order-none lg:w-60 xl:w-72 pb-2 lg:pb-0">{search}</div>

        <div className="flex items-center gap-1.5 shrink-0">
          {assetCount != null && <span className="hidden xl:inline text-xs text-slate-500 mr-2">랙 실장 장비 {assetCount.toLocaleString()}대</span>}
          <span className="w-8 h-8 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center text-[11px] font-bold text-slate-700"
            title={user?.username ? `${user.username}${user.isAdmin ? ' (관리자)' : ''}` : ''}>{initials}</span>
          <button onClick={onLogout} className="p-2 rounded-lg text-slate-400 hover:text-slate-900 hover:bg-slate-100" title="로그아웃" aria-label="로그아웃">
            <LogOut size={16} />
          </button>
        </div>
      </div>

      {showSubs && (
        <div className="bg-slate-50 border-t border-slate-200">
          <nav aria-label="하위 메뉴" className="max-w-[1440px] mx-auto px-4 sm:px-8 py-2 flex flex-wrap gap-1">
            {here.top.subs.map(sub => {
              const on = sub.key === here.sub.key;
              return (
                <button key={sub.key} onClick={() => onOpen(sub.tabs[0].view)} aria-current={on ? 'page' : undefined}
                  className={`h-[34px] pl-1.5 pr-3.5 rounded-lg text-sm flex items-center whitespace-nowrap border ${on ? 'bg-white font-semibold' : 'border-transparent text-slate-700 hover:bg-white/70'}`}
                  style={on ? { color: ACCENT, borderColor: '#C9D6F5' } : undefined}>
                  <SubIcon sub={sub} on={on} />
                  {sub.label}
                </button>
              );
            })}
          </nav>
        </div>
      )}

      {tabs.length > 0 && (
        <div className="border-t border-slate-200">
          <div role="tablist" aria-label={`${here.sub.label} 업무`} className="max-w-[1440px] mx-auto px-4 sm:px-8 flex flex-wrap gap-1">
            {tabs.map(t => {
              const tabTone = (TONES[here.sub.tone] || TONES.blue)[1]; // 탭 아이콘 색 = 하위 메뉴 색
              const on = t.view === activeView;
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
