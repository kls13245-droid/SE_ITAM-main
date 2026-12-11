import { useEffect } from 'react';
import { Building2, LayoutDashboard, LogOut } from 'lucide-react';
import SidebarMenu from './SidebarMenu';

/*
 * 상단 바 (2026-12-10 시안: 밝은 2단 헤더)
 *  1줄: 로고 · 연동 장비 수 · 전체 검색(⌘K / Ctrl+K) · 사용자 · 로그아웃
 *  2줄: 대시보드 · 사이트 현황 · 메뉴 그룹(편집 가능)을 밑줄 탭으로
 * 로고와 「대시보드」는 대시보드로, 「사이트 현황」은 마지막으로 보던 건물(없으면 첫 건물)로 간다.
 * 검색 상자와 결과 목록은 App이 만들어 search로 넘긴다 (입력칸 id = globalSearchInput).
 */
const tabCls = (on) => `flex items-center gap-1.5 px-3.5 py-2.5 -mb-px border-b-2 text-[13px] whitespace-nowrap transition-colors ${
  on ? 'border-slate-900 text-slate-900 font-semibold' : 'border-transparent text-slate-500 hover:text-slate-800 font-medium'}`;

export default function TopNav({ activeView, onGoHome, onOpenSite, onOpen, onLogout, showToast, search, user, assetCount }) {
  const home = activeView === 'topology';
  const dash = activeView === 'dashboard';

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

  return (
    <header className="sticky top-0 z-40 shrink-0 border-b border-slate-200/80 bg-white/90 backdrop-blur-md">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-8">
        <div className="py-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="flex items-center gap-3 shrink-0">
            {/* 로고: M 배지 + 글자. 글자는 기존 로고(mirero-itam-logo.png)에서 잘라 쓴다 → 글꼴·기울기가 원본과 같음.
                logo-mirero.png = 원본 주황 그대로, logo-itam-dark.png = 원본 흰 ITAM을 검정(#0f172a)으로 */}
            <button onClick={onGoHome} className="flex items-center gap-2.5 group" title="처음 화면 (대시보드)">
              <span className="w-8 h-8 rounded-xl bg-slate-900 group-hover:bg-orange-500 transition-colors flex items-center justify-center text-white font-black text-base">M</span>
              <span className="flex items-end gap-1.5">
                <img src={`${import.meta.env.BASE_URL}logo-mirero.png`} alt="mirero" className="h-[21px] w-auto" />
                <img src={`${import.meta.env.BASE_URL}logo-itam-dark.png`} alt="ITAM" className="h-[12px] w-auto mb-[1px]" />
              </span>
            </button>
            {assetCount != null && (
              <>
                <span className="hidden md:inline-block h-4 w-px bg-slate-200 mx-1" />
                <span className="hidden md:inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                  랙 실장 장비 {assetCount.toLocaleString()}대
                </span>
              </>
            )}
          </div>

          <div className="relative z-50 w-full order-last lg:order-none lg:flex-1 lg:max-w-md">{search}</div>

          <div className="flex items-center gap-1.5 shrink-0">
            <span className="w-8 h-8 rounded-xl bg-gradient-to-tr from-slate-200 to-slate-100 border border-slate-200 flex items-center justify-center text-[11px] font-bold text-slate-700"
              title={user?.username ? `${user.username}${user.isAdmin ? ' (관리자)' : ''}` : ''}>{initials}</span>
            <button onClick={onLogout} className="p-2 rounded-xl text-slate-400 hover:text-slate-900 hover:bg-slate-100 transition-colors" title="로그아웃" aria-label="로그아웃">
              <LogOut size={16} />
            </button>
          </div>
        </div>

        <nav aria-label="메뉴" className="flex flex-wrap items-center gap-0.5">
          <button onClick={onGoHome} className={tabCls(dash)}>
            <LayoutDashboard size={15} className={dash ? 'text-orange-500' : 'text-slate-400'} /> 대시보드
          </button>
          <button onClick={onOpenSite} className={tabCls(home)}>
            <Building2 size={15} className={home ? 'text-blue-600' : 'text-slate-400'} /> 사이트 현황
          </button>
          <span aria-hidden="true" className="w-px h-4 bg-slate-200 mx-1.5 shrink-0" />
          <SidebarMenu variant="top" activeView={activeView} onOpen={onOpen} showToast={showToast} tabClass={tabCls} />
        </nav>
      </div>
    </header>
  );
}
