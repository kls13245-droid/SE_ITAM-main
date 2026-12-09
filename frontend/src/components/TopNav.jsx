import { Building2, LayoutDashboard, LogOut } from 'lucide-react';
import SidebarMenu from './SidebarMenu';

/*
 * 상단 바 (2026-12-09, 사이드바 대신): 로고 · 대시보드 · 사이트 현황 · 메뉴 그룹(편집 가능) · 검색 · 로그아웃
 * 로고와 「대시보드」는 대시보드로, 「사이트 현황」은 마지막으로 보던 건물(없으면 첫 건물)로 간다.
 * 좁은 화면에서는 줄이 넘어가며 감싼다. 검색 상자와 결과 목록은 App이 만들어 search로 넘긴다.
 */
export default function TopNav({ activeView, onGoHome, onOpenSite, onOpen, onLogout, showToast, search }) {
  const home = activeView === 'topology';
  const dash = activeView === 'dashboard';
  return (
    <header className="bg-slate-900 text-slate-300 shadow-md z-40 shrink-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 lg:px-6 py-2 min-h-[56px]">
        <button onClick={onGoHome} className="flex items-baseline gap-1.5 mr-2 shrink-0" title="처음 화면 (대시보드)">
          <span className="text-orange-500 font-black text-lg tracking-wide">MIRERO</span>
          <span className="text-white font-black text-lg">ITAM</span>
        </button>
        <nav aria-label="메뉴" className="flex flex-wrap items-center gap-0.5 min-w-0 flex-1">
          <button onClick={onGoHome}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm whitespace-nowrap ${dash ? 'bg-sky-500/20 text-sky-300 font-semibold' : 'text-slate-300 hover:bg-slate-800 hover:text-white'}`}>
            <LayoutDashboard size={16} className={dash ? 'text-sky-400' : 'text-slate-500'} />
            대시보드
          </button>
          <button onClick={onOpenSite}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm whitespace-nowrap ${home ? 'bg-blue-500/20 text-blue-300 font-semibold' : 'text-slate-300 hover:bg-slate-800 hover:text-white'}`}>
            <Building2 size={16} className={home ? 'text-blue-400' : 'text-slate-500'} />
            사이트 현황
          </button>
          <span aria-hidden="true" className="w-px h-5 bg-slate-700 mx-1.5" />
          <SidebarMenu variant="top" activeView={activeView} onOpen={onOpen} showToast={showToast} />
        </nav>
        <div className="w-full lg:w-96 relative z-50 order-last lg:order-none">{search}</div>
        <button onClick={onLogout} className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 shrink-0" title="로그아웃" aria-label="로그아웃">
          <LogOut size={18} />
        </button>
      </div>
    </header>
  );
}
