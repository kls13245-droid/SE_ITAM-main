import { useEffect, useRef, useState } from 'react';
import { Plus, Pencil, Trash2, RefreshCw, CheckCircle, X, ChevronRight, ChevronDown, Building } from 'lucide-react';

/*
 * 사이트 현황 화면의 캠퍼스 칩 줄 + 건물 탭 줄 (2026-12-09, 사이드바 Site Topology 대신 — 시안 C)
 * 캠퍼스·건물 추가/이름 수정/삭제: 고른 칩·탭 옆의 흐린 버튼(마우스를 올리면 진해짐) (예전 사이드바와 같은 처리 함수)
 * (2026-12-16) 건물 줄은 늘 보이지 않고, 캠퍼스 칩을 눌러야 그 아래로 건물 목록 패널이 펼쳐진다 (상단 메뉴와 같은 모양).
 *   건물을 고르거나 바깥을 누르거나 Esc 면 닫힘. 지금 보는 건물은 캠퍼스 칩 안에 '캠퍼스 › 건물'로 보인다.
 *   건물 이름 수정·삭제는 패널의 건물 줄에 마우스를 올리면 나온다. 건물이 많으면 7개까지 보이고 나머지는 스크롤.
 */
const chip = 'rounded-full px-3 py-1 text-[13px] border whitespace-nowrap';
const iconBtn = 'p-1 rounded text-slate-400 hover:text-slate-700 hover:bg-slate-100';

function InlineAdd({ value, setValue, placeholder, onSave, onCancel }) {
  return (
    <span className="inline-flex items-center gap-1 bg-white border border-blue-300 rounded-full pl-3 pr-1 py-0.5">
      <input autoFocus value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        onKeyDown={(e) => { if (e.key === 'Enter') onSave(); if (e.key === 'Escape') onCancel(); }}
        className="w-32 text-[13px] outline-none bg-transparent" />
      <button onClick={onSave} className="text-emerald-600 p-0.5" aria-label="저장"><CheckCircle size={16} /></button>
      <button onClick={onCancel} className="text-slate-400 p-0.5" aria-label="취소"><X size={16} /></button>
    </span>
  );
}

export default function SiteTabs({
  siteData, loading, campusId, selectedBuilding, selectedRack,
  isAddingCampus, newCampusName, setNewCampusName, isAddingBuilding, newBuildingName, setNewBuildingName, targetCampusId,
  onRefresh, onStartAddCampus, onSaveCampus, onCancelCampus,
  onStartAddBuilding, onSaveBuilding, onCancelBuilding, onBuildingClick,
  onRenameCampus, onDeleteCampus, onRenameBuilding, onDeleteBuilding, onRackCrumb,
}) {
  // 지금 보는 건물의 캠퍼스 (건물이 없으면 App이 고른 캠퍼스)
  const activeId = siteData.find((c) => (c.buildings || []).some((b) => b.id === selectedBuilding?.id))?.id ?? campusId ?? null;

  // 건물 목록 패널을 펼친 캠퍼스 (건물 추가 중이면 그 캠퍼스를 열어 둠)
  const [openId, setOpenId] = useState(null);
  const shownId = isAddingBuilding && targetCampusId ? targetCampusId : openId;
  const rowRef = useRef(null);
  useEffect(() => {
    if (shownId == null) return undefined;
    const onDown = (e) => { if (rowRef.current && !rowRef.current.contains(e.target)) { setOpenId(null); if (isAddingBuilding) onCancelBuilding(); } };
    const onEsc = (e) => { if (e.key === 'Escape') { setOpenId(null); if (isAddingBuilding) onCancelBuilding(); } };
    document.addEventListener('pointerdown', onDown);
    window.addEventListener('keydown', onEsc);
    return () => { document.removeEventListener('pointerdown', onDown); window.removeEventListener('keydown', onEsc); };
  }, [shownId, isAddingBuilding, onCancelBuilding]);

  const pick = (b, c) => { setOpenId(null); onBuildingClick(b, c); };
  // 목록을 열면 지금 보는 건물이 보이게 스크롤
  const listRef = useRef(null);
  useEffect(() => {
    const cur = listRef.current?.querySelector('[data-current]');
    if (cur) cur.scrollIntoView({ block: 'nearest' });
  }, [shownId]);

  return (
    <div className="bg-white border-b border-slate-200 px-4 lg:px-6 py-2 shrink-0 z-30">
      <div ref={rowRef} aria-label="캠퍼스" className="flex flex-wrap items-center gap-1.5">
        {siteData.length === 0 && !isAddingCampus && <span className="text-sm text-slate-500 mr-1">{loading ? '불러오는 중…' : '등록된 캠퍼스가 없습니다.'}</span>}
        {siteData.map((c) => {
          const on = c.id === activeId;
          const open = shownId === c.id;
          const buildings = c.buildings || [];
          return (
            <span key={c.id} className="group/c relative inline-flex items-center">
              <button onClick={() => setOpenId(open ? null : c.id)} aria-haspopup="menu" aria-expanded={open} aria-current={on ? 'location' : undefined}
                className={`${chip} inline-flex items-center gap-1 ${on ? 'bg-slate-900 text-white border-slate-900' : open ? 'bg-slate-100 text-slate-900 border-slate-400' : 'bg-white text-slate-700 border-slate-200 hover:border-slate-400'}`}>
                {c.name}
                {on && selectedBuilding
                  ? <><ChevronRight size={12} className="text-slate-400" /><span className="font-semibold">{selectedBuilding.name}</span></>
                  : <span className="text-slate-400">· {buildings.length}</span>}
                <ChevronDown size={13} className={`ml-0.5 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
              </button>
              {on && (
                <span className="inline-flex opacity-40 group-hover/c:opacity-100 focus-within:opacity-100 ml-0.5">
                  <button onClick={() => onRenameCampus(c)} className={iconBtn} title="캠퍼스 이름 수정" aria-label="캠퍼스 이름 수정"><Pencil size={12} /></button>
                  <button onClick={() => onDeleteCampus(c)} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label="캠퍼스 삭제"><Trash2 size={12} /></button>
                </span>
              )}
              {open && (
                <div role="menu" aria-label={`${c.name} 건물`} className="absolute left-0 top-full z-40 pt-1.5 min-w-[260px] animate-[menuIn_.14s_ease-out]">
                  <div className="bg-white rounded-2xl border border-slate-200 shadow-[0_18px_40px_-12px_rgba(15,23,42,0.25)] p-1.5">
                    <div className="px-2.5 pt-1 pb-1.5 text-[11px] font-semibold text-slate-400">{c.name} · 건물 {buildings.length}</div>
                    {buildings.length === 0 && !(isAddingBuilding && targetCampusId === c.id) && (
                      <div className="px-2.5 py-2 text-sm text-slate-500">건물이 없습니다.</div>
                    )}
                    {/* 건물은 7개까지 보이고 나머지는 스크롤 (2026-12-16). 건물 줄 높이 52px 고정 × 7 */}
                    <div ref={open ? listRef : undefined} className="max-h-[364px] overflow-y-auto overscroll-contain">
                    {buildings.map((b) => {
                      const cur = selectedBuilding?.id === b.id;
                      return (
                        <div key={b.id} data-current={cur || undefined} className={`group/b h-[52px] shrink-0 flex items-center rounded-xl ${cur ? 'bg-blue-50' : 'hover:bg-slate-50'}`}>
                          <button role="menuitem" onClick={() => pick(b, c)} aria-current={cur ? 'page' : undefined}
                            className="flex-1 min-w-0 flex items-center gap-2.5 px-2.5 py-2 text-left">
                            <span className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${cur ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-500'}`}><Building size={16} /></span>
                            <span className="min-w-0">
                              <span className={`block text-sm whitespace-nowrap ${cur ? 'font-bold text-blue-700' : 'font-semibold text-slate-800'}`}>{b.name}</span>
                              <span className="block text-xs text-slate-500">랙 {(b.racks || []).length}개</span>
                            </span>
                          </button>
                          <span className="inline-flex pr-1.5 opacity-0 group-hover/b:opacity-100 focus-within:opacity-100">
                            <button onClick={() => { setOpenId(null); onRenameBuilding(b); }} className={iconBtn} title="건물 수정" aria-label={`${b.name} 수정`}><Pencil size={12} /></button>
                            <button onClick={() => { setOpenId(null); onDeleteBuilding(b); }} className={`${iconBtn} hover:text-red-600`} title="건물 삭제" aria-label={`${b.name} 삭제`}><Trash2 size={12} /></button>
                          </span>
                        </div>
                      );
                    })}
                    </div>
                    {buildings.length > 7 && <div className="px-2.5 pt-1 text-[11px] text-slate-400">건물 {buildings.length}개 · 아래로 스크롤하면 더 있습니다</div>}
                    <div className="border-t border-slate-100 mt-1 pt-1 px-1">
                      {isAddingBuilding && targetCampusId === c.id ? (
                        <div className="py-1"><InlineAdd value={newBuildingName} setValue={setNewBuildingName} placeholder="건물 이름" onSave={onSaveBuilding} onCancel={onCancelBuilding} /></div>
                      ) : (
                        <button onClick={() => onStartAddBuilding(c.id)} className="w-full px-1.5 py-1.5 text-sm text-slate-500 hover:text-slate-800 inline-flex items-center gap-1" title="건물 추가"><Plus size={13} /> 건물 추가</button>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </span>
          );
        })}
        {isAddingCampus ? (
          <InlineAdd value={newCampusName} setValue={setNewCampusName} placeholder="캠퍼스 이름" onSave={onSaveCampus} onCancel={onCancelCampus} />
        ) : (
          <button onClick={onStartAddCampus} className={`${chip} border-dashed border-slate-300 text-slate-500 hover:text-slate-800 inline-flex items-center gap-1`} title="새 캠퍼스"><Plus size={13} /> 캠퍼스</button>
        )}
        <span className="ml-auto flex items-center gap-2">
          {selectedBuilding && selectedRack && (
            <span className="flex items-center text-sm text-slate-500">
              {selectedBuilding.name}<ChevronRight size={14} className="mx-1" />
              <button onClick={onRackCrumb} className="font-bold text-slate-800 hover:text-blue-600 hover:underline" title="랙 전체 보기">{selectedRack.name}</button>
            </span>
          )}
          <button onClick={onRefresh} className={iconBtn} title="새로고침" aria-label="새로고침"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} /></button>
        </span>
      </div>
    </div>
  );
}
